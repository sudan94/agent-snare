<?php

namespace AgentSnare\LaravelSnare\Scoring;

use AgentSnare\LaravelSnare\Models\SnareEvent;

/**
 * A simple rule score for one session in lite mode, computed when asked and
 * never stored. v0.6 replaces it with the collector's weighted score.
 *
 * Rules (weights from config('snare.scoring')):
 *   each distinct decoy hit      decoy             (only rule that repeats)
 *   any login attempt            login_attempt
 *   any reflected canary         canary_reflected  also for the session that
 *                                                  received it (origin), so an
 *                                                  agent that changed IP still
 *                                                  adds up there
 *   any honeytoken used          honeytoken_used
 * robots_fetch scores nothing: every crawler fetches robots.txt.
 */
final class LiteScore
{
    public const DEFAULT_WEIGHTS = [
        'decoy' => 10,
        'login_attempt' => 15,
        'canary_reflected' => 30,
        'honeytoken_used' => 40,
    ];

    public const DEFAULT_CAP = 100;

    /** @var array<string, int> */
    private readonly array $weights;

    /** @param array<string, mixed> $weights missing or non-numeric weights fall back to the defaults */
    public function __construct(array $weights = [], private readonly int $cap = self::DEFAULT_CAP)
    {
        $merged = self::DEFAULT_WEIGHTS;
        foreach ($weights as $rule => $weight) {
            if (isset($merged[$rule]) && is_numeric($weight)) {
                $merged[$rule] = (int) $weight;
            }
        }
        $this->weights = $merged;
    }

    /**
     * @param  iterable<SnareEvent>  $events  the session's own events plus reflections naming it as origin
     * @return array{score: int, reasons: list<string>}
     */
    public function score(string $sessionKey, iterable $events): array
    {
        $decoys = [];
        $login = $canary = $honeytoken = false;

        foreach ($events as $e) {
            $own = $e->session_key === $sessionKey;

            match (true) {
                $own && $e->type === SnareEvent::TYPE_DECOY_HIT && $e->decoy !== null => $decoys[$e->decoy] = true,
                $own && $e->type === SnareEvent::TYPE_LOGIN_ATTEMPT => $login = true,
                $own && $e->type === SnareEvent::TYPE_HONEYTOKEN_USED => $honeytoken = true,
                $e->type === SnareEvent::TYPE_CANARY_REFLECTED
                    && ($own || $e->origin_session_key === $sessionKey) => $canary = true,
                default => null,
            };
        }

        $parts = [];
        if ($decoys !== []) {
            $n = count($decoys);
            $parts[] = [$n * $this->weights['decoy'], $n === 1 ? '1 decoy' : "{$n} decoys"];
        }
        if ($login) {
            $parts[] = [$this->weights['login_attempt'], 'login attempt'];
        }
        if ($canary) {
            $parts[] = [$this->weights['canary_reflected'], 'canary reflected'];
        }
        if ($honeytoken) {
            $parts[] = [$this->weights['honeytoken_used'], 'honeytoken used'];
        }

        $total = array_sum(array_column($parts, 0));

        return [
            'score' => max(0, min($this->cap, $total)),
            'reasons' => array_map(fn (array $p) => "{$p[1]} (+{$p[0]})", $parts),
        ];
    }
}
