<?php

namespace AgentSnare\LaravelSnare\Console;

use AgentSnare\LaravelSnare\Content\Canary;
use AgentSnare\LaravelSnare\Decoys\FakeSite;
use AgentSnare\LaravelSnare\Routing\DecoyRoutes;
use Illuminate\Console\Command;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\Client\Factory as Http;
use Illuminate\Routing\Router;

/**
 * php artisan snare:check [--url=https://example.com]
 *
 * A decoy can be fine inside Laravel and still never reach it: nginx may
 * answer /.env with 403 itself (see snare:install). So this command asks
 * the app from the outside, over real HTTP, the same way an attacker would.
 *
 * Results per decoy (and for robots.txt, which must reach Laravel too):
 *   served       the decoy answered with exactly the content we expect
 *   blocked      the web server answered 403/404/... before Laravel did
 *   wrong        HTTP 200, but different content (e.g. a real file on disk)
 *   error        any other status
 *   unreachable  no HTTP connection at all
 *   skipped      not routed by Laravel (reason from DecoyRoutes)
 *   off          disabled in config
 */
class CheckCommand extends Command
{
    /** Stands in for the visitor's canary when comparing; can never be one. */
    private const CANARY_MASK = '<canary>';

    protected $signature = 'snare:check
        {--url= : Base URL to test (default: APP_URL)}';

    protected $description = 'Request every decoy over HTTP and report whether it is really served';

    /** Statuses that mean "something in front of Laravel refused the path". */
    private const BLOCKED = [401, 403, 404, 405, 410, 444];

    /** Sent with every request, so these hits are easy to recognise in snare_events. */
    public const USER_AGENT = 'laravel-snare-check/1.0';

    public function handle(Router $router, DecoyRoutes $decoys, Http $http): int
    {
        if (blank(config('snare.secret'))) {
            $this->components->error('SNARE_SECRET is not set. Run `php artisan snare:install` first.');

            return self::FAILURE;
        }

        $base = rtrim((string) ($this->option('url') ?: config('app.url')), '/');
        if (! preg_match('#^https?://#i', $base)) {
            $this->components->error('No base URL. Set APP_URL or pass --url=https://your-site.');

            return self::FAILURE;
        }

        $routed = $this->routedDecoys($router);
        $rows = [];
        $failed = false;
        $probed = 0;

        // robots.txt is not a decoy, but it must reach Laravel just the same.
        $entries = (array) config('snare.decoys', []) + ['robots' => [
            'enabled' => (bool) config('snare.robots.enabled'),
            'path' => DecoyRoutes::ROBOTS_PATH,
        ]];

        foreach ($entries as $name => $decoy) {
            $configured = '/'.ltrim((string) ($decoy['path'] ?? ''), '/');

            if (! config('snare.enabled') || ! ($decoy['enabled'] ?? false)) {
                $rows[] = [$name, $configured, 'off', 'disabled in config'];

                continue;
            }

            if (! isset($routed[$name])) {
                // DecoyRoutes knows the reason if it ran in this process. With
                // `route:cache` it did not run, the routes came from the cache.
                $reason = $decoys->skipped()[$name] ?? 'no route registered (stale route cache?)';
                $rows[] = [$name, $configured, 'skipped', $reason];

                continue;
            }

            [$result, $detail] = $this->probe($http, $base.$routed[$name], $name, $routed);
            $failed = $failed || $result !== 'served';
            $rows[] = [$name, $routed[$name], $result, $detail];
            $probed++;
        }

        $this->table(['Decoy', 'Path', 'Result', 'Detail'], $rows);

        if ($probed === 0) {
            $this->components->warn('No decoy is enabled and routed, so nothing was requested.');

            return self::SUCCESS;
        }

        $this->line("Base URL: {$base}. These {$probed} requests are logged in snare_events with user agent ".self::USER_AGENT.'.');

        if ($failed) {
            $this->components->error('Some decoys are not reachable as intended. For "blocked", and for a "wrong" robots.txt, add the nginx snippet from `php artisan snare:install`.');

            return self::FAILURE;
        }

        $this->components->info('All enabled decoys are served.');

        return self::SUCCESS;
    }

    /**
     * Decoy name => path, read from the router itself (by route name). This
     * also works with `route:cache`, where DecoyRoutes::register() never runs.
     *
     * @return array<string, string>
     */
    private function routedDecoys(Router $router): array
    {
        $routed = [];

        foreach ($router->getRoutes()->getRoutes() as $route) {
            $routeName = (string) $route->getName();

            if (str_starts_with($routeName, 'snare.decoy.') && in_array('GET', $route->methods(), true)) {
                $routed[substr($routeName, strlen('snare.decoy.'))] = '/'.ltrim($route->uri(), '/');
            } elseif ($routeName === 'snare.robots') {
                $routed['robots'] = '/'.ltrim($route->uri(), '/');
            }
        }

        return $routed;
    }

    /**
     * @param  array<string, string>  $routed  name => path of everything routed
     * @return array{0: string, 1: string} result and detail
     */
    private function probe(Http $http, string $url, string $name, array $routed): array
    {
        try {
            $response = $http->withUserAgent(self::USER_AGENT)
                ->connectTimeout(5)
                ->timeout(10)
                ->get($url);
        } catch (ConnectionException $e) {
            return ['unreachable', $e->getMessage()];
        }

        $status = $response->status();

        if (in_array($status, self::BLOCKED, true)) {
            return ['blocked', "HTTP {$status}"];
        }

        if ($status !== 200) {
            return ['error', "HTTP {$status}"];
        }

        if ($name === 'robots') {
            return $this->looksLikeOurRobots($response->body(), $routed)
                ? ['served', 'HTTP 200, lists the decoys and a canary path']
                : ['wrong', 'HTTP 200, but not ours (public/robots.txt served by the web server?)'];
        }

        return $this->looksRight($name, $response->body())
            ? ['served', 'HTTP 200, content matches']
            : ['wrong', 'HTTP 200, but not the decoy content (a real file on disk, or another page?)'];
    }

    private function looksRight(string $name, string $body): bool
    {
        // File decoys are deterministic, so we can compare byte for byte,
        // except for a canary: it depends on the session, and the session the
        // server sees (our IP through any proxy) is not known here. So every
        // valid canary in the body is replaced by a placeholder, and the
        // expected file is rendered with that placeholder.
        if ($class = DecoyRoutes::FILE_DECOYS[$name] ?? null) {
            $site = $this->laravel->make(FakeSite::class);
            $expected = in_array($name, Canary::LOCATIONS, true)
                ? new $class($site, self::CANARY_MASK)
                : new $class($site);

            return $this->maskCanaries($body) === $expected->render();
        }

        // The login page carries a fresh CSRF token on every request, so it
        // can only be recognised, not compared.
        return str_contains($body, 'name="password"') && str_contains($body, 'name="_token"');
    }

    /**
     * Our robots.txt depends on the session (canary) and on the app's extra
     * lines, so it is recognised, not compared: a Disallow line for every
     * routed decoy and a canary path whose canary is valid for this install.
     *
     * @param  array<string, string>  $routed
     */
    private function looksLikeOurRobots(string $body, array $routed): bool
    {
        $lines = array_map('rtrim', preg_split('/\R/', $body));

        foreach ($routed as $name => $path) {
            if ($name !== 'robots' && ! in_array("Disallow: {$path}", $lines, true)) {
                return false;
            }
        }

        $canary = $this->laravel->make(Canary::class);
        foreach ($lines as $line) {
            if (preg_match('#^Disallow: /staging-([a-z2-7]{'.Canary::LENGTH.'})/$#', $line, $m) && $canary->isValid($m[1])) {
                return true;
            }
        }

        return false;
    }

    /**
     * Replaces each 12-character word that is a valid canary of this install.
     * Other words of that shape, and canaries made with another secret, stay
     * as they are, so they still count as "wrong" content.
     */
    private function maskCanaries(string $body): string
    {
        $canary = $this->laravel->make(Canary::class);

        return preg_replace_callback(
            '/(?<![a-z2-7])[a-z2-7]{'.Canary::LENGTH.'}(?![a-z2-7])/',
            fn (array $m) => $canary->isValid($m[0]) ? self::CANARY_MASK : $m[0],
            $body,
        );
    }
}
