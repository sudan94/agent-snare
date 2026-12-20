<?php

namespace AgentSnare\LaravelSnare\Collector;

use DateTimeInterface;
use DateTimeZone;
use InvalidArgumentException;

/**
 * Builds the signed request for one event, as docs/collector-protocol.md (v1)
 * describes. Pure: no HTTP, no clock (the caller passes the timestamp), no
 * database. Sending is SendEventToCollector's job (v0.4 Step 8).
 */
final class EventSigner
{
    public const HEADER_TIMESTAMP = 'X-Snare-Timestamp';

    public const HEADER_SIGNATURE = 'X-Snare-Signature';

    /** Body keys, in wire order. Part of the protocol: Python checks the same order. */
    public const FIELDS = [
        'v', 'event_id', 'type', 'decoy', 'method', 'path', 'status', 'ip', 'user_agent', 'session_key',
        'login', 'password_hmac', 'canary', 'origin_session_key', 'detail', 'created_at',
    ];

    private const LABEL = "snare/collector/v1\0";

    public function __construct(private readonly string $secret)
    {
        if ($secret === '') {
            throw new InvalidArgumentException('Events can not be signed without SNARE_SECRET.');
        }
    }

    /**
     * The JSON body: exactly FIELDS in order, missing ones null, others dropped.
     *
     * @param  array<string, mixed>  $event  e.g. SnareEvent::getAttributes(), plus event_id
     */
    public function body(array $event): string
    {
        $ordered = [];
        foreach (self::FIELDS as $field) {
            $ordered[$field] = $event[$field] ?? null;
        }
        $ordered['v'] = 1;
        $ordered['status'] = $ordered['status'] === null ? null : (int) $ordered['status'];
        $ordered['created_at'] = $this->utc($ordered['created_at']);

        // Invalid UTF-8 (a user agent can contain anything) is replaced, not
        // fatal: the event is still worth sending.
        return json_encode(
            $ordered,
            JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_INVALID_UTF8_SUBSTITUTE | JSON_THROW_ON_ERROR,
        );
    }

    /** "v1=" + hex HMAC over label, timestamp and the exact body bytes. */
    public function signature(string $body, int $timestamp): string
    {
        return 'v1='.hash_hmac('sha256', self::LABEL.$timestamp."\0".$body, $this->secret);
    }

    /** @return array<string, string> the two protocol headers (Content-Type is the HTTP client's job) */
    public function headers(string $body, int $timestamp): array
    {
        return [
            self::HEADER_TIMESTAMP => (string) $timestamp,
            self::HEADER_SIGNATURE => $this->signature($body, $timestamp),
        ];
    }

    /** created_at as "YYYY-MM-DDTHH:MM:SSZ", whatever form it arrives in. */
    private function utc(mixed $value): ?string
    {
        if ($value === null) {
            return null;
        }
        if (! $value instanceof DateTimeInterface) {
            // A string from the database: stored in the app's timezone.
            $value = new \DateTimeImmutable((string) $value, new DateTimeZone(date_default_timezone_get()));
        }

        return \DateTimeImmutable::createFromInterface($value)->setTimezone(new DateTimeZone('UTC'))->format('Y-m-d\TH:i:s\Z');
    }
}
