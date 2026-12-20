<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Collector\CollectorException;
use AgentSnare\LaravelSnare\Collector\CollectorForwarder;
use AgentSnare\LaravelSnare\Jobs\RecordDecoyHit;
use AgentSnare\LaravelSnare\Jobs\RecordDetection;
use AgentSnare\LaravelSnare\Jobs\SendEventToCollector;
use AgentSnare\LaravelSnare\Models\SnareEvent;
use Illuminate\Database\QueryException;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\Client\Request;
use Illuminate\Support\Facades\Bus;
use Illuminate\Support\Facades\Exceptions;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Queue;
use Illuminate\Support\Facades\Schema;

/**
 * v0.4 Step 8b: stored events are handed to the collector, after the response.
 */
class CollectorWiringTest extends TestCase
{
    use RefreshDatabase;

    private const URL = 'http://collector:8000';

    /** Secret test-secret + app name Harbor Parts Co. (CanaryTest vectors). */
    private const SITE_KEY = 'hpc_live_BiUXctyF82Jg14r3X68F5crw43p8WPzc';

    protected function defineEnvironment($app): void
    {
        $app['config']->set('snare.secret', 'test-secret');
        $app['config']->set('snare.collector.url', self::URL);
        $app['config']->set('app.name', 'Harbor Parts Co.');
        $app['config']->set('session.driver', 'array');
    }

    protected function defineRoutes($router): void
    {
        $router->get('/', fn () => 'the real home page');
        $router->get('/api/orders', fn () => response()->json(['message' => 'Unauthenticated.'], 401));
    }

    protected function setUp(): void
    {
        parent::setUp();
        Exceptions::fake();
    }

    /** @return list<array<string, mixed>> decoded bodies sent to the collector */
    private function sentBodies(): array
    {
        return Http::recorded()->map(fn ($pair) => json_decode($pair[0]->body(), true))->all();
    }

    public function test_nothing_is_sent_while_the_request_runs(): void
    {
        Bus::fake();

        $this->get('/.env')->assertOk();
        $this->withHeader('X-Api-Key', self::SITE_KEY)->get('/api/orders');

        // Only the after-response jobs were dispatched; the send happens inside them.
        Bus::assertDispatchedAfterResponse(RecordDecoyHit::class);
        Bus::assertDispatchedAfterResponse(RecordDetection::class);
        Bus::assertNotDispatched(SendEventToCollector::class);
    }

    public function test_a_decoy_hit_is_sent_as_its_stored_row(): void
    {
        Http::fake([self::URL.'/*' => Http::response(['status' => 'stored'], 202)]);

        $this->get('/.env')->assertOk();

        $row = SnareEvent::sole();
        [$body] = $this->sentBodies();
        $this->assertSame($row->event_id, $body['event_id']);
        $this->assertSame(['decoy_hit', 'env_file', '/.env', 200, $row->session_key],
            [$body['type'], $body['decoy'], $body['path'], $body['status'], $body['session_key']]);
        $this->assertSame($row->created_at->utc()->format('Y-m-d\TH:i:s\Z'), $body['created_at']);
        Exceptions::assertNothingReported();
    }

    public function test_detections_are_sent_one_request_per_event(): void
    {
        Http::fake([self::URL.'/*' => Http::response([], 202)]);

        $this->withHeader('X-Api-Key', self::SITE_KEY)->get('/api/orders?db=db.harbor-parts-co.internal');

        $this->assertSame(2, SnareEvent::count());
        $this->assertEqualsCanonicalizing(SnareEvent::pluck('event_id')->all(), array_column($this->sentBodies(), 'event_id'));
        $this->assertEqualsCanonicalizing(['site key, in header x-api-key', 'site marker, in query'],
            array_column($this->sentBodies(), 'detail'));
    }

    public function test_by_default_the_send_runs_in_the_same_process_not_on_the_queue(): void
    {
        Bus::fake([SendEventToCollector::class]); // fake only the send; RecordDecoyHit runs for real

        $this->get('/.env')->assertOk();

        Bus::assertDispatchedSync(SendEventToCollector::class,
            fn (SendEventToCollector $job) => $job->event['event_id'] === SnareEvent::sole()->event_id);
    }

    public function test_queue_mode_pushes_the_send_onto_the_queue(): void
    {
        config()->set('snare.collector.queue', true);
        Queue::fake();

        $this->get('/.env')->assertOk();

        Queue::assertPushed(SendEventToCollector::class,
            fn (SendEventToCollector $job) => $job->event['event_id'] === SnareEvent::sole()->event_id);
    }

    public function test_lite_mode_sends_nothing(): void
    {
        config()->set('snare.collector.url', null);
        Http::fake();
        Bus::fake([SendEventToCollector::class]);

        $this->get('/.env')->assertOk();
        $this->withHeader('X-Api-Key', self::SITE_KEY)->get('/api/orders');

        $this->assertSame(2, SnareEvent::count());
        Bus::assertNotDispatched(SendEventToCollector::class);
        Http::assertNothingSent();
    }

    public function test_a_down_collector_keeps_the_response_and_the_local_row(): void
    {
        Http::fake(fn () => throw new ConnectionException('Connection refused'));

        $this->get('/.env')->assertOk()->assertSee('APP_KEY');

        $this->assertSame(1, SnareEvent::count());
        Exceptions::assertReported(CollectorException::class);
    }

    public function test_a_failing_queue_keeps_the_response_and_the_local_row(): void
    {
        // Laravel's default queue is "database"; here its jobs table doesn't exist.
        config()->set('snare.collector.queue', true);
        config()->set('queue.default', 'database');
        Http::fake();

        $this->get('/.env')->assertOk();

        $this->assertSame(1, SnareEvent::count());
        Exceptions::assertReported(QueryException::class);
        Http::assertNothingSent();
    }

    public function test_forward_itself_never_throws(): void
    {
        // Not only behind Laravel's after-response rescue(): safe for any caller.
        config()->set('snare.collector.queue', true);
        config()->set('queue.default', 'database');
        $event = SnareEvent::create(['type' => 'decoy_hit', 'decoy' => 'env_file', 'method' => 'GET',
            'path' => '/.env', 'status' => 200]);

        CollectorForwarder::forward($event);

        Exceptions::assertReported(QueryException::class);
    }

    public function test_an_event_that_was_not_stored_is_not_sent(): void
    {
        Http::fake();
        Schema::drop('snare_events');

        $this->get('/.env')->assertOk();
        $this->withHeader('X-Api-Key', self::SITE_KEY)->get('/api/orders');

        Http::assertNothingSent();
        Exceptions::assertReported(QueryException::class);
    }
}
