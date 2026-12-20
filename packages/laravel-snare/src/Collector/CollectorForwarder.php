<?php

namespace AgentSnare\LaravelSnare\Collector;

use AgentSnare\LaravelSnare\Jobs\SendEventToCollector;
use AgentSnare\LaravelSnare\Models\SnareEvent;
use Illuminate\Support\Facades\Bus;
use Throwable;

/**
 * Hands a freshly stored event to SendEventToCollector (full mode).
 *
 * Called by RecordDecoyHit and RecordDetection, which themselves run after
 * the response. Only events that were stored locally are sent: no row, no
 * event_id, and Laravel and the collector should hold the same events.
 */
final class CollectorForwarder
{
    public static function forward(SnareEvent $event): void
    {
        if (! config('snare.collector.url')) {
            return; // lite mode
        }

        $job = new SendEventToCollector($event->getAttributes());

        try {
            if (config('snare.collector.queue')) {
                Bus::dispatch($job); // ShouldQueue: pushed onto the app's default queue
            } else {
                // We are already after the response (inside RecordDecoyHit /
                // RecordDetection), so send right here. ->afterResponse() would
                // also work (Application::terminate() re-counts its callback list,
                // so one added now still runs), but only adds a detour.
                Bus::dispatchSync($job);
            }
        } catch (Throwable $e) {
            // E.g. the queue's jobs table is missing. The local row is stored;
            // never let this become an error for the app. (Laravel's after-response
            // dispatch also wraps jobs in rescue(); this keeps forward() safe for
            // any caller, and lets RecordDetection go on with its next finding.)
            report($e);
        }
    }
}
