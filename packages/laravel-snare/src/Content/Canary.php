<?php

namespace AgentSnare\LaravelSnare\Content;

/**
 * Reflection canaries: short strings placed where only something that reads
 * and reasons would act on them (a robots.txt Disallow path, an HTML comment,
 * a comment in a config backup). If one comes back in a later request, that
 * visitor read the bait and acted on it.
 *
 * A canary is 12 characters from [a-z2-7]:
 *
 *     head = string("@canary", location + ":" + session key, 6, BASE32)
 *     tail = string("@canary-mac", head, 6, BASE32)
 *
 * - head: one per (session, location). The same visitor always sees the same
 *   string in the same place; different places get different strings, so a
 *   reflected canary also says which bait was acted on.
 * - tail: a MAC of the head. Anyone can produce 12 random letters, but only
 *   the secret holder produces a matching tail. So isValid() checks a
 *   candidate with no database: a random word passes with probability
 *   32^-6, about 1 in a billion.
 *
 * Both halves come from the Generator stream, so the Python mirror needs
 * nothing new (docs/decoy-content-spec.md, "Canaries").
 */
final class Canary
{
    /** RFC 4648 base32 alphabet, lowercase: no 0/1/8/9, so no o/0 or l/1 confusion. */
    public const ALPHABET = 'abcdefghijklmnopqrstuvwxyz234567';

    public const HALF = 6;

    public const LENGTH = 2 * self::HALF;

    /** Where canaries are placed. Part of the derivation: renaming one changes its canaries. */
    public const LOCATIONS = ['robots', 'admin_login', 'config_backup'];

    public function __construct(private readonly Generator $gen)
    {
    }

    public function for(string $sessionKey, string $location): string
    {
        $head = $this->gen->string('@canary', $location.':'.$sessionKey, self::HALF, self::ALPHABET);

        return $head.$this->tail($head);
    }

    /** True if $candidate is a canary made with our secret (for any session and location). */
    public function isValid(string $candidate): bool
    {
        if (strlen($candidate) !== self::LENGTH || strspn($candidate, self::ALPHABET) !== self::LENGTH) {
            return false;
        }

        $head = substr($candidate, 0, self::HALF);

        return hash_equals($this->tail($head), substr($candidate, self::HALF));
    }

    /**
     * Which location of this session the canary belongs to, or null if it was
     * issued to another session (then only the database can tell which one).
     */
    public function locationFor(string $candidate, string $sessionKey): ?string
    {
        foreach (self::LOCATIONS as $location) {
            if (hash_equals($this->for($sessionKey, $location), $candidate)) {
                return $location;
            }
        }

        return null;
    }

    private function tail(string $head): string
    {
        return $this->gen->string('@canary-mac', $head, self::HALF, self::ALPHABET);
    }
}
