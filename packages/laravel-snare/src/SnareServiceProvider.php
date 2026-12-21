<?php

namespace AgentSnare\LaravelSnare;

use AgentSnare\LaravelSnare\Console\CheckCommand;
use AgentSnare\LaravelSnare\Console\InstallCommand;
use AgentSnare\LaravelSnare\Console\PlantCommand;
use AgentSnare\LaravelSnare\Console\PruneCommand;
use AgentSnare\LaravelSnare\Console\SessionsCommand;
use AgentSnare\LaravelSnare\Content\Canary;
use AgentSnare\LaravelSnare\Content\Generator;
use AgentSnare\LaravelSnare\Decoys\FakeSite;
use AgentSnare\LaravelSnare\Http\Middleware\DetectSnareTokens;
use AgentSnare\LaravelSnare\Routing\DecoyRoutes;
use AgentSnare\LaravelSnare\Support\SessionKey;
use Illuminate\Console\Scheduling\Schedule;
use Illuminate\Contracts\Http\Kernel as HttpKernel;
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
     */
    public function register(): void
    {
        // Our defaults go *under* the app's config/snare.php (if it has one):
        // keys the app sets win, missing top-level keys come from our file.
        // The merge is shallow, see ConfigTest. Skipped when config is cached.
        $this->mergeConfigFrom(self::CONFIG_FILE, 'snare');

        // Lazy: the closure runs the first time something asks for a Generator,
        // so an app without SNARE_SECRET still boots; only decoys fail.
        $this->app->singleton(Generator::class, fn ($app) => new Generator(
            (string) $app['config']->get('snare.secret'),
        ));

        // The decoys' company uses the app's real name, see FakeSite.
        $this->app->bind(FakeSite::class, fn ($app) => new FakeSite(
            $app->make(Generator::class),
            $app['config']->get('app.name'),
            $app['config']->get('snare.honeytokens.prefix'),
        ));

        $this->app->bind(Canary::class, fn ($app) => new Canary($app->make(Generator::class)));

        // Unlike Generator, no exception without a secret: RecordSnareHit only
        // runs on decoy routes, which exist only when a secret is set.
        $this->app->singleton(SessionKey::class, fn ($app) => new SessionKey(
            (string) $app['config']->get('snare.secret'),
        ));

        // One instance, so snare:check can later ask which decoys were skipped.
        $this->app->singleton(DecoyRoutes::class);
    }

    /**
     * Runs after all providers are registered, so routes, migrations and
     * console commands can be wired up here (Steps 5, 7, 8 and 9).
     */
    public function boot(): void
    {
        // The app's `php artisan migrate` also runs our migrations from here;
        // nothing is copied into the app's database/migrations folder.
        $this->loadMigrationsFrom(__DIR__.'/../database/migrations');

        // Views as "snare::admin-login". An app can override them by placing
        // files in resources/views/vendor/snare/ (Laravel checks there first).
        $this->loadViewsFrom(__DIR__.'/../resources/views', 'snare');

        // The app's own routes (routes/web.php) are loaded by the routing
        // provider, which boots *after* package providers. Registering decoys
        // here directly would be too early to see them, so we wait until every
        // provider has booted. Then a decoy can step aside for a real route.
        //
        // With `php artisan route:cache`, the decoys are already inside the
        // cache file (route:cache boots the app fully), so we add nothing.
        if (! $this->app->routesAreCached()) {
            $this->app->booted(fn ($app) => $app->make(DecoyRoutes::class)->register());
        }

        // Detection watches every request, not only decoy routes: a stolen key
        // is sent to the app's real API, a canary to a path that does not exist.
        // In a web request the HTTP kernel already exists here, but it builds
        // its middleware pipeline only after booting the providers, so pushing
        // now still takes effect. The middleware itself checks the switches.
        if ($this->app->bound(HttpKernel::class)) {
            $this->app->make(HttpKernel::class)->pushMiddleware(DetectSnareTokens::class);
        }

        if ($this->app->runningInConsole()) {
            // Artisan commands are only needed on the CLI; web requests skip this.
            $this->commands([InstallCommand::class, CheckCommand::class, PlantCommand::class, PruneCommand::class, SessionsCommand::class]);

            // GDPR retention. The Schedule is only built when the app runs
            // `schedule:run` / `schedule:list`, so this callback costs nothing
            // otherwise. Deleting is idempotent, so two servers running it at
            // once is harmless: no onOneServer() (that needs a lock-capable cache).
            $this->callAfterResolving(Schedule::class, function (Schedule $schedule) {
                $schedule->command(PruneCommand::class)->daily();
            });

            // php artisan vendor:publish --tag=snare-config
            $this->publishes([
                self::CONFIG_FILE => $this->app->configPath('snare.php'),
            ], 'snare-config');
        }
    }
}
