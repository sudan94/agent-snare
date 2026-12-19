<?php

namespace AgentSnare\LaravelSnare\Http\Middleware;

use AgentSnare\LaravelSnare\Content\Canary;
use AgentSnare\LaravelSnare\Detection\Finding;
use AgentSnare\LaravelSnare\Detection\Scanner;
use AgentSnare\LaravelSnare\Jobs\RecordDetection;
use AgentSnare\LaravelSnare\Support\SessionKey;
use Closure;
use Illuminate\Contracts\Config\Repository as Config;
use Illuminate\Contracts\Container\Container;
use Illuminate\Http\Request;
use Symfony\Component\HttpFoundation\Response;
use Throwable;

/**
 * Global middleware: watches every request of the app for our bait coming
 * back (API keys, canaries, the fake domain). Added by SnareServiceProvider
 * with $kernel->pushMiddleware(), so it also sees 404s and the app's API.
 *
 * On the request path it only runs the Scanner: no database, no files, and
 * the response is passed on unchanged. If anything is found, the event write
 * (and any lookup that needs the database) happens after the response.
 */
final class DetectSnareTokens
{
    public function __construct(
        private readonly Config $config,
        private readonly Container $container,
    ) {
    }

    public function handle(Request $request, Closure $next): Response
    {
        // Scanned before the app runs, so we see the request as it arrived.
        $findings = $this->active() ? $this->scan($request) : [];

        $response = $next($request);

        if ($findings !== []) {
            $this->dispatch($request, $response, $findings);
        }

        return $response;
    }

    private function active(): bool
    {
        return $this->config->get('snare.enabled')
            && $this->config->get('snare.detection.enabled', true)
            && ! blank($this->config->get('snare.secret'));
    }

    /** @return list<Finding> */
    private function scan(Request $request): array
    {
        try {
            return $this->container->make(Scanner::class)->scan($request);
        } catch (Throwable $e) {
            // A bug in detection must never break the real app.
            report($e);

            return [];
        }
    }

    /** @param list<Finding> $findings */
    private function dispatch(Request $request, Response $response, array $findings): void
    {
        $ip = $request->ip();
        $userAgent = $request->userAgent();
        $sessionKey = $this->container->make(SessionKey::class)->compute($ip, $userAgent);
        $canary = $this->container->make(Canary::class);

        $base = [
            'decoy' => null,
            'method' => $request->getMethod(),
            'path' => mb_substr($request->getPathInfo(), 0, 2048),
            'status' => $response->getStatusCode(),
            'ip' => $ip,
            'user_agent' => $userAgent === null ? null : mb_substr($userAgent, 0, 1000),
            'session_key' => $sessionKey,
        ];

        $items = array_map(fn (Finding $f) => [
            'kind' => $f->kind,
            'token' => $f->token,
            'where' => $f->where,
            // A canary sent back by the session that received it is located
            // right here, without the database. Otherwise the job looks it up.
            'location' => $f->kind === Finding::CANARY ? $canary->locationFor($f->token, $sessionKey) : null,
        ], $findings);

        RecordDetection::dispatch($base, $items)->afterResponse();
    }
}
