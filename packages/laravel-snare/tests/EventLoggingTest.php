<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Jobs\RecordDecoyHit;
use AgentSnare\LaravelSnare\Models\SnareEvent;
use Illuminate\Database\QueryException;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Support\Facades\Bus;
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
}
