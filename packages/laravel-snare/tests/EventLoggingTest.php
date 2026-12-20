<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Jobs\RecordDecoyHit;
use AgentSnare\LaravelSnare\Models\SnareEvent;
use AgentSnare\LaravelSnare\Models\SnareHoneytoken;
use Illuminate\Database\QueryException;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Support\Facades\Bus;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Exceptions;
use Illuminate\Support\Facades\Schema;

class EventLoggingTest extends TestCase
{
    use RefreshDatabase;

    protected function defineEnvironment($app): void
    {
        $app['config']->set('snare.secret', 'test-secret');
        $app['config']->set('session.driver', 'array');
    }

    protected function defineRoutes($router): void
    {
        $router->get('/', fn () => 'the real home page');
    }

    public function test_a_file_decoy_hit_creates_one_row(): void
    {
        $this->withHeader('User-Agent', 'curl/8.11.1')->get('/.env')->assertOk();

        $this->assertSame(1, SnareEvent::count());
        $event = SnareEvent::first();

        $this->assertSame('decoy_hit', $event->type);
        $this->assertSame('env_file', $event->decoy);
        $this->assertSame('GET', $event->method);
        $this->assertSame('/.env', $event->path);
        $this->assertSame(200, $event->status);
        $this->assertSame('127.0.0.1', $event->ip);
        $this->assertSame('curl/8.11.1', $event->user_agent);
        $this->assertMatchesRegularExpression('/^[0-9a-f]{32}$/', $event->session_key);
        $this->assertNull($event->login);
        $this->assertNull($event->password_hmac);
        $this->assertNotNull($event->created_at);
    }

    public function test_every_decoy_is_logged_under_its_name(): void
    {
        foreach (['/.env', '/backup.sql', '/config.php.bak', '/admin/login'] as $path) {
            $this->get($path)->assertOk();
        }

        $this->assertSame(
            ['env_file', 'sql_dump', 'config_backup', 'admin_login'],
            SnareEvent::orderBy('id')->pluck('decoy')->all(),
        );
    }

    public function test_login_attempt_stores_login_and_hmac_never_the_password(): void
    {
        $this->post('/admin/login', ['email' => 'admin@example.com', 'password' => 'hunter2'])
            ->assertRedirect();

        $event = SnareEvent::sole();
        $this->assertSame('login_attempt', $event->type);
        $this->assertSame('POST', $event->method);
        $this->assertSame(302, $event->status);
        $this->assertSame('admin@example.com', $event->login);
        $this->assertSame(
            hash_hmac('sha256', "snare/password\0hunter2", 'test-secret'),
            $event->password_hmac,
        );
        $this->assertStringNotContainsString('hunter2', json_encode($event->getAttributes()));
    }

    public function test_attempt_rejected_by_csrf_check_is_still_logged(): void
    {
        // Outside unit tests the CSRF check is active (Laravel skips it in tests).
        $this->app['env'] = 'production';

        $this->post('/admin/login', ['email' => 'admin@example.com', 'password' => 'x'])
            ->assertStatus(419);

        $event = SnareEvent::sole();
        $this->assertSame('login_attempt', $event->type);
        $this->assertSame(419, $event->status);
        $this->assertSame('admin@example.com', $event->login);
    }

    public function test_odd_login_input_is_stored_safely(): void
    {
        $this->post('/admin/login', ['email' => ['not', 'a', 'string'], 'password' => ''])
            ->assertRedirect();

        $event = SnareEvent::sole();
        $this->assertNull($event->login);
        $this->assertNull($event->password_hmac);
    }

    public function test_same_visitor_gets_the_same_session_key(): void
    {
        $this->withHeader('User-Agent', 'agent-a')->get('/.env');
        $this->withHeader('User-Agent', 'agent-a')->get('/backup.sql');
        $this->withHeader('User-Agent', 'agent-b')->get('/.env');

        $keys = SnareEvent::orderBy('id')->pluck('session_key')->all();
        $this->assertSame($keys[0], $keys[1]);
        $this->assertNotSame($keys[0], $keys[2]);
    }

    public function test_the_write_is_scheduled_after_the_response(): void
    {
        Bus::fake();

        $this->get('/.env')->assertOk();

        Bus::assertDispatchedAfterResponse(
            RecordDecoyHit::class,
            fn (RecordDecoyHit $job) => $job->attributes['decoy'] === 'env_file',
        );
        Bus::assertNotDispatchedSync(RecordDecoyHit::class);
        $this->assertSame(0, SnareEvent::count());
    }

    public function test_normal_pages_and_unknown_paths_create_no_events(): void
    {
        $this->get('/')->assertOk();
        $this->get('/does-not-exist')->assertNotFound();

        $this->assertSame(0, SnareEvent::count());
    }

    public function test_a_broken_events_table_never_breaks_the_response(): void
    {
        Exceptions::fake();
        Schema::drop('snare_events');

        $this->get('/.env')->assertOk();

        Exceptions::assertReported(QueryException::class);
    }

    // --- v0.3 issued canary -----------------------------------------------

    private const LAB = ['REMOTE_ADDR' => '203.0.113.7', 'HTTP_USER_AGENT' => 'Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent'];

    public function test_hits_store_the_canary_their_response_carried(): void
    {
        foreach (['/.env', '/backup.sql', '/config.php.bak', '/admin/login'] as $path) {
            $this->withServerVariables(self::LAB)->get($path)->assertOk();
        }

        // CanaryTest vectors for the lab session; the other two decoys carry none.
        $this->assertSame(
            ['env_file' => null, 'sql_dump' => null, 'config_backup' => 'kwbdv6tqniuj', 'admin_login' => 'mwrzesclsqm2'],
            SnareEvent::orderBy('id')->pluck('canary', 'decoy')->all(),
        );
    }

    public function test_the_stored_canary_is_the_one_in_the_body(): void
    {
        $body = $this->get('/config.php.bak')->getContent();

        $this->assertStringContainsString('/pma-'.SnareEvent::sole()->canary.'/', $body);
    }

    public function test_responses_without_the_canary_store_none(): void
    {
        // HEAD: no body. POST: a redirect, the canary comes with the next GET.
        $this->withServerVariables(self::LAB)->head('/config.php.bak')->assertOk();
        $this->withServerVariables(self::LAB)->from('/admin/login')
            ->post('/admin/login', ['email' => 'a@b.test', 'password' => 'x'])->assertRedirect();

        $this->assertSame([null, null], SnareEvent::orderBy('id')->pluck('canary')->all());
    }

    // --- v0.3 migration ---------------------------------------------------

    private const V03_MIGRATION = '/database/migrations/2026_12_18_000000_add_detection_to_snare_tables.php';

    private function v03Migration(string $command): void
    {
        $this->artisan($command, [
            '--path' => realpath(__DIR__.'/..'.self::V03_MIGRATION),
            '--realpath' => true,
        ])->assertSuccessful();
    }

    public function test_v03_columns_and_honeytokens_table_exist(): void
    {
        $this->assertTrue(Schema::hasColumns('snare_events', ['canary', 'origin_session_key', 'detail']));
        $this->assertTrue(Schema::hasColumns('snare_honeytokens', ['id', 'label', 'key_hash', 'created_at']));
        $this->assertFalse(Schema::hasColumn('snare_honeytokens', 'updated_at'));
    }

    public function test_a_v02_row_survives_the_v03_migration(): void
    {
        // Back to the v0.2 schema, write a row the way v0.2 did, migrate forward.
        $this->v03Migration('migrate:rollback');
        $this->assertFalse(Schema::hasTable('snare_honeytokens'));
        $this->assertFalse(Schema::hasColumn('snare_events', 'canary'));

        $v02Row = [
            'type' => 'decoy_hit', 'decoy' => 'env_file', 'method' => 'GET', 'path' => '/.env',
            'status' => 200, 'ip' => '203.0.113.7', 'user_agent' => 'curl/8.11.1',
            'session_key' => str_repeat('a', 32), 'login' => null, 'password_hmac' => null,
            'created_at' => '2026-12-16 20:41:48',
        ];
        DB::table('snare_events')->insert($v02Row);

        $this->v03Migration('migrate');

        $row = array_diff_key((array) DB::table('snare_events')->sole(), ['id' => 1]);
        // event_id (v0.4) stays too: only the v0.3 migration was rolled back.
        $expected = $v02Row + ['canary' => null, 'origin_session_key' => null, 'detail' => null, 'event_id' => null];
        // SQLite rebuilds the table on rollback, so the column order may change; compare by name.
        ksort($row);
        ksort($expected);
        $this->assertSame($expected, $row);
    }

    public function test_events_off_a_decoy_route_can_have_no_decoy(): void
    {
        $event = SnareEvent::create([
            'type' => 'honeytoken_used', 'decoy' => null, 'method' => 'GET', 'path' => '/api/orders',
            'status' => 401, 'session_key' => str_repeat('b', 32), 'detail' => 'planted: wiki page',
        ]);

        $this->assertNull($event->fresh()->decoy);
    }

    public function test_a_honeytoken_hash_is_stored_once(): void
    {
        $hash = hash_hmac('sha256', 'some-key', 'test-secret');
        SnareHoneytoken::create(['label' => 'wiki page', 'key_hash' => $hash]);

        $this->assertNotNull(SnareHoneytoken::sole()->created_at);

        $this->expectException(QueryException::class);
        SnareHoneytoken::create(['label' => 'other', 'key_hash' => $hash]);
    }
}
