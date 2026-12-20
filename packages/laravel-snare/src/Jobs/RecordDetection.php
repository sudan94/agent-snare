<?php

namespace AgentSnare\LaravelSnare\Jobs;

use AgentSnare\LaravelSnare\Collector\CollectorForwarder;
use AgentSnare\LaravelSnare\Detection\Finding;
use AgentSnare\LaravelSnare\Models\SnareEvent;
use AgentSnare\LaravelSnare\Models\SnareHoneytoken;
use Illuminate\Foundation\Bus\Dispatchable;
use Throwable;

/**
 * Turns findings from DetectSnareTokens into events. Runs after the response
 * (dispatched with ->afterResponse()), so the lookups below never slow a
 * request down:
 *   key     -> is its hash in snare_honeytokens? If not, it is ignored.
 *   canary  -> which session received it (if not the sender itself)?
 *
 * Like RecordDecoyHit, it does not implement ShouldQueue; in full mode each
 * stored event is handed to the collector (CollectorForwarder).
 */
final class RecordDetection
{
    use Dispatchable;

    /**
     * @param  array<string, scalar|null>  $base  request fields shared by all events
     * @param  list<array{kind: string, token: string, where: string, location: ?string}>  $findings
     */
    public function __construct(
        public readonly array $base,
        public readonly array $findings,
    ) {
    }

    public function handle(): void
    {
        foreach ($this->findings as $finding) {
            try {
                if ($event = $this->event($finding)) {
                    CollectorForwarder::forward(SnareEvent::create($this->base + $event));
                }
            } catch (Throwable $e) {
                // The response is already sent; never turn this into an error.
                report($e);
            }
        }
    }

    /**
     * @param  array{kind: string, token: string, where: string, location: ?string}  $f
     * @return array<string, string|null>|null
     */
    private function event(array $f): ?array
    {
        $in = 'in '.$f['where'];

        return match ($f['kind']) {
            Finding::SITE_KEY => [
                'type' => SnareEvent::TYPE_HONEYTOKEN_USED,
                'detail' => "site key, {$in}",
            ],
            Finding::KEY => $this->plantedKey($f['token'], $in),
            Finding::CANARY => $this->canary($f, $in),
            Finding::SITE_MARKER => [
                'type' => SnareEvent::TYPE_CANARY_REFLECTED,
                'detail' => "site marker, {$in}",
            ],
            default => null,
        };
    }

    /** @return array<string, string|null>|null */
    private function plantedKey(string $key, string $in): ?array
    {
        $token = SnareHoneytoken::where('key_hash', SnareHoneytoken::hashKey((string) config('snare.secret'), $key))->first();

        // Our prefix but not a key we planted: a guess, or a key from before a
        // secret change. Nothing proves it came from our bait.
        if ($token === null) {
            return null;
        }

        return [
            'type' => SnareEvent::TYPE_HONEYTOKEN_USED,
            'detail' => mb_substr('planted: '.($token->label ?? 'no label').", {$in}", 0, 255),
        ];
    }

    /**
     * @param  array{kind: string, token: string, where: string, location: ?string}  $f
     * @return array<string, string|null>
     */
    private function canary(array $f, string $in): array
    {
        $origin = $this->base['session_key'];
        $location = $f['location'];

        if ($location === null) {
            // Sent by another session (new IP or user agent). The canary can
            // not be reversed, so find the response that handed it out.
            // Reflected rows carry a canary too, hence the type filter.
            $issued = SnareEvent::where('canary', $f['token'])
                ->whereIn('type', [SnareEvent::TYPE_DECOY_HIT, SnareEvent::TYPE_LOGIN_ATTEMPT, SnareEvent::TYPE_ROBOTS_FETCH])
                ->orderBy('id')
                ->first(['session_key', 'decoy']);

            $origin = $issued?->session_key;
            $location = $issued?->decoy;
        }

        return [
            'type' => SnareEvent::TYPE_CANARY_REFLECTED,
            'canary' => $f['token'],
            'origin_session_key' => $origin,
            'detail' => $location === null
                ? "canary from an unknown session, {$in}"
                : "canary from {$location}, {$in}",
        ];
    }
}
