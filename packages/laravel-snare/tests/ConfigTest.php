<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\SnareServiceProvider;
use Illuminate\Support\ServiceProvider;

class ConfigTest extends TestCase
{
    public function test_package_defaults_are_loaded(): void
    {
        $this->assertTrue(config('snare.enabled'));
        $this->assertNull(config('snare.secret'));

        $this->assertSame(
            ['env_file', 'sql_dump', 'config_backup', 'admin_login'],
            array_keys(config('snare.decoys')),
        );
        $this->assertSame('/.env', config('snare.decoys.env_file.path'));
        $this->assertSame('/backup.sql', config('snare.decoys.sql_dump.path'));
        $this->assertSame('/config.php.bak', config('snare.decoys.config_backup.path'));
        $this->assertSame('/admin/login', config('snare.decoys.admin_login.path'));
    }

    /**
     * Simulates an app that has its own config/snare.php.
     *
     * In a real app, LoadConfiguration reads config/*.php first and the
     * providers register afterwards, so mergeConfigFrom() sees the app's values.
     * Testbench does it the other way round (providers first, then
     * defineEnvironment), so we set the config and run register() again.
     */
    private function bootWithAppConfig(array $appConfig): void
    {
        config()->set('snare', $appConfig);

        (new SnareServiceProvider($this->app))->register();
    }

    public function test_app_config_wins_over_package_defaults(): void
    {
        $this->bootWithAppConfig([
            'enabled' => false,
            'decoys' => [
                'env_file' => ['enabled' => false, 'path' => '/.env'],
            ],
        ]);

        $this->assertFalse(config('snare.enabled'));
        $this->assertFalse(config('snare.decoys.env_file.enabled'));

        // A top-level key the app did not set comes from the package.
        $this->assertTrue(config()->has('snare.secret'));
    }

    /**
     * mergeConfigFrom() is array_merge(): only top-level keys are merged.
     * The app's 'decoys' array replaces ours completely, so decoys the app
     * did not list are gone. Decoy code must treat a missing decoy as off.
     */
    public function test_merge_is_shallow_so_unlisted_decoys_are_missing(): void
    {
        $this->bootWithAppConfig([
            'decoys' => [
                'env_file' => ['enabled' => true, 'path' => '/.env'],
            ],
        ]);

        $this->assertSame(['env_file'], array_keys(config('snare.decoys')));
        $this->assertNull(config('snare.decoys.sql_dump'));

        // Top level was still merged: 'enabled' comes from our defaults.
        $this->assertTrue(config('snare.enabled'));
    }

    public function test_collector_is_off_by_default(): void
    {
        $this->assertSame(['url' => null, 'timeout' => 3.0, 'queue' => false], config('snare.collector'));
    }

    /**
     * Reads config/snare.php with the given environment variables, the way
     * Laravel does at boot (env() sees $_SERVER/$_ENV/putenv live).
     *
     * @param  array<string, string>  $env
     */
    private function collectorConfigWith(array $env): array
    {
        foreach ($env as $name => $value) {
            $_SERVER[$name] = $_ENV[$name] = $value;
        }

        try {
            return (require __DIR__.'/../config/snare.php')['collector'];
        } finally {
            foreach ($env as $name => $value) {
                unset($_SERVER[$name], $_ENV[$name]);
            }
        }
    }

    public function test_collector_settings_come_from_the_environment(): void
    {
        $this->assertSame(
            ['url' => 'http://collector:8000', 'timeout' => 1.5, 'queue' => true],
            $this->collectorConfigWith([
                'SNARE_COLLECTOR_URL' => 'http://collector:8000',
                'SNARE_COLLECTOR_TIMEOUT' => '1.5',
                'SNARE_COLLECTOR_QUEUE' => 'true',
            ]),
        );
    }

    public function test_an_empty_collector_url_means_lite_mode(): void
    {
        // The lab passes SNARE_COLLECTOR_URL= (empty) for lite mode; that must be null, not "".
        $this->assertNull($this->collectorConfigWith(['SNARE_COLLECTOR_URL' => ''])['url']);
        $this->assertFalse($this->collectorConfigWith(['SNARE_COLLECTOR_QUEUE' => 'false'])['queue']);
    }

    public function test_config_file_can_be_published(): void
    {
        $paths = ServiceProvider::pathsToPublish(SnareServiceProvider::class, 'snare-config');

        $this->assertCount(1, $paths);
        $this->assertSame(config_path('snare.php'), array_values($paths)[0]);
        $this->assertFileExists(array_keys($paths)[0]);
    }
}
