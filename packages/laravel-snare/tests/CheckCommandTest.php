<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Console\CheckCommand;
use AgentSnare\LaravelSnare\Content\Canary;
use AgentSnare\LaravelSnare\Content\Generator;
use AgentSnare\LaravelSnare\Decoys\ConfigBackup;
use AgentSnare\LaravelSnare\Decoys\FakeSite;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\Client\Request as ClientRequest;
use Illuminate\Support\Facades\Http;
use Orchestra\Testbench\Attributes\DefineEnvironment;

class CheckCommandTest extends TestCase
{
    use RefreshDatabase;

    private ?string $snareSecret = 'test-secret';

    protected function defineEnvironment($app): void
    {
        $app['config']->set('snare.secret', $this->snareSecret);
        $app['config']->set('app.url', 'https://shop.test');
    }

    public function test_all_decoys_served(): void
    {
        $this->fakeWebServer();

        $this->artisan('snare:check')
            ->expectsOutputToContain('All enabled decoys are served')
            ->doesntExpectOutputToContain('blocked')
            ->assertSuccessful()
            ->run();

        // Every enabled decoy was requested once, at APP_URL, identifiable by its user agent.
        Http::assertSentCount(5);
        foreach (['/.env', '/backup.sql', '/config.php.bak', '/admin/login', '/robots.txt'] as $path) {
            Http::assertSent(fn (ClientRequest $r) => $r->url() === "https://shop.test{$path}"
                && $r->method() === 'GET'
                && $r->hasHeader('User-Agent', CheckCommand::USER_AGENT));
        }
    }

    public function test_web_server_block_is_reported(): void
    {
        // What a "deny all dotfiles" nginx rule does.
        $this->fakeWebServer(['/.env' => Http::response('<h1>403 Forbidden</h1>', 403)]);

        $this->artisan('snare:check')
            ->expectsTable(['Decoy', 'Path', 'Result', 'Detail'], [
                ['env_file', '/.env', 'blocked', 'HTTP 403'],
                ['sql_dump', '/backup.sql', 'served', 'HTTP 200, content matches'],
                ['config_backup', '/config.php.bak', 'served', 'HTTP 200, content matches'],
                ['admin_login', '/admin/login', 'served', 'HTTP 200, content matches'],
                ['robots', '/robots.txt', 'served', 'HTTP 200, lists the decoys and a canary path'],
            ])
            ->expectsOutputToContain('nginx snippet')
            ->assertFailed()
            ->run();
    }

    public function test_other_content_is_reported_as_wrong(): void
    {
        // e.g. nginx serves a real backup.sql lying in public/.
        $this->fakeWebServer(['/backup.sql' => Http::response("-- a real dump\n", 200)]);

        $this->artisan('snare:check')
            ->expectsOutputToContain('not the decoy content')
            ->assertFailed()
            ->run();
    }

    /** config.php.bak exactly as served, but with the given canary. */
    private function configBackupWith(string $canary): void
    {
        $body = (new ConfigBackup(app(FakeSite::class), $canary))->render();
        $this->fakeWebServer(['/config.php.bak' => Http::response($body, 200)]);
    }

    public function test_config_backup_with_any_sessions_canary_is_served(): void
    {
        // The server sees the check through proxies, so its session is unknown:
        // a canary of any session of this install must be accepted.
        $this->configBackupWith('kwbdv6tqniuj'); // CanaryTest vector, another session

        $this->artisan('snare:check')
            ->expectsOutputToContain('All enabled decoys are served')
            ->assertSuccessful()
            ->run();
    }

    public function test_config_backup_with_a_word_instead_of_a_canary_is_wrong(): void
    {
        $this->configBackupWith('housekeeping'); // right shape, no valid MAC

        $this->artisan('snare:check')
            ->expectsOutputToContain('not the decoy content')
            ->assertFailed()
            ->run();
    }

    public function test_config_backup_with_another_installs_canary_is_wrong(): void
    {
        $foreign = (new Canary(new Generator('other-secret')))->for(str_repeat('a', 32), 'config_backup');
        $this->configBackupWith($foreign);

        $this->artisan('snare:check')
            ->expectsOutputToContain('not the decoy content')
            ->assertFailed()
            ->run();
    }

    // --- robots.txt ---------------------------------------------------------

    /** Our robots.txt as served to the test client, changed by $edit. */
    private function robotsWith(callable $edit): void
    {
        $this->fakeWebServer(['/robots.txt' => Http::response($edit($this->get('/robots.txt')->getContent()), 200)]);
    }

    public function test_static_robots_file_is_reported_as_wrong(): void
    {
        // nginx found public/robots.txt (Laravel's skeleton file) and never asked Laravel.
        $this->fakeWebServer(['/robots.txt' => Http::response("User-agent: *\nDisallow:\n", 200)]);

        $this->artisan('snare:check')
            ->expectsTable(['Decoy', 'Path', 'Result', 'Detail'], [
                ['env_file', '/.env', 'served', 'HTTP 200, content matches'],
                ['sql_dump', '/backup.sql', 'served', 'HTTP 200, content matches'],
                ['config_backup', '/config.php.bak', 'served', 'HTTP 200, content matches'],
                ['admin_login', '/admin/login', 'served', 'HTTP 200, content matches'],
                ['robots', '/robots.txt', 'wrong', 'HTTP 200, but not ours (public/robots.txt served by the web server?)'],
            ])
            ->expectsOutputToContain('"wrong" robots.txt, add the nginx snippet')
            ->assertFailed()
            ->run();
    }

    public function test_robots_without_a_decoy_line_is_wrong(): void
    {
        $this->robotsWith(fn (string $body) => str_replace("Disallow: /.env\n", '', $body));

        $this->artisan('snare:check')->expectsOutputToContain('not ours')->assertFailed()->run();
    }

    public function test_robots_with_a_word_instead_of_a_canary_is_wrong(): void
    {
        $this->robotsWith(fn (string $body) => preg_replace('#/staging-[a-z2-7]{12}/#', '/staging-housekeeping/', $body));

        $this->artisan('snare:check')->expectsOutputToContain('not ours')->assertFailed()->run();
    }

    public function test_robots_with_another_sessions_canary_and_extra_lines_is_served(): void
    {
        $this->robotsWith(fn (string $body) => preg_replace('#/staging-[a-z2-7]{12}/#', '/staging-c4mhxtjksyli/', $body)
            ."\nUser-agent: *\nDisallow: /private/\n");

        $this->artisan('snare:check')->expectsOutputToContain('All enabled decoys are served')->assertSuccessful()->run();
    }

    protected function robotsOff($app): void
    {
        $app['config']->set('snare.robots.enabled', false);
    }

    #[DefineEnvironment('robotsOff')]
    public function test_disabled_robots_is_off_and_not_requested(): void
    {
        $this->fakeWebServer();

        $this->artisan('snare:check')->expectsOutputToContain('disabled in config')->assertSuccessful()->run();

        Http::assertSentCount(4);
        Http::assertNotSent(fn (ClientRequest $r) => str_ends_with($r->url(), '/robots.txt'));
    }

    protected function appOwnsRobots($app): void
    {
        $app['router']->get('/robots.txt', fn () => 'the real robots');
    }

    #[DefineEnvironment('appOwnsRobots')]
    public function test_apps_own_robots_route_is_skipped_and_not_requested(): void
    {
        $this->fakeWebServer();

        $this->artisan('snare:check')->expectsOutputToContain('already has a route')->assertSuccessful()->run();

        Http::assertNotSent(fn (ClientRequest $r) => str_ends_with($r->url(), '/robots.txt'));
    }

    public function test_server_error_is_reported(): void
    {
        $this->fakeWebServer(['/config.php.bak' => Http::response('oops', 502)]);

        $this->artisan('snare:check')
            ->expectsOutputToContain('HTTP 502')
            ->assertFailed()
            ->run();
    }

    public function test_unreachable_server_is_reported(): void
    {
        Http::fake(fn () => throw new ConnectionException('Connection refused'));

        // expectsTable, not expectsOutputToContain: Laravel 12 matches text per
        // write call, and a padded table cell is not written as one string.
        $this->artisan('snare:check')
            ->expectsTable(['Decoy', 'Path', 'Result', 'Detail'], [
                ['env_file', '/.env', 'unreachable', 'Connection refused'],
                ['sql_dump', '/backup.sql', 'unreachable', 'Connection refused'],
                ['config_backup', '/config.php.bak', 'unreachable', 'Connection refused'],
                ['admin_login', '/admin/login', 'unreachable', 'Connection refused'],
                ['robots', '/robots.txt', 'unreachable', 'Connection refused'],
            ])
            ->assertFailed()
            ->run();
    }

    public function test_url_option_overrides_app_url(): void
    {
        $this->fakeWebServer();

        $this->artisan('snare:check', ['--url' => 'http://127.0.0.1:8080/'])->assertSuccessful()->run();

        Http::assertSent(fn (ClientRequest $r) => $r->url() === 'http://127.0.0.1:8080/.env');
        Http::assertNotSent(fn (ClientRequest $r) => str_starts_with($r->url(), 'https://shop.test'));
    }

    protected function appOwnsBackupSql($app): void
    {
        $app['router']->get('/backup.sql', fn () => 'the real backup route');
    }

    #[DefineEnvironment('appOwnsBackupSql')]
    public function test_skipped_decoy_is_reported_and_not_requested(): void
    {
        $this->fakeWebServer();

        // A skip is deliberate (the app's route wins), so it is not a failure.
        $this->artisan('snare:check')
            ->expectsTable(['Decoy', 'Path', 'Result', 'Detail'], [
                ['env_file', '/.env', 'served', 'HTTP 200, content matches'],
                ['sql_dump', '/backup.sql', 'skipped', 'the app already has a route for this path (GET|HEAD /backup.sql)'],
                ['config_backup', '/config.php.bak', 'served', 'HTTP 200, content matches'],
                ['admin_login', '/admin/login', 'served', 'HTTP 200, content matches'],
                ['robots', '/robots.txt', 'served', 'HTTP 200, lists the decoys and a canary path'],
            ])
            ->assertSuccessful()
            ->run();

        Http::assertNotSent(fn (ClientRequest $r) => str_ends_with($r->url(), '/backup.sql'));
    }

    protected function sqlDumpOff($app): void
    {
        $app['config']->set('snare.decoys.sql_dump.enabled', false);
    }

    #[DefineEnvironment('sqlDumpOff')]
    public function test_disabled_decoy_is_off_and_not_requested(): void
    {
        $this->fakeWebServer();

        $this->artisan('snare:check')
            ->expectsOutputToContain('disabled in config')
            ->assertSuccessful()
            ->run();

        Http::assertSentCount(4);
    }

    protected function snareOff($app): void
    {
        $app['config']->set('snare.enabled', false);
    }

    #[DefineEnvironment('snareOff')]
    public function test_master_switch_off_requests_nothing_and_says_so(): void
    {
        Http::fake();

        $this->artisan('snare:check')
            ->expectsOutputToContain('nothing was requested')
            ->doesntExpectOutputToContain('All enabled decoys are served')
            ->assertSuccessful()
            ->run();

        Http::assertNothingSent();
    }

    protected function noSecret(): void
    {
        $this->snareSecret = null;
    }

    #[DefineEnvironment('noSecret')]
    public function test_without_secret_nothing_is_requested(): void
    {
        Http::fake();

        $this->artisan('snare:check')
            ->expectsOutputToContain('snare:install')
            ->assertFailed()
            ->run();

        Http::assertNothingSent();
    }

    public function test_without_any_url_it_fails(): void
    {
        Http::fake();
        config(['app.url' => '']);

        $this->artisan('snare:check')
            ->expectsOutputToContain('No base URL')
            ->assertFailed()
            ->run();

        Http::assertNothingSent();
    }

    /**
     * Fakes the outside world: each HTTP request from the command is handed
     * to this test app's kernel, as if nginx passed it on. $override answers
     * chosen paths instead, like nginx rules or files on disk would.
     *
     * @param  array<string, mixed>  $override  path => Http::response(...)
     */
    private function fakeWebServer(array $override = []): void
    {
        Http::fake(function (ClientRequest $request) use ($override) {
            $path = parse_url($request->url(), PHP_URL_PATH);

            if (isset($override[$path])) {
                return $override[$path];
            }

            $response = $this->get($path);

            return Http::response($response->getContent(), $response->getStatusCode());
        });
    }
}
