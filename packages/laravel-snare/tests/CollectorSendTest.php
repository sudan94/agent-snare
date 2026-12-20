<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Collector\CollectorException;
use AgentSnare\LaravelSnare\Jobs\SendEventToCollector;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\Client\Request;
use Illuminate\Support\Carbon;
use Illuminate\Support\Facades\Exceptions;
use Illuminate\Support\Facades\Http;
use InvalidArgumentException;

/**
 * v0.4 Step 8a: the job that sends one event. Wiring (who dispatches it, and
 * how) is Step 8b.
 */
class CollectorSendTest extends TestCase
{
    private const URL = 'http://collector:8000';

    /** Spec vector A (docs/collector-protocol.md), byte for byte. */
    private const BODY_A = '{"v":1,"event_id":"0b6f2c1e-8a4d-4f7e-9c3b-2d5a6e7f8091","type":"decoy_hit","decoy":"config_backup","method":"GET","path":"/config.php.bak","status":200,"ip":"203.0.113.7","user_agent":"Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent","session_key":"5cb778ad636466c01b7cc404e9ab3abb","login":null,"password_hmac":null,"canary":"kwbdv6tqniuj","origin_session_key":null,"detail":null,"created_at":"2026-12-20T07:36:52Z"}';

    private const SIGNATURE_A = 'v1=d9d80f1b677484aa0e7b1434625531f983d435c7b3c73c1ec387972c2fa24076';

    /** Vector A as a snare_events row looks after insert (DB strings, extra columns). */
    private const ROW_A = [
        'id' => 7, 'event_id' => '0b6f2c1e-8a4d-4f7e-9c3b-2d5a6e7f8091', 'type' => 'decoy_hit', 'decoy' => 'config_backup',
        'method' => 'GET', 'path' => '/config.php.bak', 'status' => '200', 'ip' => '203.0.113.7',
        'user_agent' => 'Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent', 'session_key' => '5cb778ad636466c01b7cc404e9ab3abb',
        'login' => null, 'password_hmac' => null, 'canary' => 'kwbdv6tqniuj', 'origin_session_key' => null,
        'detail' => null, 'created_at' => '2026-12-20 07:36:52',
    ];

    protected function defineEnvironment($app): void
    {
        $app['config']->set('snare.secret', 'test-secret');
        $app['config']->set('snare.collector.url', self::URL);
        $app['config']->set('app.timezone', 'UTC');
    }

    protected function setUp(): void
    {
        parent::setUp();
        Carbon::setTestNow(Carbon::createFromTimestamp(1797752212)); // vector A's timestamp
        Exceptions::fake();
    }

    private function send(array $row = self::ROW_A): SendEventToCollector
    {
        $job = new SendEventToCollector($row);
        $this->app->call([$job, 'handle']);

        return $job;
    }

    public function test_it_posts_the_spec_body_and_signature(): void
    {
        Http::fake([self::URL.'/*' => Http::response(['status' => 'stored'], 202)]);

        $this->send();

        Http::assertSentCount(1);
        Http::assertSent(fn (Request $r) => $r->method() === 'POST'
            && $r->url() === self::URL.'/v1/events'
            && $r->body() === self::BODY_A
            && $r->header('X-Snare-Timestamp') === ['1797752212']
            && $r->header('X-Snare-Signature') === [self::SIGNATURE_A]
            && $r->header('Content-Type') === ['application/json']);
        Exceptions::assertNothingReported();
    }

    public function test_a_trailing_slash_in_the_url_is_fine(): void
    {
        config()->set('snare.collector.url', self::URL.'/');
        Http::fake([self::URL.'/*' => Http::response([], 202)]);

        $this->send();

        Http::assertSent(fn (Request $r) => $r->url() === self::URL.'/v1/events');
    }

    public function test_a_duplicate_answer_counts_as_delivered(): void
    {
        Http::fake([self::URL.'/*' => Http::response(['status' => 'duplicate'], 200)]);

        $this->send();

        Exceptions::assertNothingReported();
    }

    public function test_lite_mode_sends_nothing(): void
    {
        config()->set('snare.collector.url', null);
        Http::fake();

        $this->send();

        Http::assertNothingSent();
        Exceptions::assertNothingReported();
    }

    public function test_a_rejected_signature_is_reported_without_event_content(): void
    {
        Http::fake([self::URL.'/*' => Http::response(['error' => 'unauthorized'], 401)]);

        $this->send();

        Exceptions::assertReported(fn (CollectorException $e) => str_contains($e->getMessage(), 'HTTP 401')
            && str_contains($e->getMessage(), self::ROW_A['event_id'])
            && str_contains($e->getMessage(), 'SNARE_SECRET')
            && ! str_contains($e->getMessage(), '203.0.113.7')
            && ! str_contains($e->getMessage(), 'snare-lab-agent'));
    }

    public function test_an_invalid_event_is_reported_with_the_field_names(): void
    {
        Http::fake([self::URL.'/*' => Http::response(['error' => 'invalid event', 'fields' => ['canary', 'status']], 422)]);

        $this->send();

        Exceptions::assertReported(fn (CollectorException $e) => str_contains($e->getMessage(), 'HTTP 422')
            && str_contains($e->getMessage(), 'fields: canary, status'));
    }

    public function test_after_the_response_a_down_collector_is_reported_not_thrown(): void
    {
        Http::fake(fn () => throw new ConnectionException('Connection refused'));

        $this->send(); // no exception: the response is already out

        Exceptions::assertReported(fn (CollectorException $e) => str_contains($e->getMessage(), 'unreachable'));
    }

    public function test_after_the_response_a_server_error_is_reported_not_thrown(): void
    {
        Http::fake([self::URL.'/*' => Http::response('oops', 500)]);

        $this->send();

        Exceptions::assertReported(fn (CollectorException $e) => str_contains($e->getMessage(), 'HTTP 500'));
    }

    public function test_through_the_real_sync_dispatcher_a_down_collector_is_not_thrown(): void
    {
        // dispatchAfterResponse() ends in dispatchSync(): the job then runs as a SyncJob.
        Http::fake(fn () => throw new ConnectionException('Connection refused'));

        SendEventToCollector::dispatchSync(self::ROW_A);

        Exceptions::assertReported(fn (CollectorException $e) => str_contains($e->getMessage(), 'unreachable'));
    }

    public function test_on_a_queue_a_down_collector_is_thrown_so_the_worker_retries(): void
    {
        Http::fake(fn () => throw new ConnectionException('Connection refused'));
        $job = (new SendEventToCollector(self::ROW_A))->withFakeQueueInteractions();

        $this->expectException(CollectorException::class);
        $this->app->call([$job, 'handle']);
    }

    public function test_on_a_queue_a_server_error_is_thrown_so_the_worker_retries(): void
    {
        Http::fake([self::URL.'/*' => Http::response('oops', 503)]);
        $job = (new SendEventToCollector(self::ROW_A))->withFakeQueueInteractions();

        $this->expectException(CollectorException::class);
        $this->app->call([$job, 'handle']);
    }

    public function test_on_a_queue_a_rejection_is_reported_and_not_retried(): void
    {
        Http::fake([self::URL.'/*' => Http::response(['error' => 'unauthorized'], 401)]);
        $job = (new SendEventToCollector(self::ROW_A))->withFakeQueueInteractions();

        $this->app->call([$job, 'handle']); // no exception: retrying can't fix a wrong secret

        $job->assertNotFailed();
        $job->assertNotReleased();
        Exceptions::assertReported(CollectorException::class);
    }

    public function test_redirects_are_not_followed(): void
    {
        Http::fake([
            self::URL.'/*' => Http::response('', 302, ['Location' => 'http://elsewhere.invalid/steal']),
            'elsewhere.invalid/*' => Http::response([], 202),
        ]);

        $this->send();

        Http::assertSentCount(1);
        Http::assertNotSent(fn (Request $r) => str_contains($r->url(), 'elsewhere'));
        Exceptions::assertReported(fn (CollectorException $e) => str_contains($e->getMessage(), 'HTTP 302'));
    }

    public function test_the_configured_timeout_is_used(): void
    {
        config()->set('snare.collector.timeout', 2.5);
        $options = null;
        // A fake callback gets the Guzzle request options as its second argument.
        Http::fake(function (Request $r, array $o) use (&$options) {
            $options = $o;

            return Http::response([], 202);
        });

        $this->send();

        $this->assertSame(2.5, $options['timeout']);
        $this->assertSame(2.5, $options['connect_timeout']);
    }

    public function test_without_a_secret_nothing_is_sent_and_it_is_reported(): void
    {
        config()->set('snare.secret', '');
        Http::fake();

        $this->send();

        Http::assertNothingSent();
        Exceptions::assertReported(InvalidArgumentException::class);
    }

    public function test_it_can_go_on_a_queue_and_survives_serialization(): void
    {
        $job = new SendEventToCollector(self::ROW_A);

        $this->assertInstanceOf(ShouldQueue::class, $job);
        $this->assertSame(self::ROW_A, unserialize(serialize($job))->event);
        $this->assertSame(3, $job->tries);
    }
}
