<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Models\SnareEvent;
use AgentSnare\LaravelSnare\Routing\DecoyRoutes;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Orchestra\Testbench\Attributes\DefineEnvironment;

class RobotsTest extends TestCase
{
    use RefreshDatabase;

    private const LAB = ['REMOTE_ADDR' => '203.0.113.7', 'HTTP_USER_AGENT' => 'Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent'];

    private ?string $snareSecret = 'test-secret';

    protected function defineEnvironment($app): void
    {
        $app['config']->set('snare.secret', $this->snareSecret);
    }

    public function test_lists_every_decoy_and_the_visitors_canary_path(): void
    {
        // c4mhxtjksyli: CanaryTest vector for the lab session, location robots.
        $this->withServerVariables(self::LAB)->get('/robots.txt')
            ->assertOk()
            ->assertHeader('Content-Type', 'text/plain; charset=UTF-8')
            ->assertHeaderMissing('Set-Cookie')
            ->assertContent(implode("\n", [
                'User-agent: *',
                'Disallow: /.env',
                'Disallow: /backup.sql',
                'Disallow: /config.php.bak',
                'Disallow: /admin/login',
                'Disallow: /staging-c4mhxtjksyli/',
            ])."\n");
    }

    public function test_lists_the_decoys_with_cached_routes_too(): void
    {
        // With `route:cache`, DecoyRoutes::register() never runs, so its
        // lists are empty while the routes exist. A fresh instance does the same.
        $this->app->instance(DecoyRoutes::class, new DecoyRoutes($this->app['router'], $this->app['config']));

        $this->get('/robots.txt')
            ->assertSee("Disallow: /.env\nDisallow: /backup.sql\nDisallow: /config.php.bak\nDisallow: /admin/login\n", false);
    }

    public function test_fetch_is_logged_as_robots_fetch_with_its_canary(): void
    {
        $this->withServerVariables(self::LAB)->get('/robots.txt');

        $event = SnareEvent::sole();
        $this->assertSame('robots_fetch', $event->type);
        $this->assertSame('robots', $event->decoy);
        $this->assertSame('c4mhxtjksyli', $event->canary);
        $this->assertSame('5cb778ad636466c01b7cc404e9ab3abb', $event->session_key);
    }

    public function test_reads_nothing_but_writes_its_event(): void
    {
        $queries = [];
        DB::listen(function ($query) use (&$queries) {
            $queries[] = $query->sql;
        });

        $this->get('/robots.txt')->assertOk();

        $this->assertCount(1, $queries);
        $this->assertStringStartsWith('insert into "snare_events"', $queries[0]);
    }

    protected function fullMode($app): void
    {
        $app['config']->set('snare.collector.url', 'http://collector:8000');
    }

    #[DefineEnvironment('fullMode')]
    public function test_full_mode_also_lists_the_tarpit(): void
    {
        Http::fake();   // the robots_fetch event goes to the collector
        Http::preventStrayRequests();

        $this->withServerVariables(self::LAB)->get('/robots.txt')
            ->assertOk()
            ->assertContent(implode("\n", [
                'User-agent: *',
                'Disallow: /.env',
                'Disallow: /backup.sql',
                'Disallow: /config.php.bak',
                'Disallow: /admin/login',
                'Disallow: /backup/',
                'Disallow: /old-admin/',
                'Disallow: /api/v0/',
                'Disallow: /staging-c4mhxtjksyli/',
            ])."\n");
    }

    public function test_lite_mode_leaves_the_tarpit_out(): void
    {
        $this->assertNull(config('snare.collector.url'));
        $this->assertSame(['/backup/', '/old-admin/', '/api/v0/'], config('snare.tarpit.paths'));

        $body = $this->get('/robots.txt')->getContent();

        $this->assertStringNotContainsString('/backup/', $body);
        $this->assertStringNotContainsString('/old-admin/', $body);
        $this->assertStringNotContainsString('/api/v0/', $body);
    }

    protected function fullModeWithOddTarpitPaths($app): void
    {
        $this->fullMode($app);
        $app['config']->set('snare.tarpit.paths', [
            '/files/', '/files/', 'no-slash/', "/evil\nAllow: /", '/sp ace/', 42, null, ['/x/'], '/ok.v2/~a-b_c',
        ]);
    }

    #[DefineEnvironment('fullModeWithOddTarpitPaths')]
    public function test_only_plain_tarpit_paths_are_listed_once(): void
    {
        Http::fake();
        Http::preventStrayRequests();

        // No line break, space, relative path or non-string gets through; duplicates once.
        $this->withServerVariables(self::LAB)->get('/robots.txt')->assertContent(implode("\n", [
            'User-agent: *',
            'Disallow: /.env',
            'Disallow: /backup.sql',
            'Disallow: /config.php.bak',
            'Disallow: /admin/login',
            'Disallow: /files/',
            'Disallow: /ok.v2/~a-b_c',
            'Disallow: /staging-c4mhxtjksyli/',
        ])."\n");
    }

    protected function withExtraRulesAndChangedDecoys($app): void
    {
        $app['config']->set('snare.robots.extra', ['User-agent: *', 'Disallow: /private/']);
        $app['config']->set('snare.decoys.sql_dump.enabled', false);
        $app['config']->set('snare.decoys.admin_login.path', '/backend/sign-in');
    }

    #[DefineEnvironment('withExtraRulesAndChangedDecoys')]
    public function test_follows_config_and_appends_the_apps_rules(): void
    {
        $body = $this->withServerVariables(self::LAB)->get('/robots.txt')->getContent();

        $this->assertSame(implode("\n", [
            'User-agent: *',
            'Disallow: /.env',
            'Disallow: /config.php.bak',
            'Disallow: /backend/sign-in',
            'Disallow: /staging-c4mhxtjksyli/',
            '',
            'User-agent: *',
            'Disallow: /private/',
        ])."\n", $body);
    }

    protected function appHasItsOwnRobots($app): void
    {
        $app['router']->get('/robots.txt', fn () => 'the real robots');
    }

    #[DefineEnvironment('appHasItsOwnRobots')]
    public function test_the_apps_own_robots_route_wins(): void
    {
        $this->get('/robots.txt')->assertContent('the real robots');
        $this->assertSame(0, SnareEvent::count());
        $this->assertStringContainsString(
            'already has a route',
            $this->app->make(DecoyRoutes::class)->skipped()['robots'],
        );
    }

    protected function robotsOff($app): void
    {
        $app['config']->set('snare.robots.enabled', false);
    }

    #[DefineEnvironment('robotsOff')]
    public function test_disabled_robots_has_no_route(): void
    {
        $this->get('/robots.txt')->assertNotFound();
        $this->assertSame(0, SnareEvent::count());
        // The decoys themselves are unaffected.
        $this->get('/.env')->assertOk();
    }

    protected function noSecret($app): void
    {
        $this->snareSecret = null;
    }

    #[DefineEnvironment('noSecret')]
    public function test_no_secret_means_no_route(): void
    {
        $this->get('/robots.txt')->assertNotFound();
        $this->assertSame('SNARE_SECRET is not set', $this->app->make(DecoyRoutes::class)->skipped()['robots']);
    }

    public function test_robots_is_not_listed_as_a_decoy(): void
    {
        // snare:check walks the decoys; robots joins it on purpose in Step 6b.
        $this->assertArrayNotHasKey('robots', $this->app->make(DecoyRoutes::class)->registered());
        $this->assertArrayNotHasKey('robots', config('snare.decoys'));
    }
}
