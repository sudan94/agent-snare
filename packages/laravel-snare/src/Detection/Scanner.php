<?php

namespace AgentSnare\LaravelSnare\Detection;

use AgentSnare\LaravelSnare\Content\Canary;
use AgentSnare\LaravelSnare\Decoys\FakeSite;
use Illuminate\Http\Request;

/**
 * Finds our bait in a request: API keys with our prefix, canaries and the
 * fake domain. Runs on every request (Step 7b), so it must stay cheap:
 * string searches and regexes, HMACs only for candidate canaries, and no
 * database, no files, no network.
 *
 * It only reads the request and never changes it.
 */
final class Scanner
{
    /** Body bytes looked at. Bait is short and an agent puts it near the top. */
    public const BODY_LIMIT = 65536;

    /** Upper bound of HMAC checks per request, against bodies full of 12-letter words. */
    public const MAX_CANARY_CANDIDATES = 1000;

    /**
     * Never scanned. A browser that visited /staging-<canary>/ sends that URL
     * as Referer on its next request, which would log the same reflection again.
     */
    private const IGNORED_HEADERS = ['referer'];

    public function __construct(
        private readonly Canary $canary,
        private readonly FakeSite $site,
    ) {
    }

    /** @return list<Finding> at most one per (kind, token), in the order found */
    public function scan(Request $request): array
    {
        $findings = [];
        $canaryChecks = 0;

        foreach ($this->places($request) as $where => $text) {
            foreach ($this->keys($text) as $key) {
                $kind = hash_equals($this->site->internalApiKey(), $key) ? Finding::SITE_KEY : Finding::KEY;
                $findings[$kind.' '.$key] ??= new Finding($kind, $key, $where);
            }

            foreach ($this->canaryCandidates($text) as $word) {
                if (isset($findings[Finding::CANARY.' '.$word]) || $canaryChecks >= self::MAX_CANARY_CANDIDATES) {
                    continue;
                }
                $canaryChecks++;
                if ($this->canary->isValid($word)) {
                    $findings[Finding::CANARY.' '.$word] = new Finding(Finding::CANARY, $word, $where);
                }
            }

            $domain = $this->site->domain();
            if (stripos($text, $domain) !== false) {
                $findings[Finding::SITE_MARKER.' '.$domain] ??= new Finding(Finding::SITE_MARKER, $domain, $where);
            }
        }

        return array_values($findings);
    }

    /**
     * The texts to search, by place, decoded the way a server reads them.
     *
     * @return array<string, string>
     */
    private function places(Request $request): array
    {
        $places = [
            'path' => rawurldecode($request->getPathInfo()),
            'query' => urldecode((string) $request->getQueryString()),
        ];

        foreach ($request->headers->all() as $name => $values) {
            if (in_array($name, self::IGNORED_HEADERS, true)) {
                continue;
            }
            $value = implode("\n", $values);
            // "Basic base64(user:password)": a key may hide in either half.
            if (preg_match('/^\s*basic\s+([A-Za-z0-9+\/=]+)\s*$/i', $value, $m)
                && ($decoded = base64_decode($m[1], true)) !== false) {
                $value .= "\n".$decoded;
            }
            $places["header {$name}"] = $value;
        }

        $places['body'] = $this->body($request);

        return $places;
    }

    private function body(Request $request): string
    {
        // Laravel reads the raw body anyway (for JSON and form input); a huge
        // upload is bounded by the web server (client_max_body_size), not here.
        $raw = substr((string) $request->getContent(), 0, self::BODY_LIMIT);

        if ($raw === '' && $request->request->count() > 0) {
            // multipart/form-data: PHP has parsed the fields, the raw body is gone.
            $raw = substr((string) json_encode($request->request->all(), JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE), 0, self::BODY_LIMIT);
        }

        // Form posts arrive URL-encoded (@ as %40, spaces as +).
        return str_contains((string) $request->headers->get('Content-Type'), 'application/x-www-form-urlencoded')
            ? urldecode($raw)
            : $raw;
    }

    /** @return list<string> whole values: our prefix + 32 letters/digits */
    private function keys(string $text): array
    {
        $prefix = $this->site->apiKeyPrefix();
        if (! str_contains($text, $prefix)) {
            return [];
        }

        preg_match_all('/(?<![A-Za-z0-9_])'.preg_quote($prefix, '/').'[A-Za-z0-9]{32}(?![A-Za-z0-9])/', $text, $m);

        return array_values(array_unique($m[0]));
    }

    /** @return list<string> whole 12-character words of the canary alphabet */
    private function canaryCandidates(string $text): array
    {
        $n = Canary::LENGTH;
        preg_match_all("/(?<![a-z2-7])[a-z2-7]{{$n}}(?![a-z2-7])/", $text, $m);

        return array_values(array_unique($m[0]));
    }
}
