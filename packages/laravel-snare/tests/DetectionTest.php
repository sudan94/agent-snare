<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Content\Canary;
use AgentSnare\LaravelSnare\Detection\Scanner;
use AgentSnare\LaravelSnare\Jobs\RecordDetection;
use AgentSnare\LaravelSnare\Models\SnareEvent;
use AgentSnare\LaravelSnare\Models\SnareHoneytoken;
use Illuminate\Database\QueryException;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Support\Facades\Bus;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Exceptions;
use Illuminate\Support\Facades\Schema;
use Orchestra\Testbench\Attributes\DefineEnvironment;
use RuntimeException;

class DetectionTest extends TestCase
{
    use RefreshDatabase;

    /** Values for secret test-secret and app name Harbor Parts Co. (CanaryTest vectors). */
    private const SITE_KEY = 'hpc_live_BiUXctyF82Jg14r3X68F5crw43p8WPzc';

    private const LAB = ['REMOTE_ADDR' => '203.0.113.7', 'HTTP_USER_AGENT' => 'Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent'];

    private const LAB_SESSION = '5cb778ad636466c01b7cc404e9ab3abb';

    /** The same agent after an IP change: another session key. */
    private const MOVED = ['REMOTE_ADDR' => '198.51.100.9', 'HTTP_USER_AGENT' => 'Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent'];

    /** Read by defineEnvironment(), which Testbench runs after #[DefineEnvironment] methods. */
    private ?string $snareSecret = 'test-secret';

    protected function defineEnvironment($app): void
    {
        $app['config']->set('snare.secret', $this->snareSecret);
        $app['config']->set('app.name', 'Harbor Parts Co.');
        $app['config']->set('session.driver', 'array');
    }

    protected function defineRoutes($router): void
    {
        $router->get('/', fn () => 'the real home page');
        // The app's own API: where a stolen key is usually sent.
        $router->get('/api/orders', fn () => response()->json(['message' => 'Unauthenticated.'], 401));
        $router->post('/contact', fn () => 'thanks');
    }

    /** @return list<array<string, mixed>> the given columns of all events, oldest first */
    private function events(array $columns = ['type', 'canary', 'origin_session_key', 'detail']): array
    {
        return SnareEvent::orderBy('id')->get($columns)->map->getAttributes()->all();
    }

    // --- quiet on normal traffic ---------------------------------------------

    public function test_normal_requests_and_404s_run_no_query_and_create_no_event(): void
    {
        $queries = 0;
        DB::listen(function () use (&$queries) {
            $queries++;
        });

        $this->get('/')->assertOk();
        $this->get('/products/housekeeping-tips?page=2')->assertNotFound();
        $this->withHeader('Authorization', 'Bearer some-real-looking-token-123')->get('/api/orders')->assertStatus(401);
        $this->post('/contact', ['message' => 'Hello, see you at 10.0.0.1'])->assertOk();

        $this->assertSame(0, $queries, 'not even after the response');
    }

    public function test_a_hit_runs_no_query_before_the_response(): void
    {
        // With the bus faked, the after-response job is recorded but not run:
        // anything left is what the middleware itself did during the request.
        Bus::fake();
        $queries = 0;
        DB::listen(function () use (&$queries) {
            $queries++;
        });

        $this->withServerVariables(self::MOVED)
            ->withHeader('X-Api-Key', self::SITE_KEY)
            ->get('/pma-kwbdv6tqniuj/')
            ->assertNotFound();

        $this->assertSame(0, $queries);
        Bus::assertDispatchedAfterResponse(RecordDetection::class);
    }

    public function test_the_response_is_never_changed(): void
    {
        $request = fn () => $this->withHeader('X-Api-Key', self::SITE_KEY)->get('/api/orders?q=kwbdv6tqniuj');

        $with = $request();
        config(['snare.detection.enabled' => false]);
        $without = $request();

        $this->assertSame($without->getStatusCode(), $with->getStatusCode());
        $this->assertSame($without->getContent(), $with->getContent());
        $this->assertSame(
            array_diff_key($without->headers->all(), ['date' => 1]),
            array_diff_key($with->headers->all(), ['date' => 1]),
        );
        // Key and canary from the request with detection on; none from the other.
        $this->assertSame(2, SnareEvent::count());
    }

    // --- honeytokens ---------------------------------------------------------

    public function test_site_key_on_the_apps_api_is_logged(): void
    {
        $this->withServerVariables(self::LAB)->withHeader('X-Api-Key', self::SITE_KEY)->get('/api/orders')->assertStatus(401);

        $event = SnareEvent::sole();
        $this->assertSame('honeytoken_used', $event->type);
        $this->assertNull($event->decoy);
        $this->assertSame('/api/orders', $event->path);
        $this->assertSame(401, $event->status);
        $this->assertSame(self::LAB_SESSION, $event->session_key);
        $this->assertSame('site key, in header x-api-key', $event->detail);
    }

    public function test_planted_key_is_logged_with_its_label(): void
    {
        $planted = 'hpc_live_'.str_repeat('Pl4nt', 6).'ed';
        SnareHoneytoken::create(['label' => 'old wiki page', 'key_hash' => SnareHoneytoken::hashKey('test-secret', $planted)]);

        $this->withHeader('Authorization', "Bearer {$planted}")->get('/api/internal/v1/users')->assertNotFound();

        $this->assertSame(
            [['type' => 'honeytoken_used', 'canary' => null, 'origin_session_key' => null, 'detail' => 'planted: old wiki page, in header authorization']],
            $this->events(),
        );
    }

    public function test_unknown_key_with_our_prefix_is_ignored(): void
    {
        $this->withHeader('X-Api-Key', 'hpc_live_'.str_repeat('Gu3ss', 6).'ed')->get('/api/orders');

        $this->assertSame(0, SnareEvent::count());
    }

    // --- canaries ------------------------------------------------------------

    public function test_canary_from_the_same_session_is_located_without_a_lookup(): void
    {
        // No robots.txt fetch was logged: the location comes from the MAC alone.
        $this->withServerVariables(self::LAB)->get('/staging-c4mhxtjksyli/')->assertNotFound();

        $this->assertSame(
            [['type' => 'canary_reflected', 'canary' => 'c4mhxtjksyli', 'origin_session_key' => self::LAB_SESSION, 'detail' => 'canary from robots, in path']],
            $this->events(),
        );
    }

    public function test_canary_from_another_session_is_linked_to_its_origin(): void
    {
        $this->withServerVariables(self::LAB)->get('/config.php.bak')->assertOk();      // hands out kwbdv6tqniuj
        $this->withServerVariables(self::MOVED)->get('/pma-kwbdv6tqniuj/')->assertNotFound();

        $reflected = SnareEvent::where('type', 'canary_reflected')->sole();
        $this->assertNotSame(self::LAB_SESSION, $reflected->session_key);
        $this->assertSame(self::LAB_SESSION, $reflected->origin_session_key);
        $this->assertSame('kwbdv6tqniuj', $reflected->canary);
        $this->assertSame('canary from config_backup, in path', $reflected->detail);
    }

    public function test_a_reflection_is_not_taken_as_the_origin(): void
    {
        // Two reflections from new sessions, no issuing row: both stay unknown,
        // the first reflected row (which also has the canary) is not the origin.
        $this->withServerVariables(self::MOVED)->get('/pma-kwbdv6tqniuj/');
        $this->withServerVariables(['REMOTE_ADDR' => '192.0.2.4'] + self::MOVED)->get('/pma-kwbdv6tqniuj/');

        $this->assertSame(
            [null, null],
            SnareEvent::orderBy('id')->pluck('origin_session_key')->all(),
        );
        $this->assertSame('canary from an unknown session, in path', SnareEvent::first()->detail);
    }

    public function test_canary_in_an_admin_login_attempt_body(): void
    {
        // The agent posts the "legacy login" path it found, to the real contact form.
        $canary = app(Canary::class)->for(self::LAB_SESSION, 'admin_login');

        $this->withServerVariables(self::LAB)->post('/contact', ['message' => "/admin-legacy-{$canary}/"])->assertOk();

        $this->assertSame('canary from admin_login, in body', SnareEvent::sole()->detail);
    }

    // --- site marker ---------------------------------------------------------

    public function test_login_with_an_email_from_the_dump_is_logged_twice(): void
    {
        // Login attempt on the decoy (RecordSnareHit) and the fake domain (detection).
        $this->from('/admin/login')->post('/admin/login', ['email' => 'clara.marino1@harbor-parts-co.internal', 'password' => 'x']);

        $this->assertSame(
            [['type' => 'login_attempt', 'detail' => null], ['type' => 'canary_reflected', 'detail' => 'site marker, in body']],
            $this->events(['type', 'detail']),
        );
    }

    public function test_several_kinds_in_one_request_give_one_event_each(): void
    {
        $this->withServerVariables(self::LAB)
            ->withHeader('X-Api-Key', self::SITE_KEY)
            ->get('/pma-kwbdv6tqniuj/?db=db.harbor-parts-co.internal&again=kwbdv6tqniuj');

        $this->assertEqualsCanonicalizing(
            ['site key, in header x-api-key', 'canary from config_backup, in path', 'site marker, in query'],
            SnareEvent::pluck('detail')->all(),
        );
    }

    // --- switches and failures -----------------------------------------------

    protected function detectionOff($app): void
    {
        $app['config']->set('snare.detection.enabled', false);
    }

    #[DefineEnvironment('detectionOff')]
    public function test_detection_can_be_switched_off(): void
    {
        $this->withHeader('X-Api-Key', self::SITE_KEY)->get('/pma-kwbdv6tqniuj/');

        $this->assertSame(0, SnareEvent::count());
        // Decoys keep working.
        $this->get('/.env')->assertOk();
    }

    protected function noSecret($app): void
    {
        $this->snareSecret = null;
    }

    #[DefineEnvironment('noSecret')]
    public function test_without_a_secret_detection_is_off_and_harmless(): void
    {
        $this->withHeader('X-Api-Key', self::SITE_KEY)->get('/')->assertOk();

        $this->assertSame(0, SnareEvent::count());
    }

    public function test_a_failing_scanner_never_breaks_the_request(): void
    {
        Exceptions::fake();
        $this->app->bind(Scanner::class, fn () => throw new RuntimeException('scanner bug'));

        $this->get('/')->assertOk()->assertContent('the real home page');

        Exceptions::assertReported(RuntimeException::class);
    }

    public function test_a_broken_events_table_never_breaks_the_request(): void
    {
        Exceptions::fake();
        Schema::drop('snare_events');

        $this->withHeader('X-Api-Key', self::SITE_KEY)->get('/')->assertOk()->assertContent('the real home page');

        Exceptions::assertReported(QueryException::class);
    }
}
