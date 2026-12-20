<?php

namespace AgentSnare\LaravelSnare\Jobs;

use AgentSnare\LaravelSnare\Collector\CollectorException;
use AgentSnare\LaravelSnare\Collector\EventSigner;
use Illuminate\Bus\Queueable;
use Illuminate\Contracts\Config\Repository;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Foundation\Bus\Dispatchable;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\Client\Factory;
use Illuminate\Queue\InteractsWithQueue;
use Illuminate\Queue\Jobs\SyncJob;
use Throwable;

/**
 * Sends one event to the snare-collector (full mode), signed as
 * docs/collector-protocol.md describes. The local snare_events row is
 * written either way; this only delivers a copy.
 *
 * Two ways it runs (chosen by the caller, v0.4 Step 8b):
 *   - after the response, in the same PHP process (default, no worker needed):
 *     one attempt; any failure is reported and dropped.
 *   - on the app's queue (snare.collector.queue = true): a failure the
 *     collector may recover from (unreachable, 5xx) is thrown, so the worker
 *     retries it ($tries / $backoff). A rejection (401, 422, ...) never gets
 *     better by retrying, so it is reported and not retried.
 *
 * ShouldQueue only matters for the queued path: dispatchAfterResponse() runs
 * the job synchronously no matter what.
 */
final class SendEventToCollector implements ShouldQueue
{
    use Dispatchable;
    use InteractsWithQueue;
    use Queueable;

    public int $tries = 3;

    /** @var list<int> seconds before the 2nd and 3rd attempt */
    public array $backoff = [10, 60];

    /**
     * @param  array<string, scalar|null>  $event  the row's attributes (incl. event_id); plain values, so it serializes for the queue
     */
    public function __construct(public readonly array $event)
    {
    }

    public function handle(Factory $http, Repository $config): void
    {
        $url = $config->get('snare.collector.url');
        if (! $url) {
            return; // lite mode
        }
        $eventId = $this->event['event_id'] ?? null;

        try {
            $signer = new EventSigner((string) $config->get('snare.secret'));
            $body = $signer->body($this->event);
            $timeout = (float) $config->get('snare.collector.timeout', 3);

            $response = $http
                ->timeout($timeout)
                ->connectTimeout($timeout)
                // A redirect would send the signed event (with IPs) to another host.
                ->withoutRedirecting()
                ->withHeaders($signer->headers($body, now()->getTimestamp()))
                ->withBody($body, 'application/json')
                ->post(rtrim((string) $url, '/').'/v1/events');
        } catch (ConnectionException $e) {
            $this->failTransient(CollectorException::unreachable($eventId, $e->getMessage()));

            return;
        } catch (Throwable $e) {
            report($e); // e.g. no SNARE_SECRET: a setup problem, retrying won't help

            return;
        }

        $status = $response->status();
        if ($status === 202 || $status === 200) {
            return; // stored, or already stored by an earlier attempt
        }

        $error = CollectorException::rejected($eventId, $status, (array) ($response->json('fields') ?? []));
        if ($status >= 500) {
            $this->failTransient($error);

            return;
        }
        report($error);
    }

    /** Collector down or broken for now: retry on a real queue, report otherwise. */
    private function failTransient(CollectorException $error): void
    {
        if ($this->job !== null && ! $this->job instanceof SyncJob) {
            throw $error; // the worker reports it and retries until $tries is used up
        }
        report($error);
    }
}
