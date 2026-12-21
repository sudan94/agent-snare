<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Models\SnareEvent;
use AgentSnare\LaravelSnare\Models\SnareHoneytoken;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Support\Facades\Exceptions;

/**
 * The code the package README shows to app developers must keep working:
 * reacting to events with SnareEvent::created(), and querying them.
 */
class ReadmeExamplesTest extends TestCase
{
    use RefreshDatabase;

    protected function defineEnvironment($app): void
    {
        $app['config']->set('snare.secret', 'test-secret');
        $app['config']->set('app.name', 'Harbor Parts Co.');
        $app['config']->set('session.driver', 'array');
    }

    public function test_created_hook_sees_decoy_hits(): void
    {
        $seen = [];
        SnareEvent::created(function (SnareEvent $event) use (&$seen) {
            $seen[] = [$event->type, $event->decoy, $event->path];
        });

        $this->get('/.env')->assertOk();

        $this->assertSame([['decoy_hit', 'env_file', '/.env']], $seen);
    }

    public function test_created_hook_sees_a_planted_key_being_used(): void
    {
        $planted = 'hpc_live_'.str_repeat('Pl4nt', 6).'ed';
        SnareHoneytoken::create(['label' => 'old wiki page', 'key_hash' => SnareHoneytoken::hashKey('test-secret', $planted)]);
        $seen = [];
        SnareEvent::created(function (SnareEvent $event) use (&$seen) {
            if ($event->type === SnareEvent::TYPE_HONEYTOKEN_USED) {
                $seen[] = $event->detail;
            }
        });

        $this->withHeader('Authorization', "Bearer {$planted}")->get('/api/anything')->assertNotFound();

        $this->assertSame(['planted: old wiki page, in header authorization'], $seen);
    }

    public function test_a_failing_hook_never_breaks_the_response(): void
    {
        Exceptions::fake();
        SnareEvent::created(fn () => throw new \RuntimeException('Slack is down'));

        $this->get('/.env')->assertOk();

        // The row is written before the hook runs; the error goes to the app's log.
        $this->assertSame(1, SnareEvent::count());
        Exceptions::assertReported(\RuntimeException::class);
    }

    public function test_query_example(): void
    {
        $this->get('/.env');
        $this->get('/backup.sql');

        $recent = SnareEvent::query()
            ->whereIn('type', [SnareEvent::TYPE_HONEYTOKEN_USED, SnareEvent::TYPE_CANARY_REFLECTED, SnareEvent::TYPE_DECOY_HIT])
            ->where('created_at', '>=', now()->subDay())
            ->latest('created_at')
            ->get();

        $this->assertCount(2, $recent);
    }
}
