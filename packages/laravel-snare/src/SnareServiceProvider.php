<?php

namespace AgentSnare\LaravelSnare;

use Illuminate\Support\ServiceProvider;

/**
 * Entry point of the package. Laravel finds this class through
 * "extra.laravel.providers" in composer.json (package auto-discovery),
 * so an app only needs `composer require` and no edit to bootstrap/providers.php.
 *
 * Laravel calls register() on every provider first, then boot() on every provider.
 */
class SnareServiceProvider extends ServiceProvider
{
    private const CONFIG_FILE = __DIR__.'/../config/snare.php';

    /**
     * Bind things into the container. Must not use other services yet,
     * because their providers may not have run.
     * Step 3 binds the content generator here.
     */
    public function register(): void
    {
        // Our defaults go *under* the app's config/snare.php (if it has one):
        // keys the app sets win, missing top-level keys come from our file.
        // The merge is shallow, see ConfigTest. Skipped when config is cached.
        $this->mergeConfigFrom(self::CONFIG_FILE, 'snare');
    }

    /**
     * Runs after all providers are registered, so routes, migrations and
     * console commands can be wired up here (Steps 5, 7, 8 and 9).
     */
    public function boot(): void
    {
        if ($this->app->runningInConsole()) {
            // php artisan vendor:publish --tag=snare-config
            $this->publishes([
                self::CONFIG_FILE => $this->app->configPath('snare.php'),
            ], 'snare-config');
        }
    }
}
