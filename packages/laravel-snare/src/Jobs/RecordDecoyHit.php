<?php

namespace AgentSnare\LaravelSnare\Jobs;

use AgentSnare\LaravelSnare\Collector\CollectorForwarder;
use AgentSnare\LaravelSnare\Models\SnareEvent;
use Illuminate\Foundation\Bus\Dispatchable;
use Throwable;

/**
 * Writes one snare_events row. Dispatched with ->afterResponse(), so it runs
 * in the same PHP process after the response has gone out: no queue worker
 * needed (lite mode), and the visitor never waits for the INSERT.
 *
 * It does not implement ShouldQueue on purpose. In full mode it then hands
 * the stored event to the collector (CollectorForwarder).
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
            $event = SnareEvent::create($this->attributes);
        } catch (Throwable $e) {
            // The response is already sent; a missing table (migration not run)
            // or a DB outage must not turn into an error for the app. It is
            // still reported to the app's log / error tracker.
            report($e);

            return; // not stored, so not sent either
        }

        CollectorForwarder::forward($event);
    }
}
