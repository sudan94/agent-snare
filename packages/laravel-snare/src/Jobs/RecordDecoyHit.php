<?php

namespace AgentSnare\LaravelSnare\Jobs;

use AgentSnare\LaravelSnare\Models\SnareEvent;
use Illuminate\Foundation\Bus\Dispatchable;
use Throwable;

/**
 * Writes one snare_events row. Dispatched with ->afterResponse(), so it runs
 * in the same PHP process after the response has gone out: no queue worker
 * needed (lite mode), and the visitor never waits for the INSERT.
 *
 * It does not implement ShouldQueue on purpose. v0.4 adds the queued path
 * that sends events to the collector.
 */
final class RecordDecoyHit
{
    use Dispatchable;

    /** @param array<string, scalar|null> $attributes plain values, captured during the request */
    public function __construct(public readonly array $attributes)
    {
    }

    public function handle(): void
    {
        try {
            SnareEvent::create($this->attributes);
        } catch (Throwable $e) {
            // The response is already sent; a missing table (migration not run)
            // or a DB outage must not turn into an error for the app. It is
            // still reported to the app's log / error tracker.
            report($e);
        }
    }
}
