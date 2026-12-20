<?php

namespace AgentSnare\LaravelSnare\Collector;

use RuntimeException;

/**
 * The collector did not accept an event. Reported to the app's log / error
 * tracker; never shown to a visitor. Messages carry the event_id and status
 * only: no IP, user agent or other event content (personal data).
 */
final class CollectorException extends RuntimeException
{
    public static function rejected(?string $eventId, int $status, array $fields = []): self
    {
        $why = match (true) {
            $status === 401 => 'signature rejected (is SNARE_SECRET the same on both sides? are the clocks in sync?)',
            $status === 422 => 'invalid event'.($fields ? ' (fields: '.implode(', ', $fields).')' : ''),
            $status === 413 => 'event too large',
            $status >= 300 && $status < 400 => 'redirect (not followed: check SNARE_COLLECTOR_URL)',
            default => 'unexpected answer',
        };

        return new self("snare-collector: event {$eventId} not stored, HTTP {$status}: {$why}");
    }

    public static function unreachable(?string $eventId, string $reason): self
    {
        return new self("snare-collector: event {$eventId} not sent, collector unreachable: {$reason}");
    }
}
