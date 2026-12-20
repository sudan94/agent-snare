<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Content\Generator;
use AgentSnare\LaravelSnare\Decoys\FakeSite;
use AgentSnare\LaravelSnare\Support\SessionKey;

/**
 * The shared fixture: tests/fixtures/content-vectors.json.
 *
 * Built here from the PHP code, and checked by the Python collector too
 * (services/collector/tests/test_shared_vectors.py; compose.test.yml mounts
 * this folder read-only). If either side changes its output, its own test
 * fails. Laravel and Python must serve identical decoy content (CLAUDE.md).
 *
 * After an intended change to the generator (which also needs a spec update
 * and a matching Python change), rewrite the file:
 *
 *   docker run --rm -e SNARE_WRITE_VECTORS=1 -v ${PWD}/tests/fixtures:/pkg/tests/fixtures laravel-snare-test vendor/bin/phpunit --filter SharedVectorsTest
 */
class SharedVectorsTest extends TestCase
{
    private const FILE = __DIR__.'/fixtures/content-vectors.json';

    private const ALNUM = FakeSite::ALNUM;

    private const SECRETS = [
        'test-secret',
        'other-secret',
        "s\u{00EB}cret-\u{00FC}-\u{1F511}",        // non-ASCII: used as raw UTF-8 bytes
        'a-much-longer-secret-that-is-well-over-sixty-four-bytes-long-so-hmac-hashes-the-key-first',
    ];

    private const LABELS = ['entry.17', "\u{00F1}ame", 'reject.1', ''];

    /** @return list<string> paths as given, no normalisation */
    private function paths(): array
    {
        return [
            '/.env', '/.env/', '/backup.sql', '/config.php.bak', '@site', '@canary', '/x',
            '/backup/', '/backup/2026-11/db-full-2026-11-03.sql', '/old-admin/users/',
            '/api/v0/users?cursor=a1b2', "/b\u{00E4}ckerei/m\u{00FC}ller", '/with space/and%20encoded', '',
            '/'.str_repeat('deep/', 60).'end',   // a message longer than two SHA-256 blocks
        ];
    }

    /** @return array<string, mixed> */
    private function build(): array
    {
        // Every path, label and call for test-secret; a sample for the other secrets
        // (they only change the HMAC key, which the sample already proves).
        $generator = [];
        foreach (self::SECRETS as $secret) {
            $g = new Generator($secret);
            $main = $secret === 'test-secret';
            foreach ($main ? $this->paths() : ['/.env', "/b\u{00E4}ckerei/m\u{00FC}ller"] as $path) {
                foreach ($main ? self::LABELS : ['app_key'] as $label) {
                    foreach ($this->calls() as [$call, $args]) {
                        $generator[] = [
                            'secret' => $secret, 'path' => $path, 'label' => $label,
                            'call' => $call, 'args' => $args,
                            'expected' => $this->callHelper($g, $path, $label, $call, $args),
                        ];
                    }
                }
            }
        }

        $site = [];
        $g = new Generator('test-secret');
        foreach ($this->names() as [$name, $prefix]) {
            $s = new FakeSite($g, $name, $prefix);
            $site[] = ['secret' => 'test-secret', 'name' => $name, 'key_prefix' => $prefix, 'values' => [
                'company_name' => $s->companyName(), 'slug' => $s->slug(), 'domain' => $s->domain(),
                'app_url' => $s->appUrl(), 'app_key' => $s->appKey(), 'db_host' => $s->dbHost(),
                'db_name' => $s->dbName(), 'db_user' => $s->dbUser(), 'db_password' => $s->dbPassword(),
                'redis_host' => $s->redisHost(), 'redis_password' => $s->redisPassword(),
                'mail_host' => $s->mailHost(), 'mail_password' => $s->mailPassword(),
                'api_key_prefix' => $s->apiKeyPrefix(), 'internal_api_key' => $s->internalApiKey(),
            ]];
        }
        $other = new FakeSite(new Generator('other-secret'));
        $site[] = ['secret' => 'other-secret', 'name' => null, 'key_prefix' => null, 'values' => [
            'company_name' => $other->companyName(), 'db_password' => $other->dbPassword(),
            'internal_api_key' => $other->internalApiKey(),
        ]];

        $sessions = [];
        foreach (self::SECRETS as $secret) {
            $keys = new SessionKey($secret);
            foreach ($this->visitors() as [$ip, $ua]) {
                $sessions[] = ['secret' => $secret, 'ip' => $ip, 'user_agent' => $ua, 'expected' => $keys->compute($ip, $ua)];
            }
        }

        return ['spec' => Generator::VERSION, 'alnum' => self::ALNUM, 'word_lists' => $this->wordLists(),
            'generator' => $generator, 'site' => $site, 'session_keys' => $sessions];
    }

    /** @return list<array{string, list<mixed>}> */
    private function calls(): array
    {
        return [
            ['bytes', [0]], ['bytes', [1]], ['bytes', [32]], ['bytes', [33]], ['bytes', [65]],
            ['hex', [1]], ['hex', [7]], ['hex', [64]],
            ['base64', [1]], ['base64', [2]], ['base64', [3]], ['base64', [32]],
            ['int', [0, 0]], ['int', [1, 6]], ['int', [-5, 5]], ['int', [2, 254]],
            ['int', [0, 2999999999]],             // about 30% of words rejected
            ['int', [0, 4294967295]],             // the full 2^32 range, nothing rejected
            ['pick', ['ONE']],
            ['pick', ['COMPANY_FIRST']],
            ['pick', ['LAST_NAMES']],
            ['string', [12, self::ALNUM]],
            ['string', [10, 'abcdefghijklmnopqrstuvwxyz234567']],
            ['string', [6, 'x']],
            ['string', [40, str_repeat('ab', 100)]],  // 200 characters: bytes 200-255 rejected
        ];
    }

    private function callHelper(Generator $g, string $path, string $label, string $call, array $args): mixed
    {
        return match ($call) {
            'bytes' => bin2hex($g->bytes($path, $label, ...$args)),
            // pick() takes a list by name from word_lists, so each list is stored once.
            'pick' => $g->pick($path, $label, $this->wordLists()[$args[0]]),
            default => $g->{$call}($path, $label, ...$args),
        };
    }

    /**
     * The word lists the decoys pick from. Part of the output: Python must
     * hold exactly these lists, in this order.
     *
     * @return array<string, list<string>>
     */
    private function wordLists(): array
    {
        return [
            'ONE' => ['only'],
            'COMPANY_FIRST' => FakeSite::COMPANY_FIRST, 'COMPANY_SECOND' => FakeSite::COMPANY_SECOND,
            'DB_USERS' => FakeSite::DB_USERS, 'FIRST_NAMES' => FakeSite::FIRST_NAMES,
            'LAST_NAMES' => FakeSite::LAST_NAMES,
        ];
    }

    /** @return list<array{?string, ?string}> app name and configured key prefix */
    private function names(): array
    {
        return [
            ['Harbor Parts Co.', null], ["  Harbor Parts Co.\n", null], ['Copperline Works', null],
            ["B\u{00E4}ckerei M\u{00FC}ller", null], ["\u{00C4}\u{00D6}\u{00DC} GmbH", null],
            ["\u{0130}stanbul Bank", null], ["\u{212A}iel Labs", null], ['R&D (Europe)', null],
            ['Ironwood Logistics GmbH & Co. KG', null], ['X', null], ['a b c d e f', null],
            [str_repeat('A', 60), null], [str_repeat('A', 61), null], ['Evil "Corp"', null],
            ['Price $5', null], ["\u{65E5}\u{672C}", null], ['', null], [null, null],
            ["\u{00A0}Acme\u{00A0}", null],
            ['Harbor Parts Co.', 'acme_'], ['Harbor Parts Co.', 'bad prefix'], ['Harbor Parts Co.', 'nounderscore'],
        ];
    }

    /** @return list<array{?string, ?string}> */
    private function visitors(): array
    {
        return [
            ['203.0.113.7', 'Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent'],
            ['203.0.113.8', 'curl/8.0'],
            ['2001:db8::1', "Agent/1.0 \"quoted\" \u{00FC}"],
            ['127.0.0.1', null],
            [null, null],
        ];
    }

    /** JSON with one vector per line: small diffs when a value changes. */
    private function encode(array $data): string
    {
        $one = fn (mixed $v): string => json_encode($v, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR);
        $parts = [];
        foreach ($data as $key => $value) {
            $parts[] = is_array($value) && array_is_list($value)
                ? $one($key).": [\n    ".implode(",\n    ", array_map($one, $value))."\n  ]"
                : $one($key).': '.$one($value);
        }

        return "{\n  ".implode(",\n  ", $parts)."\n}\n";
    }

    public function test_the_committed_fixture_matches_this_code(): void
    {
        $json = $this->encode($this->build());

        if (getenv('SNARE_WRITE_VECTORS') === '1') {
            file_put_contents(self::FILE, $json);
            $this->markTestSkipped('Fixture written to '.self::FILE.'. Commit it together with the Python change.');
        }

        $this->assertFileExists(self::FILE, 'Missing fixture: run this test once with SNARE_WRITE_VECTORS=1.');
        $committed = file_get_contents(self::FILE);
        if ($committed === $json) {
            $this->addToAssertionCount(1);

            return;
        }

        // No assertSame() on the whole thing: PHPUnit's diff of two arrays with
        // thousands of entries takes minutes. Name the first difference instead.
        $this->fail('content-vectors.json differs from what this code generates: '.$this->firstDifference(
            json_decode($json, true), json_decode($committed, true) ?? [],
        ).'. If the change is intended, regenerate it (see the class comment) and update Python and the spec.');
    }

    private function firstDifference(array $now, array $committed): string
    {
        foreach ($now as $section => $items) {
            if (! array_key_exists($section, $committed)) {
                return "section {$section} is missing";
            }
            if (! is_array($items) || ! array_is_list($items)) {
                if ($items !== $committed[$section]) {
                    return "section {$section} differs";
                }

                continue;
            }
            foreach ($items as $i => $item) {
                if (($committed[$section][$i] ?? null) !== $item) {
                    return "{$section}[{$i}]: now ".json_encode($item, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES)
                        .', committed '.json_encode($committed[$section][$i] ?? null, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
                }
            }
            if (count($items) !== count($committed[$section])) {
                return "{$section}: now ".count($items).' entries, committed '.count($committed[$section]);
            }
        }

        return 'same data, different formatting';
    }

    public function test_the_fixture_covers_every_kind_of_value(): void
    {
        $data = json_decode(file_get_contents(self::FILE), true);

        $this->assertSame(Generator::VERSION, $data['spec']);
        $this->assertEqualsCanonicalizing(['bytes', 'hex', 'base64', 'int', 'pick', 'string'],
            array_values(array_unique(array_column($data['generator'], 'call'))));
        $this->assertGreaterThan(1000, count($data['generator']));
        $this->assertSame($this->wordLists(), $data['word_lists']);
        $this->assertGreaterThan(20, count($data['site']));
        $this->assertGreaterThan(15, count($data['session_keys']));
        // A vector from the spec whose first word is rejected (docs/decoy-content-spec.md).
        $this->assertContains(['secret' => 'test-secret', 'path' => '/x', 'label' => 'reject.1', 'call' => 'int',
            'args' => [0, 2999999999], 'expected' => 2887723409], $data['generator']);
    }
}
