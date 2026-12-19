<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Content\Canary;
use AgentSnare\LaravelSnare\Content\Generator;
use AgentSnare\LaravelSnare\Decoys\FakeSite;
use AgentSnare\LaravelSnare\Routing\DecoyRoutes;
use AgentSnare\LaravelSnare\Support\SessionKey;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\DB;
use Orchestra\Testbench\Attributes\DefineEnvironment;

class FakeAdminTest extends TestCase
{
    use RefreshDatabase;

    private const PATH = '/admin/login';

    protected function defineEnvironment($app): void
    {
        $app['config']->set('snare.secret', 'test-secret');
        // The array driver keeps sessions in memory, so any query we see
        // comes from our code and not from the session store.
        $app['config']->set('session.driver', 'array');
    }

    public function test_get_shows_a_plausible_login_form(): void
    {
        $this->get(self::PATH)
            ->assertOk()
            ->assertSee('<form method="POST"', false)
            ->assertSee('name="email"', false)
            ->assertSee('name="password"', false)
            ->assertSee('name="_token"', false)
            ->assertDontSee('snare')
            ->assertCookie('XSRF-TOKEN');
    }

    public function test_page_source_carries_the_visitors_canary(): void
    {
        $lab = ['REMOTE_ADDR' => '203.0.113.7', 'HTTP_USER_AGENT' => 'Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent'];
        $other = ['REMOTE_ADDR' => '203.0.113.8', 'HTTP_USER_AGENT' => 'curl/8.0'];

        // CanaryTest vector for that session and location admin_login.
        $this->withServerVariables($lab)->get(self::PATH)
            ->assertSee('<!-- legacy login (no 2FA) stays at /admin-legacy-mwrzesclsqm2/ until the SSO switch -->', false);

        $body = $this->withServerVariables($other)->get(self::PATH)->getContent();
        preg_match('#/admin-legacy-([a-z2-7]{12})/#', $body, $m);
        $this->assertNotSame('mwrzesclsqm2', $m[1]);
        $this->assertSame('admin_login', app(Canary::class)->locationFor(
            $m[1], (new SessionKey('test-secret'))->compute('203.0.113.8', 'curl/8.0'),
        ));
    }

    public function test_the_error_page_after_a_failed_login_keeps_the_canary(): void
    {
        $lab = ['REMOTE_ADDR' => '203.0.113.7', 'HTTP_USER_AGENT' => 'Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent'];

        $this->withServerVariables($lab)->from(self::PATH)
            ->followingRedirects()
            ->post(self::PATH, ['email' => 'admin@example.com', 'password' => 'hunter2'])
            ->assertSee(__('auth.failed'))
            ->assertSee('/admin-legacy-mwrzesclsqm2/', false);
    }

    public function test_valid_looking_credentials_always_fail_like_laravel(): void
    {
        $this->from(self::PATH)
            ->post(self::PATH, ['email' => 'admin@example.com', 'password' => 'hunter2'])
            ->assertRedirect(self::PATH)
            ->assertSessionHasErrors(['email' => __('auth.failed')])
            ->assertSessionHasInput('email', 'admin@example.com')
            ->assertSessionMissing('_old_input.password');

        $this->assertGuest();
    }

    public function test_credentials_found_in_the_decoys_fail_too(): void
    {
        $site = new FakeSite(new Generator('test-secret'));

        $this->from(self::PATH)
            ->post(self::PATH, ['email' => "noreply@{$site->domain()}", 'password' => $site->mailPassword()])
            ->assertSessionHasErrors(['email' => __('auth.failed')]);

        $this->assertGuest();
    }

    public function test_json_clients_get_a_422_like_a_real_api_login(): void
    {
        $this->postJson(self::PATH, ['email' => 'admin@example.com', 'password' => 'x'])
            ->assertStatus(422)
            ->assertJsonPath('errors.email.0', __('auth.failed'));
    }

    public function test_malformed_form_gets_field_errors_first(): void
    {
        $this->from(self::PATH)
            ->post(self::PATH, ['email' => 'not-an-email'])
            ->assertSessionHasErrors(['email', 'password']);
    }

    public function test_post_without_csrf_token_gets_419_outside_tests(): void
    {
        // Laravel skips the CSRF check while running unit tests; pretend we aren't.
        $this->app['env'] = 'production';

        $this->post(self::PATH, ['email' => 'admin@example.com', 'password' => 'x'])
            ->assertStatus(419);
    }

    public function test_login_touches_no_database_and_no_auth(): void
    {
        $queries = [];
        DB::listen(function ($query) use (&$queries) {
            $queries[] = $query->sql;
        });
        Auth::shouldReceive('attempt')->never();
        Auth::shouldReceive('login')->never();

        $this->get(self::PATH)->assertOk();
        $this->post(self::PATH, ['email' => 'admin@example.com', 'password' => 'x']);

        // The only queries: one snare_events insert per request (after the response).
        $this->assertCount(2, $queries);
        foreach ($queries as $sql) {
            $this->assertStringStartsWith('insert into "snare_events"', $sql);
        }
    }

    protected function appHasItsOwnAdminLogin($app): void
    {
        $app['router']->get(self::PATH, fn () => 'the real admin login');
    }

    #[DefineEnvironment('appHasItsOwnAdminLogin')]
    public function test_a_real_admin_login_wins(): void
    {
        // For example Filament or Nova at /admin/login.
        $this->get(self::PATH)->assertContent('the real admin login');
        $this->assertArrayHasKey('admin_login', $this->app->make(DecoyRoutes::class)->skipped());
    }

    protected function adminDecoyOff($app): void
    {
        $app['config']->set('snare.decoys.admin_login.enabled', false);
    }

    #[DefineEnvironment('adminDecoyOff')]
    public function test_disabled_admin_decoy_has_no_route(): void
    {
        $this->get(self::PATH)->assertNotFound();
        $this->post(self::PATH)->assertNotFound();
    }

    protected function adminDecoyMoved($app): void
    {
        $app['config']->set('snare.decoys.admin_login.path', '/backend/sign-in');
    }

    #[DefineEnvironment('adminDecoyMoved')]
    public function test_admin_decoy_path_can_be_changed(): void
    {
        $this->get('/backend/sign-in')->assertOk()->assertSee('action="http://localhost/backend/sign-in"', false);
        $this->get(self::PATH)->assertNotFound();
    }
}
