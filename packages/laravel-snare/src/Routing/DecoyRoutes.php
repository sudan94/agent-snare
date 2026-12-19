<?php

namespace AgentSnare\LaravelSnare\Routing;

use AgentSnare\LaravelSnare\Decoys\ConfigBackup;
use AgentSnare\LaravelSnare\Decoys\EnvFile;
use AgentSnare\LaravelSnare\Decoys\SqlDump;
use AgentSnare\LaravelSnare\Http\DecoyController;
use AgentSnare\LaravelSnare\Http\FakeAdminController;
use AgentSnare\LaravelSnare\Http\Middleware\RecordSnareHit;
use AgentSnare\LaravelSnare\Http\RobotsController;
use Illuminate\Contracts\Config\Repository as Config;
use Illuminate\Http\Request;
use Illuminate\Routing\Router;

/**
 * Registers the decoy routes and remembers which decoys were skipped and why
 * (snare:check reports this in Step 9).
 *
 * Must run after the app's own routes are loaded, see SnareServiceProvider::boot().
 */
final class DecoyRoutes
{
    /** Decoy name (config key) => class that renders its content. */
    public const FILE_DECOYS = [
        'env_file' => EnvFile::class,
        'sql_dump' => SqlDump::class,
        'config_backup' => ConfigBackup::class,
    ];

    public const ROBOTS_PATH = '/robots.txt';

    /** @var array<string, string> name => path */
    private array $registered = [];

    /** @var array<string, string> name => reason */
    private array $skipped = [];

    public function __construct(
        private readonly Router $router,
        private readonly Config $config,
    ) {
    }

    public function register(): void
    {
        if (! $this->config->get('snare.enabled')) {
            return;
        }

        foreach (array_keys(self::FILE_DECOYS) as $name) {
            if ($path = $this->usablePath($name)) {
                // No middleware group: a static file served by nginx sets no cookies,
                // so the decoy must not start a session or set XSRF-TOKEN either.
                $this->router->get($path, DecoyController::class)
                    ->defaults('snare_decoy', $name)
                    ->middleware(RecordSnareHit::class.":$name")
                    ->name("snare.decoy.$name");

                $this->registered[$name] = $path;
            }
        }

        if ($path = $this->usablePath('admin_login')) {
            // A login form needs the 'web' group (session, CSRF token, $errors),
            // like every real Laravel login page. It sets cookies, as they do.
            // RecordSnareHit comes first, so it wraps 'web' and also logs
            // attempts that the CSRF check rejects with 419.
            $this->router->middleware([RecordSnareHit::class.':admin_login', 'web'])->group(function () use ($path) {
                $this->router->get($path, [FakeAdminController::class, 'show'])
                    ->name('snare.decoy.admin_login');
                $this->router->post($path, [FakeAdminController::class, 'submit'])
                    ->name('snare.decoy.admin_login.submit');
            });

            $this->registered['admin_login'] = $path;
        }

        // Last, so it can list every decoy registered above.
        $this->registerRobots();
    }

    /**
     * robots.txt has its own config key (snare.robots) and route name, because
     * it is not bait: it only tells well-behaved crawlers where not to go.
     * Not in registered(), which lists decoys only.
     */
    private function registerRobots(): void
    {
        if (! $this->config->get('snare.robots.enabled')) {
            return;
        }

        if (blank($this->config->get('snare.secret'))) {
            $this->skipped['robots'] = 'SNARE_SECRET is not set';

            return;
        }

        if ($owner = $this->appRouteFor(self::ROBOTS_PATH)) {
            $this->skipped['robots'] = "the app already has a route for this path ($owner)";

            return;
        }

        // Like the file decoys: no middleware group, so no cookies.
        $this->router->get(self::ROBOTS_PATH, RobotsController::class)
            ->middleware(RecordSnareHit::class.':robots')
            ->name('snare.robots');
    }

    /**
     * The decoy's path if it should get a route, otherwise null.
     * Records the reason in skipped() when an enabled decoy cannot be served.
     */
    private function usablePath(string $name): ?string
    {
        $decoy = $this->config->get("snare.decoys.$name");

        // Missing (shallow config merge, see ConfigTest) counts as switched off.
        if (! is_array($decoy) || ! ($decoy['enabled'] ?? false)) {
            return null;
        }

        if (blank($this->config->get('snare.secret'))) {
            $this->skipped[$name] = 'SNARE_SECRET is not set';

            return null;
        }

        $path = '/'.ltrim((string) ($decoy['path'] ?? ''), '/');
        if ($path === '/') {
            $this->skipped[$name] = 'no path configured';

            return null;
        }

        if ($owner = $this->appRouteFor($path)) {
            $this->skipped[$name] = "the app already has a route for this path ($owner)";

            return null;
        }

        return $path;
    }

    /** @return array<string, string> name => path */
    public function registered(): array
    {
        return $this->registered;
    }

    /** @return array<string, string> name => reason */
    public function skipped(): array
    {
        return $this->skipped;
    }

    /**
     * Describes the app route that owns $path, or null if none does.
     *
     * Any non-fallback route whose URI matches counts, whatever its HTTP
     * method: a POST-only /config.php.bak still means the path is the app's.
     * RouteCollection::match() is not used on purpose: it tries the fallback
     * route before other methods and would report "free" in that case.
     */
    private function appRouteFor(string $path): ?string
    {
        $request = Request::create($path, 'GET');

        foreach ($this->router->getRoutes()->getRoutes() as $route) {
            if (! $route->isFallback && $route->matches($request, includingMethod: false)) {
                return implode('|', $route->methods()).' /'.ltrim($route->uri(), '/');
            }
        }

        return null;
    }
}
