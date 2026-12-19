<?php

namespace AgentSnare\LaravelSnare\Detection;

/**
 * One piece of our bait found in a request.
 *
 * Kinds:
 *   site_key     the derived INTERNAL_API_KEY from the decoys (certain)
 *   key          a value with our key prefix: a planted key if its hash is in
 *                snare_honeytokens (checked later, after the response)
 *   canary       a valid canary of this install
 *   site_marker  the fake domain, e.g. harbor-parts-co.internal
 */
final readonly class Finding
{
    public const SITE_KEY = 'site_key';

    public const KEY = 'key';

    public const CANARY = 'canary';

    public const SITE_MARKER = 'site_marker';

    /**
     * @param  string  $where  first place it was found: "path", "query", "header x-api-key" or "body"
     */
    public function __construct(
        public string $kind,
        public string $token,
        public string $where,
    ) {
    }
}
