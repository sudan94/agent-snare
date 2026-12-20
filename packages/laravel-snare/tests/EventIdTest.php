<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Models\SnareEvent;
use Illuminate\Database\QueryException;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

/**
 * v0.4 Step 7: every new event gets a global event_id (UUIDv7) for the collector.
 */
class EventIdTest extends TestCase
{
    use RefreshDatabase;

    private const MIGRATION = '/database/migrations/2026_12_21_000000_add_event_id_to_snare_events.php';

    private const UUID_V7 = '/^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/';

    protected function defineEnvironment($app): void
    {
        $app['config']->set('snare.secret', 'test-secret');
        $app['config']->set('session.driver', 'array');
    }

    private function event(array $changes = []): SnareEvent
    {
        return SnareEvent::create($changes + [
            'type' => 'decoy_hit', 'decoy' => 'env_file', 'method' => 'GET', 'path' => '/.env',
            'status' => 200, 'session_key' => str_repeat('a', 32),
        ]);
    }

    private function migration(string $command): void
    {
        $this->artisan($command, ['--path' => realpath(__DIR__.'/..'.self::MIGRATION), '--realpath' => true])
            ->assertSuccessful();
    }

    public function test_every_new_event_gets_its_own_uuid_v7(): void
    {
        $first = $this->event();
        $second = $this->event();

        $this->assertMatchesRegularExpression(self::UUID_V7, $first->event_id);
        $this->assertMatchesRegularExpression(self::UUID_V7, $second->fresh()->event_id);
        $this->assertNotSame($first->event_id, $second->event_id);
    }

    public function test_the_primary_key_stays_an_auto_increment_integer(): void
    {
        // HasUuids would make `id` a non-incrementing string if it were listed in uniqueIds().
        $first = $this->event();
        $second = $this->event();

        $this->assertTrue($first->getIncrementing());
        $this->assertSame('int', $first->getKeyType());
        $this->assertSame([1, 2], [$first->id, $second->id]);
    }

    public function test_a_decoy_hit_over_http_gets_an_event_id(): void
    {
        $this->get('/.env')->assertOk();

        $this->assertMatchesRegularExpression(self::UUID_V7, SnareEvent::sole()->event_id);
    }

    public function test_an_event_id_that_is_already_set_is_kept(): void
    {
        $id = '0b6f2c1e-8a4d-4f7e-9c3b-2d5a6e7f8091';

        $this->assertSame($id, $this->event(['event_id' => $id])->fresh()->event_id);
    }

    public function test_the_database_refuses_the_same_event_id_twice(): void
    {
        $id = $this->event()->event_id;

        $this->expectException(QueryException::class);
        $this->event(['event_id' => $id]);
    }

    public function test_rows_from_before_the_migration_keep_null(): void
    {
        $this->migration('migrate:rollback');
        $this->assertFalse(Schema::hasColumn('snare_events', 'event_id'));
        $row = ['type' => 'decoy_hit', 'decoy' => 'env_file', 'method' => 'GET', 'path' => '/.env',
            'status' => 200, 'created_at' => '2026-12-18 10:00:00'];
        DB::table('snare_events')->insert([$row, $row]);

        $this->migration('migrate');

        // No backfill, and two NULLs don't clash with the unique index.
        $this->assertSame([null, null], DB::table('snare_events')->orderBy('id')->pluck('event_id')->all());
        $this->assertMatchesRegularExpression(self::UUID_V7, $this->event()->event_id);
    }

    public function test_the_migration_can_be_rolled_back(): void
    {
        $this->assertTrue(Schema::hasColumn('snare_events', 'event_id'));

        $this->migration('migrate:rollback');

        $this->assertFalse(Schema::hasColumn('snare_events', 'event_id'));
        $this->assertTrue(Schema::hasColumns('snare_events', ['id', 'canary', 'detail']));
    }
}
