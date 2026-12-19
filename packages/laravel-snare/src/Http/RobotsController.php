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
 * never touch them, plus one path holding the visitor's canary.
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
