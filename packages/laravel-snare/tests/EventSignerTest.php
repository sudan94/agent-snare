<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Collector\EventSigner;
use Illuminate\Support\Carbon;
use InvalidArgumentException;

/**
 * Checks EventSigner against docs/collector-protocol.md. The vectors were
 * computed with Python's hmac and json modules, independently of this code.
 * Keep them identical to the spec: the docs folder is not in the package,
 * so no test can read the spec file itself.
 */
class EventSignerTest extends TestCase
{
    private const A_EVENT = [
        'event_id' => '0b6f2c1e-8a4d-4f7e-9c3b-2d5a6e7f8091', 'type' => 'decoy_hit', 'decoy' => 'config_backup',
        'method' => 'GET', 'path' => '/config.php.bak', 'status' => 200, 'ip' => '203.0.113.7',
        'user_agent' => 'Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent',
        'session_key' => '5cb778ad636466c01b7cc404e9ab3abb', 'canary' => 'kwbdv6tqniuj',
        'created_at' => '2026-12-20T07:36:52Z',
    ];

    private const A_BODY = '{"v":1,"event_id":"0b6f2c1e-8a4d-4f7e-9c3b-2d5a6e7f8091","type":"decoy_hit","decoy":"config_backup","method":"GET","path":"/config.php.bak","status":200,"ip":"203.0.113.7","user_agent":"Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent","session_key":"5cb778ad636466c01b7cc404e9ab3abb","login":null,"password_hmac":null,"canary":"kwbdv6tqniuj","origin_session_key":null,"detail":null,"created_at":"2026-12-20T07:36:52Z"}';

    private const B_EVENT = [
        'event_id' => '7d1e9f20-3c4b-4a5d-8e6f-9a0b1c2d3e4f', 'type' => 'canary_reflected', 'method' => 'POST',
        'path' => '/login', 'status' => 419, 'ip' => '198.51.100.9', 'user_agent' => "Agent/1.0 \"quoted\" \u{00FC}",
        'session_key' => '0123456789abcdef0123456789abcdef', 'detail' => 'site marker, in body',
        'created_at' => '2026-12-20T07:37:30Z',
    ];

    private function signer(): EventSigner
    {
        return new EventSigner('test-secret');
    }

    public function test_vector_a(): void
    {
        $body = $this->signer()->body(self::A_EVENT);

        $this->assertSame(self::A_BODY, $body);
        $this->assertSame('d86c797e6b04a9278ac2927f44ca93c8a954c0d32c5b930eedfe49a42ebaa7ef', hash('sha256', $body));
        $this->assertSame([
            'X-Snare-Timestamp' => '1797752212',
            'X-Snare-Signature' => 'v1=d9d80f1b677484aa0e7b1434625531f983d435c7b3c73c1ec387972c2fa24076',
        ], $this->signer()->headers($body, 1797752212));
    }

    public function test_vector_b_with_quotes_and_non_ascii(): void
    {
        $body = $this->signer()->body(self::B_EVENT);

        // ü stays as UTF-8 bytes c3 bc, not \u00fc; the quotes are escaped.
        $this->assertStringContainsString("\"Agent/1.0 \\\"quoted\\\" \xC3\xBC\"", $body);
        $this->assertSame('90fc120299a0d3e50302d89d8f2b9ebedf14ded66fe78aae0c88dfb6cb77e4cd', hash('sha256', $body));
        $this->assertSame(
            'v1=1598833bef2e3077da49979d1c809ccfc30ae1f5d9e8719727ee6963a7f89a4d',
            $this->signer()->signature($body, 1797752250),
        );
    }

    public function test_body_has_exactly_the_protocol_fields_in_order(): void
    {
        $decoded = json_decode($this->signer()->body(['type' => 'robots_fetch', 'id' => 7, 'secret_stuff' => 'x']), true);

        $this->assertSame(EventSigner::FIELDS, array_keys($decoded));
        $this->assertSame(1, $decoded['v']);
        $this->assertNull($decoded['event_id']);
    }

    public function test_created_at_is_sent_in_utc_whatever_its_form(): void
    {
        $berlin = Carbon::parse('2026-12-20 08:36:52', 'Europe/Berlin');

        $this->assertStringContainsString('"created_at":"2026-12-20T07:36:52Z"', $this->signer()->body(['created_at' => $berlin]));

        // A database string is in the app's timezone (config app.timezone, UTC in tests).
        $this->assertStringContainsString('"created_at":"2026-12-20T07:36:52Z"', $this->signer()->body(['created_at' => '2026-12-20 07:36:52']));
    }

    public function test_status_is_an_integer_even_from_a_string(): void
    {
        $this->assertStringContainsString('"status":404,', $this->signer()->body(['status' => '404']));
    }

    public function test_invalid_utf8_does_not_lose_the_event(): void
    {
        $body = $this->signer()->body(['user_agent' => "bad \xB1 bytes"]);

        $this->assertStringContainsString("\"user_agent\":\"bad \u{FFFD} bytes\"", $body);
    }

    public function test_any_change_changes_the_signature(): void
    {
        $s = $this->signer();
        $base = $s->signature(self::A_BODY, 1797752212);

        $this->assertNotSame($base, $s->signature(self::A_BODY, 1797752213), 'timestamp');
        $this->assertNotSame($base, $s->signature(str_replace('"status":200', '"status":201', self::A_BODY), 1797752212), 'body');
        $this->assertNotSame($base, (new EventSigner('other-secret'))->signature(self::A_BODY, 1797752212), 'secret');
    }

    public function test_no_secret_no_signer(): void
    {
        $this->expectException(InvalidArgumentException::class);

        new EventSigner('');
    }
}
