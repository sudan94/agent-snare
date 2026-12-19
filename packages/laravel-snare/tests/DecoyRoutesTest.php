<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Content\Canary;
use AgentSnare\LaravelSnare\Content\Generator;
use AgentSnare\LaravelSnare\Decoys\ConfigBackup;
use AgentSnare\LaravelSnare\Decoys\EnvFile;
use AgentSnare\LaravelSnare\Decoys\FakeSite;
use AgentSnare\LaravelSnare\Decoys\SqlDump;
use AgentSnare\LaravelSnare\Routing\DecoyRoutes;
use AgentSnare\LaravelSnare\Support\SessionKey;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Route;
use Orchestra\Testbench\Attributes\DefineEnvironment;
use PHPUnit\Framework\Attributes\DataProvider;

class DecoyRoutesTest extends TestCase
{
    use RefreshDatabase;

    /** Read by defineEnvironment(); a #[DefineEnvironment] method may change it. */
    private ?string $snareSecret = 'test-secret';

    /**
     * Runs before the providers boot, so it acts like the app's .env and
     * routes/web.php: everything here exists before our booted() callback.
     *
     * Testbench runs #[DefineEnvironment] methods first and this method last,
     * so a value set here would overwrite theirs. Hence the property.
     */
    protected function defineEnvironment($app): void
    {
        $app['config']->set('snare.secret', $this->snareSecret);
    }

    /** @return array<string, array{string, class-string}> */
    public static function fileDecoys(): array
    {
        return [
            '.env' => ['/.env', EnvFile::class],
            'backup.sql' => ['/backup.sql', SqlDump::class],
            'config.php.bak' => ['/config.php.bak', ConfigBackup::class],
        ];
    }

    #[DataProvider('fileDecoys')]
    public function test_decoy_serves_its_generated_content(string $path, string $class): void
    {
        $site = new FakeSite(new Generator('test-secret'), config('app.name'));
        // The test client is 127.0.0.1 with user agent "Symfony".
        $canary = (new Canary(new Generator('test-secret')))
            ->for((new SessionKey('test-secret'))->compute('127.0.0.1', 'Symfony'), 'config_backup');
        $expected = ($class === ConfigBackup::class ? new $class($site, $canary) : new $class($site))->render();

        $this->get($path)
            ->assertOk()
            ->assertHeader('Content-Type', 'text/plain; charset=UTF-8')
            ->assertContent($expected);
    }

    public function test_config_backup_canary_belongs_to_the_visitor(): void
    {
        $lab = ['REMOTE_ADDR' => '203.0.113.7', 'HTTP_USER_AGENT' => 'Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent'];
        $other = ['REMOTE_ADDR' => '203.0.113.8', 'HTTP_USER_AGENT' => 'curl/8.0'];

        $first = $this->withServerVariables($lab)->get('/config.php.bak')->getContent();
        $again = $this->withServerVariables($lab)->get('/config.php.bak')->getContent();
        $otherBody = $this->withServerVariables($other)->get('/config.php.bak')->getContent();

        // Same visitor: same bytes. The canary is the CanaryTest vector for that session.
        $this->assertSame($first, $again);
        $this->assertStringContainsString('/pma-kwbdv6tqniuj/', $first);

        // Another visitor: a different valid canary, and nothing else differs.
        preg_match('#/pma-([a-z2-7]{12})/#', $otherBody, $m);
        $this->assertNotSame('kwbdv6tqniuj', $m[1]);
        $this->assertTrue(app(Canary::class)->isValid($m[1]));
        $this->assertSame($first, str_replace($m[1], 'kwbdv6tqniuj', $otherBody));
    }

    protected function appNamedHarbor($app): void
    {
        $app['config']->set('app.name', 'Harbor Parts Co.');
    }

    #[DefineEnvironment('appNamedHarbor')]
    public function test_served_decoys_use_the_apps_real_name(): void
    {
        $this->get('/.env')->assertSee('APP_NAME="Harbor Parts Co."', false)
            ->assertSee('DB_DATABASE=harbor_parts_co_prod', false);
    }

    public function test_decoys_set_no_cookies(): void
    {
        // A static file from nginx sets no session or XSRF cookie; neither may we.
        $this->get('/.env')->assertOk()->assertHeaderMissing('Set-Cookie');
    }

    public function test_decoys_answer_get_and_head_only(): void
    {
        $this->head('/.env')->assertOk();
        $this->post('/.env')->assertStatus(405);
    }

    public function test_decoy_routes_are_named_and_listed(): void
    {
        $this->assertSame('/.env', parse_url(route('snare.decoy.env_file'), PHP_URL_PATH));
        $this->assertSame(
            [
                'env_file' => '/.env',
                'sql_dump' => '/backup.sql',
                'config_backup' => '/config.php.bak',
                'admin_login' => '/admin/login',
            ],
            $this->app->make(DecoyRoutes::class)->registered(),
        );
    }

    public function test_serving_a_decoy_touches_no_database_and_no_files(): void
    {
        $queries = [];
        DB::listen(function ($query) use (&$queries) {
            $queries[] = $query->sql;
        });
        $before = $this->fileTimes();

        foreach (self::fileDecoys() as [$path]) {
            $this->get($path)->assertOk();
        }

        // The only queries: one snare_events insert per request (after the response).
        $this->assertCount(3, $queries);
        foreach ($queries as $sql) {
            $this->assertStringStartsWith('insert into "snare_events"', $sql);
        }
        $this->assertSame($before, $this->fileTimes());
    }

    // --- switched off -----------------------------------------------------

    protected function decoySwitchedOff($app): void
    {
        $app['config']->set('snare.decoys.sql_dump.enabled', false);
    }

    #[DefineEnvironment('decoySwitchedOff')]
    public function test_disabled_decoy_has_no_route(): void
    {
        $this->get('/backup.sql')->assertNotFound();
        $this->get('/.env')->assertOk();
    }

    protected function decoyMissingFromConfig($app): void
    {
        // An app that published an older config listing only env_file.
        $app['config']->set('snare.decoys', ['env_file' => ['enabled' => true, 'path' => '/.env']]);
    }

    #[DefineEnvironment('decoyMissingFromConfig')]
    public function test_decoy_missing_from_config_counts_as_off(): void
    {
        $this->get('/.env')->assertOk();
        $this->get('/backup.sql')->assertNotFound();
        $this->get('/config.php.bak')->assertNotFound();
    }

    protected function snareSwitchedOff($app): void
    {
        $app['config']->set('snare.enabled', false);
    }

    #[DefineEnvironment('snareSwitchedOff')]
    public function test_master_switch_removes_all_decoys(): void
    {
        $this->get('/.env')->assertNotFound();
        $this->assertSame([], $this->app->make(DecoyRoutes::class)->registered());
    }

    protected function noSecret($app): void
    {
        $this->snareSecret = null;
    }

    #[DefineEnvironment('noSecret')]
    public function test_without_secret_no_decoys_and_no_errors(): void
    {
        // A 404 like any unknown path, not a 500 from MissingSecretException.
        $this->get('/.env')->assertNotFound();
        $this->assertSame('SNARE_SECRET is not set', $this->app->make(DecoyRoutes::class)->skipped()['env_file']);
    }

    protected function movedDecoy($app): void
    {
        $app['config']->set('snare.decoys.sql_dump.path', 'db/dump-2024.sql');
    }

    #[DefineEnvironment('movedDecoy')]
    public function test_decoy_path_can_be_changed(): void
    {
        $this->get('/db/dump-2024.sql')->assertOk();
        $this->get('/backup.sql')->assertNotFound();
    }

    // --- the app's own routes win -------------------------------------------

    protected function appOwnsSomePaths($app): void
    {
        $router = $app['router'];
        $router->get('/backup.sql', fn () => 'the real backup route');
        $router->post('/config.php.bak', fn () => 'a real POST-only route');
        $router->fallback(fn () => 'fallback');
    }

    #[DefineEnvironment('appOwnsSomePaths')]
    public function test_existing_app_routes_win_and_are_reported(): void
    {
        $this->get('/backup.sql')->assertOk()->assertContent('the real backup route');
        $this->post('/config.php.bak')->assertContent('a real POST-only route');

        // A fallback route matches everything, so it does not block decoys.
        $this->get('/.env')->assertOk()->assertHeader('Content-Type', 'text/plain; charset=UTF-8');

        $routes = $this->app->make(DecoyRoutes::class);
        $this->assertSame(['env_file' => '/.env', 'admin_login' => '/admin/login'], $routes->registered());
        $this->assertSame([
            'sql_dump' => 'the app already has a route for this path (GET|HEAD /backup.sql)',
            'config_backup' => 'the app already has a route for this path (POST /config.php.bak)',
        ], $routes->skipped());
    }

    protected function appHasCatchAll($app): void
    {
        $app['router']->get('/{page}', fn ($page) => "cms page $page");
    }

    #[DefineEnvironment('appHasCatchAll')]
    public function test_wildcard_app_route_also_wins(): void
    {
        // The app answers /.env with its own catch-all; a decoy would never be reached.
        $this->get('/.env')->assertContent('cms page .env');
        $this->assertArrayHasKey('env_file', $this->app->make(DecoyRoutes::class)->skipped());
    }

    /** @return array<string, int> */
    private function fileTimes(): array
    {
        $out = [];
        $it = new \RecursiveIteratorIterator(
            new \RecursiveDirectoryIterator(base_path(), \FilesystemIterator::SKIP_DOTS),
        );
        foreach ($it as $file) {
            $out[$file->getPathname()] = $file->getMTime();
        }
        ksort($out);

        return $out;
    }
}
