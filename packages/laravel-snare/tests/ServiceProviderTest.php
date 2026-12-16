<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\SnareServiceProvider;
use Illuminate\Support\ServiceProvider;

class ServiceProviderTest extends TestCase
{
    public function test_provider_is_loaded_into_the_app(): void
    {
        $this->assertTrue($this->app->providerIsLoaded(SnareServiceProvider::class));
    }

    /**
     * Real apps find the provider through composer.json, not through TestCase.
     * If the class name there has a typo, auto-discovery silently does nothing,
     * so this test reads composer.json and checks the entry.
     */
    public function test_composer_json_declares_the_provider_for_auto_discovery(): void
    {
        $composer = json_decode(
            file_get_contents(__DIR__.'/../composer.json'),
            true,
            flags: JSON_THROW_ON_ERROR,
        );

        $providers = $composer['extra']['laravel']['providers'] ?? [];

        $this->assertSame([SnareServiceProvider::class], $providers);
        $this->assertTrue(is_subclass_of($providers[0], ServiceProvider::class));
    }
}
