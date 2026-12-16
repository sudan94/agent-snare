<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\SnareServiceProvider;
use Orchestra\Testbench\TestCase as Orchestra;

/**
 * Base class for all package tests.
 *
 * A package has no Laravel app of its own. Orchestra Testbench boots a minimal
 * Laravel app inside vendor/ for each test, and we tell it which providers to load.
 */
abstract class TestCase extends Orchestra
{
    /**
     * Testbench does not run package auto-discovery for the package under test,
     * so the provider is registered here by hand. ServiceProviderTest checks that
     * composer.json names the same class, which is what real apps auto-discover.
     *
     * @return array<int, class-string>
     */
    protected function getPackageProviders($app): array
    {
        return [SnareServiceProvider::class];
    }

    /**
     * Every test request ($this->get(), ->post(), ...) goes through call().
     *
     * dispatch()->afterResponse() registers an $app->terminating() callback,
     * and Application::terminate() runs all callbacks registered so far
     * without clearing them. In production that is fine (PHP-FPM: one request
     * per app lifecycle), but in a test all requests share one app, so request
     * 2 would run request 1's job again. Clearing the list after each request
     * makes tests behave like production.
     */
    public function call($method, $uri, $parameters = [], $cookies = [], $files = [], $server = [], $content = null)
    {
        $response = parent::call($method, $uri, $parameters, $cookies, $files, $server, $content);

        (fn () => $this->terminatingCallbacks = [])->call($this->app);

        return $response;
    }
}
