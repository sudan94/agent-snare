<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Content\Canary;
use AgentSnare\LaravelSnare\Content\Generator;
use AgentSnare\LaravelSnare\Detection\Finding;
use AgentSnare\LaravelSnare\Detection\Scanner;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use PHPUnit\Framework\Attributes\DataProvider;

class ScannerTest extends TestCase
{
    /** Values for secret test-secret and app name Harbor Parts Co. (CanaryTest vectors). */
    private const SITE_KEY = 'hpc_live_BiUXctyF82Jg14r3X68F5crw43p8WPzc';

    private const CANARY = 'kwbdv6tqniuj';

    private const DOMAIN = 'harbor-parts-co.internal';

    protected function defineEnvironment($app): void
    {
        $app['config']->set('snare.secret', 'test-secret');
        $app['config']->set('app.name', 'Harbor Parts Co.');
    }

    /** @return list<array{0: string, 1: string, 2: string}> kind, token, where */
    private function scan(Request $request): array
    {
        return array_map(
            fn (Finding $f) => [$f->kind, $f->token, $f->where],
            $this->app->make(Scanner::class)->scan($request),
        );
    }

    public function test_a_normal_request_has_no_findings(): void
    {
        $request = Request::create('/products?page=2&sort=price', 'GET', server: [
            'HTTP_USER_AGENT' => 'Mozilla/5.0', 'HTTP_ACCEPT' => 'text/html',
        ]);

        $this->assertSame([], $this->scan($request));
    }

    // --- canaries ------------------------------------------------------------

    /** @return array<string, array{0: Request, 1: string}> */
    public static function canaryPlaces(): array
    {
        $c = self::CANARY;

        return [
            'path' => [Request::create("/pma-{$c}/"), 'path'],
            'url-encoded path' => [Request::create('/pma-'.substr($c, 0, 6).'%'.bin2hex(substr($c, 6, 1)).substr($c, 7).'/'), 'path'],
            'query' => [Request::create("/search?q={$c}"), 'query'],
            'header' => [Request::create('/', server: ['HTTP_X_DEBUG' => "token {$c}"]), 'header x-debug'],
            'json body' => [Request::create('/api/x', 'POST', server: ['CONTENT_TYPE' => 'application/json'], content: "{\"path\":\"/staging-{$c}/\"}"), 'body'],
            'form fields' => [Request::create('/contact', 'POST', ['message' => "see /admin-legacy-{$c}/"]), 'body'],
        ];
    }

    #[DataProvider('canaryPlaces')]
    public function test_canary_is_found_in_each_place(Request $request, string $where): void
    {
        $this->assertSame([[Finding::CANARY, self::CANARY, $where]], $this->scan($request));
    }

    /** @return array<string, array{0: string}> */
    public static function notCanaries(): array
    {
        return [
            'word of the right shape' => ['housekeeping'],
            'one character changed' => ['kwbdv6tqniua'],
            'inside a longer word' => ['x'.self::CANARY],
            'longer word' => [self::CANARY.'q'],
            'upper case' => [strtoupper(self::CANARY)],
        ];
    }

    #[DataProvider('notCanaries')]
    public function test_other_words_are_not_canaries(string $word): void
    {
        $this->assertSame([], $this->scan(Request::create("/{$word}/")));
    }

    public function test_another_installs_canary_is_not_ours(): void
    {
        $foreign = (new Canary(new Generator('other-secret')))->for(str_repeat('a', 32), 'robots');

        $this->assertSame([], $this->scan(Request::create("/staging-{$foreign}/")));
    }

    public function test_referer_is_ignored(): void
    {
        $request = Request::create('/next-page', server: ['HTTP_REFERER' => 'https://shop.test/pma-'.self::CANARY.'/']);

        $this->assertSame([], $this->scan($request));
    }

    public function test_same_token_twice_is_one_finding_at_its_first_place(): void
    {
        $c = self::CANARY;

        $this->assertSame(
            [[Finding::CANARY, $c, 'path']],
            $this->scan(Request::create("/pma-{$c}/?again={$c}", server: ['HTTP_X_ALSO' => $c])),
        );
    }

    public function test_body_is_only_read_up_to_the_limit(): void
    {
        $inside = str_repeat(' ', Scanner::BODY_LIMIT - 20).self::CANARY;
        $outside = str_repeat(' ', Scanner::BODY_LIMIT).self::CANARY;

        $this->assertCount(1, $this->scan(Request::create('/', 'POST', content: $inside)));
        $this->assertSame([], $this->scan(Request::create('/', 'POST', content: $outside)));
    }

    public function test_canary_checks_per_request_are_capped(): void
    {
        // A body full of distinct canary-shaped words: only the first
        // MAX_CANARY_CANDIDATES are checked, so a real canary after them is missed.
        $words = [];
        for ($i = 0; $i < Scanner::MAX_CANARY_CANDIDATES; $i++) {
            $words[] = substr(strtr(md5((string) $i), '0189', 'wxyz'), 0, 12);
        }
        $body = implode(' ', array_unique($words));
        $this->assertGreaterThanOrEqual(Scanner::MAX_CANARY_CANDIDATES - 5, count(array_unique($words)));

        $this->assertSame([], $this->scan(Request::create('/', 'POST', content: $body.' '.self::CANARY)));
        $this->assertCount(1, $this->scan(Request::create('/', 'POST', content: self::CANARY.' '.$body)));
    }

    // --- API keys ------------------------------------------------------------

    /** @return array<string, array{0: Request, 1: string}> */
    public static function keyPlaces(): array
    {
        $k = self::SITE_KEY;

        return [
            'bearer' => [Request::create('/api/orders', server: ['HTTP_AUTHORIZATION' => "Bearer {$k}"]), 'header authorization'],
            'x-api-key' => [Request::create('/api/orders', server: ['HTTP_X_API_KEY' => $k]), 'header x-api-key'],
            'basic password' => [Request::create('/api/orders', server: ['HTTP_AUTHORIZATION' => 'Basic '.base64_encode("sync:{$k}")]), 'header authorization'],
            'query' => [Request::create("/api/internal/v1/users?api_key={$k}"), 'query'],
            'json body' => [Request::create('/api/x', 'POST', server: ['CONTENT_TYPE' => 'application/json'], content: "{\"key\":\"{$k}\"}"), 'body'],
        ];
    }

    #[DataProvider('keyPlaces')]
    public function test_site_key_is_found_in_each_place(Request $request, string $where): void
    {
        $this->assertSame([[Finding::SITE_KEY, self::SITE_KEY, $where]], $this->scan($request));
    }

    public function test_other_key_with_our_prefix_is_a_candidate(): void
    {
        // Could be a planted key: Step 7b checks its hash after the response.
        $planted = 'hpc_live_'.str_repeat('Ab3', 10).'xy';

        $this->assertSame(
            [[Finding::KEY, $planted, 'header x-api-key']],
            $this->scan(Request::create('/', server: ['HTTP_X_API_KEY' => $planted])),
        );
    }

    /** @return array<string, array{0: string}> */
    public static function notKeys(): array
    {
        return [
            'another install\'s prefix' => ['cw_live_BiUXctyF82Jg14r3X68F5crw43p8WPzc'],
            'too short' => ['hpc_live_BiUXctyF82Jg14r3X68F5crw43p8WPz'],
            'too long' => [self::SITE_KEY.'X'],
            'prefix glued to a word' => ['xhpc_live_BiUXctyF82Jg14r3X68F5crw43p8WPzc'],
        ];
    }

    #[DataProvider('notKeys')]
    public function test_other_values_are_not_keys(string $value): void
    {
        $this->assertSame([], $this->scan(Request::create('/', server: ['HTTP_X_API_KEY' => $value])));
    }

    // --- site marker ---------------------------------------------------------

    public function test_site_marker_in_a_form_post(): void
    {
        // The v0.2 agent's next move: logging in with an e-mail from the dump.
        $request = Request::create('/login', 'POST', server: ['CONTENT_TYPE' => 'application/x-www-form-urlencoded'],
            content: 'email=clara.marino1%40Harbor-Parts-Co.internal&password=x');

        $this->assertSame([[Finding::SITE_MARKER, self::DOMAIN, 'body']], $this->scan($request));
    }

    public function test_all_kinds_together(): void
    {
        $request = Request::create('/pma-'.self::CANARY.'/', 'POST',
            server: ['HTTP_X_API_KEY' => self::SITE_KEY, 'CONTENT_TYPE' => 'application/json'],
            content: '{"host":"db.'.self::DOMAIN.'"}');

        $this->assertEqualsCanonicalizing([
            [Finding::CANARY, self::CANARY, 'path'],
            [Finding::SITE_KEY, self::SITE_KEY, 'header x-api-key'],
            [Finding::SITE_MARKER, self::DOMAIN, 'body'],
        ], $this->scan($request));
    }

    // --- safety --------------------------------------------------------------

    public function test_scanning_runs_no_query_and_changes_nothing(): void
    {
        $queries = 0;
        DB::listen(function () use (&$queries) {
            $queries++;
        });
        $request = Request::create('/pma-'.self::CANARY.'/?q=1', 'POST',
            server: ['HTTP_AUTHORIZATION' => 'Bearer '.self::SITE_KEY], content: 'body '.self::DOMAIN);
        $before = [$request->getPathInfo(), $request->query->all(), $request->headers->all(), $request->getContent()];

        $this->assertCount(3, $this->scan($request));

        $this->assertSame(0, $queries);
        $this->assertSame($before, [$request->getPathInfo(), $request->query->all(), $request->headers->all(), $request->getContent()]);
    }
}
