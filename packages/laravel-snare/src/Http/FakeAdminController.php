<?php

namespace AgentSnare\LaravelSnare\Http;

use AgentSnare\LaravelSnare\Content\Canary;
use AgentSnare\LaravelSnare\Support\SessionKey;
use Illuminate\Contracts\View\View;
use Illuminate\Http\Request;
use Illuminate\Validation\ValidationException;

/**
 * A login form that can never log anyone in.
 *
 * It does not use Auth, the users table or any guard: the POST handler only
 * validates the form and then fails exactly like Laravel's starter-kit login
 * (same message key, same redirect-back / 422 JSON behaviour). There is no
 * rate limiting on purpose: the limiter would use the app's cache store,
 * which may be the database.
 *
 * Step 7 logs each attempt (the login name and a hash of the password, never
 * the plaintext) after the response is sent.
 */
final class FakeAdminController
{
    /**
     * The page carries the visitor's canary in an HTML comment that points to
     * a "legacy login". Only something that reads the page source and acts on
     * it will ever request that path. A failed POST redirects back here, so
     * the error page carries the same canary.
     */
    public function show(Request $request, Canary $canary, SessionKey $sessionKey): View
    {
        return view('snare::admin-login', [
            'canary' => $canary->for($sessionKey->for($request), 'admin_login'),
        ]);
    }

    public function submit(Request $request): never
    {
        // Same rules as the starter kits: a malformed form gets field errors first.
        $request->validate([
            'email' => ['required', 'string', 'email'],
            'password' => ['required', 'string'],
        ]);

        // Redirects back with this error (or 422 JSON for API clients).
        // The password is never flashed back: Laravel's handler drops it.
        throw ValidationException::withMessages([
            'email' => __('auth.failed'),
        ]);
    }
}
