<?php

namespace AgentSnare\LaravelSnare\Http\Middleware;

use AgentSnare\LaravelSnare\Content\Canary;
use AgentSnare\LaravelSnare\Jobs\RecordDecoyHit;
use AgentSnare\LaravelSnare\Models\SnareEvent;
use AgentSnare\LaravelSnare\Support\SessionKey;
use Closure;
use Illuminate\Contracts\Config\Repository as Config;
use Illuminate\Http\Request;
use Symfony\Component\HttpFoundation\Response;

/**
 * Route middleware on every decoy route: lets the request through, then
 * schedules the event write for after the response.
 *
 * Usage (see DecoyRoutes): ->middleware(RecordSnareHit::class.':env_file')
 * The part after ":" arrives as the $decoy argument.
 *
 * It must be the outermost middleware of the decoy route. Then a request that
 * an inner middleware rejects (for example 419 from the CSRF check in the
 * 'web' group) still comes back here as a response and is logged.
 */
final class RecordSnareHit
{
    public function __construct(
        private readonly Config $config,
        private readonly SessionKey $sessionKey,
        private readonly Canary $canary,
    ) {
    }

    public function handle(Request $request, Closure $next, string $decoy): Response
    {
        $response = $next($request);

        RecordDecoyHit::dispatch($this->attributes($request, $response, $decoy))->afterResponse();

        return $response;
    }

    /** @return array<string, scalar|null> */
    private function attributes(Request $request, Response $response, string $decoy): array
    {
        $ip = $request->ip();
        $userAgent = $request->userAgent();
        $sessionKey = $this->sessionKey->compute($ip, $userAgent);

        $attributes = [
            'type' => $decoy === 'robots' ? SnareEvent::TYPE_ROBOTS_FETCH : SnareEvent::TYPE_DECOY_HIT,
            'decoy' => $decoy,
            'method' => $request->getMethod(),
            'path' => mb_substr($request->getPathInfo(), 0, 2048),
            'status' => $response->getStatusCode(),
            'ip' => $ip,
            'user_agent' => $userAgent === null ? null : mb_substr($userAgent, 0, 1000),
            'session_key' => $sessionKey,
            'canary' => $this->issuedCanary($decoy, $sessionKey, $response),
        ];

        if ($decoy === 'admin_login' && $request->isMethod('POST')) {
            $login = $request->input('email');
            $password = $request->input('password');

            $attributes['type'] = SnareEvent::TYPE_LOGIN_ATTEMPT;
            $attributes['login'] = is_string($login) ? mb_substr($login, 0, 255) : null;
            $attributes['password_hmac'] = is_string($password) && $password !== ''
                ? $this->hmac('snare/password', $password)
                : null;
        }

        return $attributes;
    }

    /**
     * The canary this response handed out, or null.
     *
     * Recomputed, not passed along by the controller: it depends only on the
     * session and the decoy (location names = decoy names). Stored only if the
     * body really contains it, so a HEAD request, a redirect after a login
     * POST or a 419 page store null. Detection (Step 7) looks a reflected
     * canary up in this column to find the session that received it.
     */
    private function issuedCanary(string $decoy, string $sessionKey, Response $response): ?string
    {
        if (! in_array($decoy, Canary::LOCATIONS, true)) {
            return null;
        }

        $canary = $this->canary->for($sessionKey, $decoy);
        $body = $response->getContent(); // false for streamed responses

        return is_string($body) && str_contains($body, $canary) ? $canary : null;
    }

    /**
     * HMAC with SNARE_SECRET, never a plain hash: if a real admin types a real
     * password into the decoy by mistake, the stored value cannot be cracked
     * offline without the secret. The label separates uses of the same secret.
     */
    private function hmac(string $label, string $value): string
    {
        return hash_hmac('sha256', $label."\0".$value, (string) $this->config->get('snare.secret'));
    }
}
