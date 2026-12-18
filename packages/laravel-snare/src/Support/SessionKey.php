<?php

namespace AgentSnare\LaravelSnare\Support;

use Illuminate\Http\Request;

/**
 * Groups requests from one visitor: the first 32 hex characters of
 * HMAC-SHA256(SNARE_SECRET, "snare/session" 0x00 ip 0x00 user agent).
 *
 * No cookie: decoy files set none (a static file would not either), and
 * attack tools often drop cookies anyway. IP + user agent is what an
 * attacker keeps stable within one run. Its weakness: two people behind
 * one NAT with the same browser share a key, and an agent that changes
 * its user agent gets a new one.
 *
 * The value is an HMAC so the raw IP cannot be read back from it. It is
 * stored with every event and must stay stable: changing the formula would
 * split existing sessions.
 */
final class SessionKey
{
    public function __construct(private readonly string $secret)
    {
    }

    public function for(Request $request): string
    {
        return $this->compute($request->ip(), $request->userAgent());
    }

    public function compute(?string $ip, ?string $userAgent): string
    {
        return substr(hash_hmac('sha256', "snare/session\0".$ip."\0".$userAgent, $this->secret), 0, 32);
    }
}
