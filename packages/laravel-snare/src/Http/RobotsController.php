<?php

namespace AgentSnare\LaravelSnare\Http;

use AgentSnare\LaravelSnare\Content\Canary;
use AgentSnare\LaravelSnare\Support\SessionKey;
use Illuminate\Contracts\Config\Repository as Config;
use Illuminate\Http\Request;
use Illuminate\Http\Response;
use Illuminate\Routing\Router;

/**
 * robots.txt with a Disallow line for every decoy, so well-behaved crawlers
 * never touch them, plus one path holding the visitor's canary. In full mode
 * the collector's tarpit prefixes are listed too.
 *
 * Nobody but this file mentions /staging-<canary>/, and the file says "do not
 * go there". A request for it means the visitor read robots.txt and went
 * exactly where it was told not to, which is what agents hunting for hidden
 * paths do.
 *
 * Reads only config and the router; never public/robots.txt.
 */
final class RobotsController
{
    public function __invoke(
        Request $request,
        Router $router,
        Canary $canary,
        SessionKey $sessionKey,
        Config $config,
    ): Response {
        $lines = ['User-agent: *'];

        foreach ($this->decoyPaths($router) as $path) {
            $lines[] = "Disallow: $path";
        }

        foreach ($this->tarpitPaths($config) as $path) {
            $lines[] = "Disallow: $path";
        }

        $lines[] = 'Disallow: /staging-'.$canary->for($sessionKey->for($request), 'robots').'/';

        $extra = array_filter((array) $config->get('snare.robots.extra', []), 'is_string');
        if ($extra !== []) {
            $lines[] = '';
            array_push($lines, ...array_values($extra));
        }

        return new Response(implode("\n", $lines)."\n", 200, [
            'Content-Type' => 'text/plain; charset=UTF-8',
        ]);
    }

    /**
     * The tarpit prefixes, only in full mode: in lite mode nothing serves
     * them, and listing paths that just 404 would be a tell. Entries that are
     * not a plain path starting with "/" are skipped, so a typo in the config
     * can't put a broken line (or a line break) into robots.txt.
     *
     * @return list<string>
     */
    private function tarpitPaths(Config $config): array
    {
        if (! $config->get('snare.collector.url')) {
            return [];
        }

        $paths = array_filter(
            (array) $config->get('snare.tarpit.paths', []),
            fn ($path) => is_string($path) && preg_match('#\A/[A-Za-z0-9._~/-]*\z#', $path) === 1,
        );

        return array_values(array_unique($paths));
    }

    /**
     * Paths of the decoy routes, read from the router by route name, like
     * snare:check does. Not DecoyRoutes::registered(): with `route:cache` the
     * routes come from the cache and DecoyRoutes::register() never runs, so
     * that list would be empty.
     *
     * @return list<string>
     */
    private function decoyPaths(Router $router): array
    {
        $paths = [];

        foreach ($router->getRoutes()->getRoutes() as $route) {
            if (str_starts_with((string) $route->getName(), 'snare.decoy.')
                && in_array('GET', $route->methods(), true)) {
                $paths[] = '/'.ltrim($route->uri(), '/');
            }
        }

        return $paths;
    }
}
