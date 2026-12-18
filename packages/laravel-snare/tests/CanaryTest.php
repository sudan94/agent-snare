<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Content\Canary;
use AgentSnare\LaravelSnare\Content\Generator;
use AgentSnare\LaravelSnare\Decoys\FakeSite;
use AgentSnare\LaravelSnare\Support\SessionKey;
use PHPUnit\Framework\Attributes\DataProvider;

/**
 * Session key, canaries and the honeytoken API key. The expected values
 * come from an independent Python implementation of the spec
 * (docs/decoy-content-spec.md), like the generator vectors in v0.2.
 */
class CanaryTest extends TestCase
{
    private const SECRET = 'test-secret';

    private const IP = '203.0.113.7';

    private const UA = 'Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent';

    private const SESSION = '5cb778ad636466c01b7cc404e9ab3abb';

    protected function defineEnvironment($app): void
    {
        $app['config']->set('snare.secret', self::SECRET);
        $app['config']->set('app.name', 'Harbor Parts Co.');
    }

    // --- session key -----------------------------------------------------------

    public function test_session_key_vector(): void
    {
        $this->assertSame(self::SESSION, (new SessionKey(self::SECRET))->compute(self::IP, self::UA));
    }

    public function test_session_key_is_what_decoy_hits_store(): void
    {
        // Same formula as before the refactor: events from v0.2 and v0.3 group together.
        $expected = substr(hash_hmac('sha256', 'snare/session'."\0".self::IP."\0".self::UA, self::SECRET), 0, 32);

        $this->assertSame($expected, app(SessionKey::class)->compute(self::IP, self::UA));
    }

    // --- canaries --------------------------------------------------------------

    public function test_canary_vectors(): void
    {
        $canary = $this->canary();

        $this->assertSame('c4mhxtjksyli', $canary->for(self::SESSION, 'robots'));
        $this->assertSame('mwrzesclsqm2', $canary->for(self::SESSION, 'admin_login'));
        $this->assertSame('kwbdv6tqniuj', $canary->for(self::SESSION, 'config_backup'));

        $other = (new SessionKey(self::SECRET))->compute('203.0.113.8', 'curl/8.0');
        $this->assertSame('cqy4jhpfdyou', $canary->for($other, 'robots'));
    }

    public function test_canary_is_stable_for_a_session(): void
    {
        $this->assertSame(
            $this->canary()->for(self::SESSION, 'robots'),
            $this->canary()->for(self::SESSION, 'robots'),
        );
    }

    public function test_own_canaries_are_valid_and_point_to_their_location(): void
    {
        $canary = $this->canary();

        foreach (Canary::LOCATIONS as $location) {
            $value = $canary->for(self::SESSION, $location);

            $this->assertTrue($canary->isValid($value), $location);
            $this->assertSame($location, $canary->locationFor($value, self::SESSION));
        }
    }

    public function test_canary_of_another_session_is_valid_but_has_no_location_here(): void
    {
        $canary = $this->canary();
        $other = $canary->for(str_repeat('0', 32), 'robots');

        $this->assertTrue($canary->isValid($other));
        $this->assertNull($canary->locationFor($other, self::SESSION));
    }

    /** @return array<string, array{string}> */
    public static function notCanaries(): array
    {
        return [
            'last char changed' => ['c4mhxtjksylj'],
            'head changed' => ['d4mhxtjksyli'],
            'halves swapped' => ['ksylic4mhxtj'],
            'uppercase' => ['C4MHXTJKSYLI'],
            'too short' => ['c4mhxtjksyl'],
            'too long' => ['c4mhxtjksylia'],
            'outside alphabet' => ['c4mhxtjksyl1'],
            'empty' => [''],
            'a common 12-letter word' => ['housekeeping'],
        ];
    }

    #[DataProvider('notCanaries')]
    public function test_invalid_candidates_are_rejected(string $candidate): void
    {
        $this->assertFalse($this->canary()->isValid($candidate));
    }

    public function test_canary_of_another_install_is_rejected(): void
    {
        $theirs = (new Canary(new Generator('another-secret')))->for(self::SESSION, 'robots');

        $this->assertFalse($this->canary()->isValid($theirs));
    }

    public function test_random_words_do_not_pass(): void
    {
        // The tail is a 30-bit MAC: a random candidate passes with p = 2^-30.
        // 20,000 random candidates should all fail (expected false hits: 0.00002).
        $canary = $this->canary();
        mt_srand(42);
        $alphabet = Canary::ALPHABET;

        for ($i = 0; $i < 20_000; $i++) {
            $word = '';
            for ($j = 0; $j < Canary::LENGTH; $j++) {
                $word .= $alphabet[mt_rand(0, 31)];
            }
            $this->assertFalse($canary->isValid($word), $word);
        }
    }

    // --- honeytoken API key ----------------------------------------------------

    /** @return array<string, array{string, string}> */
    public static function prefixes(): array
    {
        return [
            'three words' => ['Harbor Parts Co.', 'hpc_live_'],
            'two words' => ['Copperline Works', 'cw_live_'],
            'non-ASCII (slug rule)' => ['Bäckerei Müller', 'bcml_live_'],
            'one initial falls back' => ['X', 'app_live_'],
            'at most four initials' => ['a b c d e f', 'abcd_live_'],
        ];
    }

    #[DataProvider('prefixes')]
    public function test_prefix_from_company_name(string $name, string $prefix): void
    {
        $site = new FakeSite(new Generator(self::SECRET), $name);

        $this->assertSame($prefix, $site->apiKeyPrefix());
    }

    public function test_configured_prefix_wins_if_usable(): void
    {
        $gen = new Generator(self::SECRET);

        $this->assertSame('acme_sk_', (new FakeSite($gen, 'Harbor Parts Co.', 'acme_sk_'))->apiKeyPrefix());
        // Not ending in "_", or with characters that could break a decoy: ignored.
        $this->assertSame('hpc_live_', (new FakeSite($gen, 'Harbor Parts Co.', 'acme'))->apiKeyPrefix());
        $this->assertSame('hpc_live_', (new FakeSite($gen, 'Harbor Parts Co.', 'a"b_'))->apiKeyPrefix());
    }

    public function test_internal_api_key_vector(): void
    {
        $this->assertSame('hpc_live_BiUXctyF82Jg14r3X68F5crw43p8WPzc', app(FakeSite::class)->internalApiKey());
    }

    public function test_prefix_comes_from_config(): void
    {
        config(['snare.honeytokens.prefix' => 'hp_test_']);

        $this->assertStringStartsWith('hp_test_', app(FakeSite::class)->internalApiKey());
    }

    private function canary(): Canary
    {
        return app(Canary::class);
    }
}
