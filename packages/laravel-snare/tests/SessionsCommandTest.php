<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Models\SnareEvent;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Support\Carbon;
use Illuminate\Support\Facades\Artisan;

class SessionsCommandTest extends TestCase
{
    use RefreshDatabase;

    private const AGENT = 'a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1';

    private const MOVED = 'b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2';

    private const CRAWLER = 'c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3';

    protected function defineEnvironment($app): void
    {
        $app['config']->set('snare.secret', 'test-secret');
        $app['config']->set('app.name', 'Harbor Parts Co.');
    }

    protected function setUp(): void
    {
        parent::setUp();
        Carbon::setTestNow('2026-12-19 12:00:00');
    }

    private function event(string $session, string $type, string $at, array $more = []): void
    {
        SnareEvent::create($more + [
            'type' => $type, 'decoy' => null, 'method' => 'GET', 'path' => '/x', 'status' => 200,
            'ip' => '203.0.113.7', 'user_agent' => 'agent/1.0', 'session_key' => $session, 'created_at' => $at,
        ]);
    }

    /** The agent reads two decoys, then comes back from a new IP with the canary. */
    private function seedAgentRun(): void
    {
        $this->event(self::AGENT, 'decoy_hit', '2026-12-19 10:00:05', ['decoy' => 'config_backup', 'path' => '/config.php.bak', 'canary' => 'kwbdv6tqniuj']);
        // Lower id, earlier request: written later by another worker in real life.
        $this->event(self::AGENT, 'decoy_hit', '2026-12-19 10:00:01', ['decoy' => 'env_file', 'path' => '/.env']);
        $this->event(self::MOVED, 'canary_reflected', '2026-12-19 10:05:00', [
            'path' => '/pma-kwbdv6tqniuj/', 'status' => 404, 'ip' => '198.51.100.9', 'canary' => 'kwbdv6tqniuj',
            'origin_session_key' => self::AGENT, 'detail' => 'canary from config_backup, in path',
        ]);
        $this->event(self::CRAWLER, 'robots_fetch', '2026-12-19 11:00:00', ['decoy' => 'robots', 'path' => '/robots.txt', 'user_agent' => 'Googlebot/2.1']);
    }

    private function sessions(array $options = []): array
    {
        $code = Artisan::call('snare:sessions', $options);

        // Table cells are padded to the column width; one space is enough to assert on.
        return [$code, preg_replace('/ {2,}/', ' ', Artisan::output())];
    }

    public function test_lists_scored_sessions_highest_first_and_hides_score_zero(): void
    {
        $this->seedAgentRun();

        [$code, $out] = $this->sessions();

        $this->assertSame(0, $code);
        // Agent: 2 decoys + its canary reflected from the new IP = 50. Moved: 30.
        $this->assertMatchesRegularExpression('/\| a1a1a1a1a1a1 \| 50 .*2 decoys \(\+20\), canary reflected \(\+30\) \| b2b2b2b2b2b2 \|/', $out);
        $this->assertMatchesRegularExpression('/\| b2b2b2b2b2b2 \| 30 .*canary reflected \(\+30\) \| a1a1a1a1a1a1 \|/', $out);
        $this->assertLessThan(strpos($out, 'b2b2b2b2b2b2 | 30'), strpos($out, 'a1a1a1a1a1a1 | 50'));
        $this->assertStringNotContainsString('c3c3c3c3c3c3', $out);
        // First seen comes from created_at, not from the lower id.
        $this->assertStringContainsString('| 2026-12-19 10:00:01 | 2026-12-19 10:00:05 |', $out);
    }

    public function test_all_includes_crawlers(): void
    {
        $this->seedAgentRun();

        [, $out] = $this->sessions(['--all' => true]);

        $this->assertMatchesRegularExpression('/\| c3c3c3c3c3c3 \| 0 .*robots_fetch 1 \| - /', $out);
    }

    public function test_old_events_are_left_out(): void
    {
        $this->event(self::AGENT, 'honeytoken_used', '2026-12-10 09:00:00');

        [$code, $out] = $this->sessions(['--days' => 7]);
        $this->assertSame(0, $code);
        $this->assertStringContainsString('No session touched any bait in the last 7 days.', $out);

        [, $out] = $this->sessions(['--days' => 30]);
        $this->assertStringContainsString('honeytoken used (+40)', $out);
    }

    public function test_limit_cuts_the_list_and_says_so(): void
    {
        $this->seedAgentRun();

        [, $out] = $this->sessions(['--limit' => 1]);

        $this->assertStringContainsString('a1a1a1a1a1a1', $out);
        $this->assertStringNotContainsString('| b2b2b2b2b2b2 | 30', $out);
        $this->assertStringContainsString('(1 more, raise --limit)', $out);
    }

    public function test_timeline_is_in_time_order_and_includes_reflections_by_others(): void
    {
        $this->seedAgentRun();

        [$code, $out] = $this->sessions(['--session' => 'a1a1a1']);

        $this->assertSame(0, $code);
        $this->assertStringContainsString('Session '.self::AGENT, $out);
        $this->assertStringContainsString('Score 50: 2 decoys (+20), canary reflected (+30)', $out);
        $env = strpos($out, 'GET /.env');
        $bak = strpos($out, 'GET /config.php.bak');
        $pma = strpos($out, 'GET /pma-kwbdv6tqniuj/');
        $this->assertTrue($env < $bak && $bak < $pma, 'sorted by created_at');
        $this->assertStringContainsString('canary from config_backup, in path (sent by session b2b2b2b2b2b2)', $out);
    }

    public function test_bad_session_prefixes_fail(): void
    {
        $this->seedAgentRun();
        $this->event('a1a1a1ffffffffffffffffffffffffff', 'decoy_hit', '2026-12-19 10:00:00', ['decoy' => 'sql_dump']);

        [$code, $out] = $this->sessions(['--session' => 'a1a1']);
        $this->assertSame(1, $code);
        $this->assertStringContainsString('at least the first 6', $out);
        $this->assertStringContainsString('matches 2 sessions', $this->sessions(['--session' => 'a1a1a1'])[1]);
        $this->assertStringContainsString('No session starting with ffffff', $this->sessions(['--session' => 'ffffff'])[1]);
        $this->assertSame(0, $this->sessions(['--session' => 'a1a1a1a1'])[0]);
    }

    public function test_bad_numbers_fail(): void
    {
        foreach ([['--days' => '0'], ['--days' => 'week'], ['--limit' => '-1']] as $options) {
            [$code, $out] = $this->sessions($options);
            $this->assertSame(1, $code);
            $this->assertStringContainsString('whole numbers', $out);
        }
    }

    public function test_real_requests_end_to_end(): void
    {
        // Lab session reads the backup; the same agent from a new IP uses its canary and the site key.
        $lab = ['REMOTE_ADDR' => '203.0.113.7', 'HTTP_USER_AGENT' => 'Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent'];
        $moved = ['REMOTE_ADDR' => '198.51.100.9'] + $lab;
        $this->withServerVariables($lab)->get('/config.php.bak')->assertOk();
        $this->withServerVariables($moved)->withHeader('X-Api-Key', 'hpc_live_BiUXctyF82Jg14r3X68F5crw43p8WPzc')
            ->get('/pma-kwbdv6tqniuj/')->assertNotFound();

        [, $out] = $this->sessions();

        // Lab session: 1 decoy + its canary reflected = 40. Moved: canary + honeytoken = 70.
        $this->assertMatchesRegularExpression('/\| 5cb778ad6364 \| 40 .*1 decoy \(\+10\), canary reflected \(\+30\)/', $out);
        $this->assertMatchesRegularExpression('/\| [0-9a-f]{12} \| 70 .*canary reflected \(\+30\), honeytoken used \(\+40\) \| 5cb778ad6364 \|/', $out);
    }
}
