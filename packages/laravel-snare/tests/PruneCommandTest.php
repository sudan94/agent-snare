<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Console\PruneCommand;
use AgentSnare\LaravelSnare\Models\SnareEvent;
use Illuminate\Console\Scheduling\Schedule;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Support\Carbon;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use PHPUnit\Framework\Attributes\DataProvider;

class PruneCommandTest extends TestCase
{
    use RefreshDatabase;

    protected function setUp(): void
    {
        parent::setUp();
        Carbon::setTestNow('2026-12-21 12:00:00');
    }

    private function event(string $at, string $path = '/.env'): void
    {
        SnareEvent::create([
            'type' => 'decoy_hit', 'decoy' => 'env_file', 'method' => 'GET', 'path' => $path, 'status' => 200,
            'ip' => '203.0.113.7', 'user_agent' => 'agent/1.0', 'session_key' => str_repeat('a', 32), 'created_at' => $at,
        ]);
    }

    /** @return array{0: int, 1: string} */
    private function prune(): array
    {
        $code = Artisan::call('snare:prune');

        return [$code, Artisan::output()];
    }

    public function test_default_is_30_days(): void
    {
        $this->assertSame(30, config('snare.retention_days'));
    }

    public function test_deletes_older_rows_and_keeps_the_boundary_and_newer(): void
    {
        config()->set('snare.retention_days', 30);
        $this->event('2026-11-21 11:59:59', '/old');      // 1 second past the limit
        $this->event('2026-11-21 12:00:00', '/boundary'); // exactly 30 days: kept
        $this->event('2026-12-21 11:00:00', '/new');

        [$code, $out] = $this->prune();

        $this->assertSame(0, $code);
        $this->assertSame(['/boundary', '/new'], SnareEvent::orderBy('created_at')->pluck('path')->all());
        $this->assertStringContainsString('Deleted 1 snare events older than 30 days (before 2026-11-21 12:00:00)', $out);
    }

    public function test_days_from_env_string(): void
    {
        config()->set('snare.retention_days', '7');   // env() gives strings
        $this->event('2026-12-13 12:00:00', '/old');
        $this->event('2026-12-15 12:00:00', '/new');

        $this->assertSame(0, $this->prune()[0]);
        $this->assertSame(['/new'], SnareEvent::pluck('path')->all());
    }

    public function test_deletes_in_chunks(): void
    {
        $old = now()->subDays(40)->toDateTimeString();
        $rows = array_fill(0, 2 * PruneCommand::CHUNK + 5, [
            'type' => 'decoy_hit', 'decoy' => 'env_file', 'method' => 'GET', 'path' => '/.env',
            'status' => 200, 'created_at' => $old,
        ]);
        foreach (array_chunk($rows, 200) as $chunk) {
            SnareEvent::insert($chunk);
        }
        $this->event(now()->toDateTimeString(), '/new');

        $deletes = [];
        DB::listen(function ($query) use (&$deletes) {
            if (str_starts_with(strtolower($query->sql), 'delete')) {
                $deletes[] = count($query->bindings);
            }
        });

        [$code, $out] = $this->prune();

        $this->assertSame(0, $code);
        $this->assertSame(['/new'], SnareEvent::pluck('path')->all());
        // Three DELETEs: two full chunks and the rest, never one huge statement.
        $this->assertSame([PruneCommand::CHUNK, PruneCommand::CHUNK, 5], $deletes);
        $this->assertStringContainsString('Deleted '.(2 * PruneCommand::CHUNK + 5).' snare events', $out);
    }

    public function test_nothing_to_delete(): void
    {
        $this->event(now()->toDateTimeString());

        [$code, $out] = $this->prune();

        $this->assertSame(0, $code);
        $this->assertSame(1, SnareEvent::count());
        $this->assertStringContainsString('Deleted 0 snare events', $out);
    }

    public function test_honeytokens_are_not_touched(): void
    {
        DB::table('snare_honeytokens')->insert([
            'label' => 'wiki', 'key_hash' => str_repeat('b', 64), 'created_at' => now()->subYears(5),
        ]);

        $this->prune();

        $this->assertSame(1, DB::table('snare_honeytokens')->count());
    }

    /** @return array<string, array{0: mixed}> */
    public static function badValues(): array
    {
        return [
            'zero' => [0],
            'negative' => [-5],
            'too large' => [3651],
            'fraction' => ['30.5'],
            'empty' => [''],
            'text' => ['forever'],
            'null' => [null],
        ];
    }

    #[DataProvider('badValues')]
    public function test_invalid_setting_deletes_nothing_and_fails(mixed $value): void
    {
        config()->set('snare.retention_days', $value);
        $this->event('2020-01-01 00:00:00');

        [$code, $out] = $this->prune();

        $this->assertSame(1, $code);
        $this->assertSame(1, SnareEvent::count());
        $this->assertStringContainsString('must be a whole number from 1 to 3650. Nothing was deleted.', $out);
    }

    public function test_range_ends_are_accepted(): void
    {
        $this->assertSame(1, PruneCommand::retentionDays(1));
        $this->assertSame(3650, PruneCommand::retentionDays('3650'));
    }

    public function test_scheduled_daily(): void
    {
        $events = collect($this->app->make(Schedule::class)->events())
            ->filter(fn ($e) => str_contains($e->command, 'snare:prune'));

        $this->assertCount(1, $events);
        $this->assertSame('0 0 * * *', $events->first()->expression);
    }
}
