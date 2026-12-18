<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Decoys\FakeSite;
use AgentSnare\LaravelSnare\Models\SnareHoneytoken;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Schema;
use PHPUnit\Framework\Attributes\DataProvider;

class PlantCommandTest extends TestCase
{
    use RefreshDatabase;

    private const KEY = '/hpc_live_[A-Za-z0-9]{32}/';

    protected function defineEnvironment($app): void
    {
        $app['config']->set('snare.secret', 'test-secret');
        $app['config']->set('app.name', 'Harbor Parts Co.');
    }

    /** @return array{0: int, 1: string, 2: list<string>} exit code, output, keys found in it */
    private function plant(array $options = []): array
    {
        $code = Artisan::call('snare:plant', $options);
        $output = Artisan::output();
        preg_match_all(self::KEY, $output, $m);

        return [$code, $output, $m[0]];
    }

    public function test_hash_format_is_pinned(): void
    {
        // Vector computed with Python's hmac module, independent of this code.
        $this->assertSame(
            'dd4ff64215523a6d5e47ea0d51755215d6e8d922ab79ae5ab0efb15a2a1661c3',
            SnareHoneytoken::hashKey('test-secret', 'hpc_live_BiUXctyF82Jg14r3X68F5crw43p8WPzc'),
        );
    }

    public function test_one_key_is_printed_once_and_stored_as_hash(): void
    {
        [$code, $output, $keys] = $this->plant(['--label' => 'old wiki page']);

        $this->assertSame(0, $code);
        $this->assertCount(1, $keys);
        $this->assertMatchesRegularExpression('/^hpc_live_[A-Za-z0-9]{32}$/', $keys[0]);
        $this->assertSame(1, substr_count($output, $keys[0]));

        $row = SnareHoneytoken::sole();
        $this->assertSame('old wiki page', $row->label);
        $this->assertSame(SnareHoneytoken::hashKey('test-secret', $keys[0]), $row->key_hash);
        $this->assertNotNull($row->created_at);
    }

    public function test_the_database_holds_no_part_of_the_key(): void
    {
        [, , $keys] = $this->plant();
        $random = substr($keys[0], strlen('hpc_live_'));

        $dump = json_encode(SnareHoneytoken::all()->map->getAttributes());
        $this->assertStringNotContainsString($random, $dump);
        $this->assertStringNotContainsString(substr($random, 0, 8), $dump);
    }

    public function test_several_keys_are_all_different_and_share_the_label(): void
    {
        [$code, , $keys] = $this->plant(['--count' => 5, '--label' => 'repo']);

        $this->assertSame(0, $code);
        $this->assertCount(5, array_unique($keys));
        $this->assertSame(array_fill(0, 5, 'repo'), SnareHoneytoken::pluck('label')->all());
        $this->assertEqualsCanonicalizing(
            array_map(fn ($k) => SnareHoneytoken::hashKey('test-secret', $k), $keys),
            SnareHoneytoken::pluck('key_hash')->all(),
        );
    }

    public function test_planted_keys_are_random_not_the_decoy_key(): void
    {
        [, , $first] = $this->plant();
        [, , $second] = $this->plant();

        $this->assertNotSame($first[0], $second[0]);
        $this->assertNotSame(app(FakeSite::class)->internalApiKey(), $first[0]);
    }

    public function test_no_label_is_stored_as_null(): void
    {
        $this->plant(['--label' => '   ']);

        $this->assertNull(SnareHoneytoken::sole()->label);
    }

    public function test_a_configured_prefix_is_used(): void
    {
        config(['snare.honeytokens.prefix' => 'acme_live_']);

        [, $output] = $this->plant();

        $this->assertMatchesRegularExpression('/^  acme_live_[A-Za-z0-9]{32}$/m', $output);
    }

    /** @return array<string, array{0: string}> */
    public static function badCounts(): array
    {
        return ['zero' => ['0'], 'too many' => ['101'], 'text' => ['abc'], 'fraction' => ['1.5'], 'negative' => ['-2']];
    }

    #[DataProvider('badCounts')]
    public function test_bad_count_makes_nothing(string $count): void
    {
        [$code, $output, $keys] = $this->plant(['--count' => $count]);

        $this->assertSame(1, $code);
        $this->assertStringContainsString('--count must be', $output);
        $this->assertSame([], $keys);
        $this->assertSame(0, SnareHoneytoken::count());
    }

    public function test_too_long_label_makes_nothing(): void
    {
        [$code, , $keys] = $this->plant(['--label' => str_repeat('x', 101)]);

        $this->assertSame(1, $code);
        $this->assertSame([], $keys);
        $this->assertSame(0, SnareHoneytoken::count());
    }

    public function test_no_secret_makes_nothing(): void
    {
        config(['snare.secret' => '']);

        [$code, $output, $keys] = $this->plant();

        $this->assertSame(1, $code);
        $this->assertStringContainsString('SNARE_SECRET is not set', $output);
        $this->assertSame([], $keys);
    }

    public function test_missing_table_prints_no_key(): void
    {
        Schema::drop('snare_honeytokens');

        [$code, $output, $keys] = $this->plant(['--count' => 3]);

        $this->assertSame(1, $code);
        $this->assertStringContainsString('none were made', $output);
        $this->assertSame([], $keys);
    }
}
