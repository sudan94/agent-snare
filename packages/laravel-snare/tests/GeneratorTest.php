<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Content\Generator;
use AgentSnare\LaravelSnare\Content\MissingSecretException;
use InvalidArgumentException;
use PHPUnit\Framework\Attributes\DataProvider;

class GeneratorTest extends TestCase
{
    private const ALNUM = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';

    private function gen(string $secret = 'test-secret'): Generator
    {
        return new Generator($secret);
    }

    /**
     * Fixed vectors from docs/decoy-content-spec.md. They were computed by a
     * separate Python implementation written from the spec, so passing them
     * means PHP and Python agree. The v0.5 collector must pass the same list.
     */
    public function test_matches_the_spec_test_vectors(): void
    {
        $g = $this->gen();

        // 40 bytes spans two HMAC blocks (32 + 8), so block chaining is covered.
        $this->assertSame(
            '4939902fd22ca3f6127c0b85cbb2ec3c806abb3e36342cd60c1c5ede0d7119787a1c76956054787b',
            bin2hex($g->bytes('/.env', 'app_key', 40)),
        );
        $this->assertSame('d2cf2b86e6643ef0612520e8c48fe76', $g->hex('/.env', 'db_password', 31));
        $this->assertSame('STmQL9Iso/YSfAuFy7LsPIBquz42NCzWDBxe3g1xGXg=', $g->base64('/.env', 'app_key', 32));
        $this->assertSame(
            [4, 6, 1, 5, 3],
            array_map(fn ($i) => $g->int('/backup.sql', "die.$i", 1, 6), range(0, 4)),
        );
        $this->assertSame(3524719545, $g->int('/backup.sql', 'big', 0, 4294967295));
        $this->assertSame('BNCk4LsDtyJLqpPhXGKF', $g->string('/config.php.bak', 'password', 20, self::ALNUM));
        $this->assertSame('baacacac', $g->string('/config.php.bak', 'short', 8, 'abc'));
        $this->assertSame('a000bad215c91af7', $this->gen('other-secret')->hex('/.env', 'app_key', 16));
    }

    public function test_same_inputs_give_the_same_output(): void
    {
        $this->assertSame(
            $this->gen()->bytes('/.env', 'app_key', 64),
            $this->gen()->bytes('/.env', 'app_key', 64),
        );
    }

    /** @return array<string, array{string, string, string}> */
    public static function changedInput(): array
    {
        return [
            'other secret' => ['other-secret', '/.env', 'app_key'],
            'other path' => ['test-secret', '/backup.sql', 'app_key'],
            'other label' => ['test-secret', '/.env', 'db_password'],
            'path with trailing slash' => ['test-secret', '/.env/', 'app_key'],
            // Without the 0x00 separators, "/.en" + "vapp_key" would equal "/.env" + "app_key".
            'boundary shifted between path and label' => ['test-secret', '/.en', 'vapp_key'],
        ];
    }

    #[DataProvider('changedInput')]
    public function test_any_change_in_input_changes_the_output(string $secret, string $path, string $label): void
    {
        $this->assertNotSame(
            $this->gen()->bytes('/.env', 'app_key', 32),
            $this->gen($secret)->bytes($path, $label, 32),
        );
    }

    public function test_shorter_output_is_a_prefix_of_longer_output(): void
    {
        $g = $this->gen();

        $this->assertStringStartsWith($g->bytes('/.env', 'x', 10), $g->bytes('/.env', 'x', 100));
        $this->assertStringStartsWith($g->hex('/.env', 'x', 7), $g->hex('/.env', 'x', 8));
    }

    public function test_int_stays_in_range_and_reaches_both_ends(): void
    {
        $g = $this->gen();
        $seen = [];
        for ($i = 0; $i < 200; $i++) {
            $value = $g->int('/x', "n.$i", 10, 13);
            $this->assertGreaterThanOrEqual(10, $value);
            $this->assertLessThanOrEqual(13, $value);
            $seen[$value] = true;
        }
        ksort($seen);

        $this->assertSame([10, 11, 12, 13], array_keys($seen));
        $this->assertSame(7, $g->int('/x', 'single', 7, 7));
    }

    public function test_pick_and_string_use_only_the_given_values(): void
    {
        $g = $this->gen();

        $this->assertContains($g->pick('/x', 'p', ['red', 'green', 'blue']), ['red', 'green', 'blue']);
        $this->assertMatchesRegularExpression('/^[xyz]{50}$/', $g->string('/x', 's', 50, 'xyz'));
        $this->assertSame('', $g->string('/x', 's', 0, 'xyz'));
        $this->assertSame(32, strlen($g->hex('/x', 'h', 32)));
    }

    public function test_empty_secret_is_refused(): void
    {
        $this->expectException(MissingSecretException::class);

        $this->gen('');
    }

    /** @return array<string, array{callable(Generator): mixed}> */
    public static function invalidCalls(): array
    {
        return [
            'NUL in path' => [fn (Generator $g) => $g->bytes("/.env\0x", 'a', 1)],
            'NUL in label' => [fn (Generator $g) => $g->bytes('/.env', "a\0", 1)],
            'negative length' => [fn (Generator $g) => $g->bytes('/.env', 'a', -1)],
            'max below min' => [fn (Generator $g) => $g->int('/.env', 'a', 5, 4)],
            'range above 2^32' => [fn (Generator $g) => $g->int('/.env', 'a', 0, 4294967296)],
            'empty list' => [fn (Generator $g) => $g->pick('/.env', 'a', [])],
            'non-list array' => [fn (Generator $g) => $g->pick('/.env', 'a', ['k' => 'v'])],
            'empty alphabet' => [fn (Generator $g) => $g->string('/.env', 'a', 3, '')],
            'non-ASCII alphabet' => [fn (Generator $g) => $g->string('/.env', 'a', 3, 'aé')],
        ];
    }

    #[DataProvider('invalidCalls')]
    public function test_invalid_arguments_are_refused(callable $call): void
    {
        $this->expectException(InvalidArgumentException::class);

        $call($this->gen());
    }

    public function test_container_builds_the_generator_from_config_lazily(): void
    {
        // No secret configured: the app booted fine (this test runs at all) ...
        $this->assertNull(config('snare.secret'));

        // ... and only asking for the generator fails.
        try {
            $this->app->make(Generator::class);
            $this->fail('Expected MissingSecretException');
        } catch (MissingSecretException) {
        }

        $this->app->forgetInstance(Generator::class);
        config()->set('snare.secret', 'test-secret');

        $this->assertSame(
            $this->gen()->hex('/.env', 'app_key', 16),
            $this->app->make(Generator::class)->hex('/.env', 'app_key', 16),
        );
        $this->assertSame($this->app->make(Generator::class), $this->app->make(Generator::class));
    }
}
