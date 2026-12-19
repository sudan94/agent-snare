<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Models\SnareEvent;
use AgentSnare\LaravelSnare\Scoring\LiteScore;

class LiteScoreTest extends TestCase
{
    private const ME = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';

    private const OTHER = 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb';

    /** An unsaved event; the score only reads attributes. */
    private function e(string $type, ?string $decoy = null, string $session = self::ME, ?string $origin = null): SnareEvent
    {
        return new SnareEvent(['type' => $type, 'decoy' => $decoy, 'session_key' => $session, 'origin_session_key' => $origin]);
    }

    private function score(array $events, LiteScore $scorer = new LiteScore()): array
    {
        return $scorer->score(self::ME, $events);
    }

    public function test_nothing_and_robots_only_score_zero(): void
    {
        $this->assertSame(['score' => 0, 'reasons' => []], $this->score([]));
        $this->assertSame(['score' => 0, 'reasons' => []], $this->score([$this->e('robots_fetch', 'robots'), $this->e('robots_fetch', 'robots')]));
    }

    public function test_decoys_count_once_each(): void
    {
        $this->assertSame(['score' => 20, 'reasons' => ['2 decoys (+20)']], $this->score([
            $this->e('decoy_hit', 'env_file'), $this->e('decoy_hit', 'env_file'), $this->e('decoy_hit', 'sql_dump'),
        ]));
    }

    public function test_other_rules_count_once(): void
    {
        $this->assertSame(['score' => 15, 'reasons' => ['login attempt (+15)']], $this->score([
            $this->e('login_attempt', 'admin_login'), $this->e('login_attempt', 'admin_login'),
        ]));
        $this->assertSame(['score' => 40, 'reasons' => ['honeytoken used (+40)']], $this->score([
            $this->e('honeytoken_used'), $this->e('honeytoken_used'),
        ]));
    }

    public function test_a_reflection_counts_for_sender_and_origin(): void
    {
        $reflection = $this->e('canary_reflected', session: self::OTHER, origin: self::ME);

        $this->assertSame(30, (new LiteScore())->score(self::ME, [$reflection])['score']);
        $this->assertSame(30, (new LiteScore())->score(self::OTHER, [$reflection])['score']);
        // Without an origin it only counts for the sender.
        $this->assertSame(0, (new LiteScore())->score(self::ME, [$this->e('canary_reflected', session: self::OTHER)])['score']);
    }

    public function test_other_sessions_events_do_not_count(): void
    {
        $this->assertSame(0, $this->score([
            $this->e('decoy_hit', 'env_file', self::OTHER),
            $this->e('honeytoken_used', session: self::OTHER),
            $this->e('login_attempt', 'admin_login', self::OTHER),
        ])['score']);
    }

    public function test_everything_is_capped(): void
    {
        $this->assertSame([
            'score' => 100,
            'reasons' => ['4 decoys (+40)', 'login attempt (+15)', 'canary reflected (+30)', 'honeytoken used (+40)'],
        ], $this->score([
            $this->e('decoy_hit', 'env_file'), $this->e('decoy_hit', 'sql_dump'),
            $this->e('decoy_hit', 'config_backup'), $this->e('decoy_hit', 'admin_login'),
            $this->e('login_attempt', 'admin_login'), $this->e('canary_reflected'), $this->e('honeytoken_used'),
        ]));
    }

    public function test_weights_and_cap_can_be_configured(): void
    {
        $scorer = new LiteScore(['decoy' => 5, 'honeytoken_used' => 'lots', 'unknown' => 99], 50);

        $this->assertSame(['score' => 50, 'reasons' => ['2 decoys (+10)', 'honeytoken used (+40)']], $this->score([
            $this->e('decoy_hit', 'env_file'), $this->e('decoy_hit', 'sql_dump'), $this->e('honeytoken_used'),
        ], $scorer));
    }
}
