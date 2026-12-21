<?php

namespace AgentSnare\LaravelSnare\Tests;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Schema;

/**
 * No RefreshDatabase here on purpose: it would run our migration before the
 * test, and we want to see snare:install create the table itself. Each test
 * gets a fresh in-memory SQLite database anyway.
 */
class InstallCommandTest extends TestCase
{
    private const SECRET_LINE = '/^SNARE_SECRET=([0-9a-f]{64})$/m';

    private string $envDir;

    protected function setUp(): void
    {
        parent::setUp();

        // A throwaway folder as the app's .env location, so tests never write
        // into the Testbench skeleton's real .env.
        $this->envDir = sys_get_temp_dir().'/snare-install-'.bin2hex(random_bytes(4));
        mkdir($this->envDir);
        $this->app->useEnvironmentPath($this->envDir);
        // The same folder as public/, for the robots.txt tests.
        $this->app->usePublicPath($this->envDir);

        $this->removePublishedConfig();
    }

    protected function tearDown(): void
    {
        $this->removePublishedConfig();
        // Only files this test class created in its own temp folder.
        foreach (glob($this->envDir.'/migrations/*.php') as $file) {
            unlink($file);
        }
        @rmdir($this->envDir.'/migrations');
        @unlink($this->envDir.'/.env');
        @unlink($this->envDir.'/robots.txt');
        @rmdir($this->envDir);

        parent::tearDown();
    }

    public function test_fresh_install_sets_everything_up(): void
    {
        $this->writeEnv("APP_NAME=Shop\n");

        $this->artisan('snare:install')
            ->expectsOutputToContain('location = /.env {')
            ->expectsOutputToContain('rewrite ^ /index.php last;')
            ->expectsOutputToContain('deleted after 30 days by `php artisan snare:prune`, scheduled daily')
            ->expectsOutputToContain('`php artisan schedule:run` every minute')
            ->assertSuccessful()
            ->run();

        $this->assertMatchesRegularExpression('/\AAPP_NAME=Shop\nSNARE_SECRET=[0-9a-f]{64}\n\z/', $this->readEnv());
        $this->assertFileExists(config_path('snare.php'));
        $this->assertTrue(Schema::hasTable('snare_events'));
    }

    public function test_only_our_migration_runs(): void
    {
        // Give the app a pending migration of its own (in a temp database
        // folder). A plain `migrate` would run it too.
        $this->app->useDatabasePath($this->envDir);
        mkdir($this->envDir.'/migrations');
        file_put_contents($this->envDir.'/migrations/2026_01_01_000000_create_orders_table.php', <<<'PHP'
            <?php
            use Illuminate\Database\Migrations\Migration;
            use Illuminate\Database\Schema\Blueprint;
            use Illuminate\Support\Facades\Schema;
            return new class extends Migration {
                public function up(): void { Schema::create('orders', fn (Blueprint $t) => $t->id()); }
            };
            PHP);
        $this->writeEnv('');

        $this->artisan('snare:install')->assertSuccessful()->run();

        $this->assertTrue(Schema::hasTable('snare_events'));
        $this->assertFalse(Schema::hasTable('orders'));

        // Control: the app's own migration really is pending and runnable.
        $this->artisan('migrate')->assertSuccessful()->run();
        $this->assertTrue(Schema::hasTable('orders'));
    }

    public function test_second_run_changes_nothing(): void
    {
        $this->writeEnv("APP_NAME=Shop\n");
        $this->artisan('snare:install')->assertSuccessful()->run();

        $env = $this->readEnv();
        file_put_contents(config_path('snare.php'), "\n// edited by the app\n", FILE_APPEND);
        $config = file_get_contents(config_path('snare.php'));

        $this->artisan('snare:install')
            ->expectsOutputToContain('SNARE_SECRET already set in .env')
            ->assertSuccessful()
            ->run();

        $this->assertSame($env, $this->readEnv());
        $this->assertSame($config, file_get_contents(config_path('snare.php')));
    }

    public function test_empty_line_is_filled_in_place(): void
    {
        // As copied from an .env.example that lists the key without a value.
        $this->writeEnv("APP_NAME=Shop\nSNARE_SECRET=\nAPP_DEBUG=false");

        $this->artisan('snare:install')->assertSuccessful()->run();

        $env = $this->readEnv();
        $this->assertMatchesRegularExpression('/\AAPP_NAME=Shop\nSNARE_SECRET=[0-9a-f]{64}\nAPP_DEBUG=false\z/', $env);
        $this->assertSame(1, substr_count($env, 'SNARE_SECRET='));
    }

    public function test_missing_final_newline_does_not_glue_lines(): void
    {
        $this->writeEnv('APP_DEBUG=false');

        $this->artisan('snare:install')->assertSuccessful()->run();

        $this->assertMatchesRegularExpression('/\AAPP_DEBUG=false\nSNARE_SECRET=[0-9a-f]{64}\n\z/', $this->readEnv());
    }

    public function test_secret_from_real_environment_is_kept(): void
    {
        // e.g. set by Docker or Forge, not in .env. config() reflects it.
        config(['snare.secret' => 'set-by-the-platform']);
        $this->writeEnv("APP_NAME=Shop\n");

        $this->artisan('snare:install')
            ->expectsOutputToContain('already set in the environment')
            ->assertSuccessful()
            ->run();

        $this->assertSame("APP_NAME=Shop\n", $this->readEnv());
    }

    public function test_fails_without_env_file_and_without_secret(): void
    {
        $this->artisan('snare:install')
            ->expectsOutputToContain('No .env file')
            ->assertFailed()
            ->run();

        $this->assertFileDoesNotExist($this->envDir.'/.env');
        $this->assertFileDoesNotExist(config_path('snare.php'));
        $this->assertFalse(Schema::hasTable('snare_events'));
    }

    public function test_secret_is_never_printed(): void
    {
        $this->writeEnv('');

        $this->assertSame(0, Artisan::call('snare:install'));

        $this->assertMatchesRegularExpression(self::SECRET_LINE, $this->readEnv());
        preg_match(self::SECRET_LINE, $this->readEnv(), $m);
        $this->assertStringNotContainsString($m[1], Artisan::output());
    }

    public function test_production_without_force_does_not_migrate(): void
    {
        // Laravel's runningUnitTests() just checks env === 'testing', so once
        // env is production the prompt behaves as in a real script without a
        // terminal (e.g. a Docker build): migrate's "Are you sure?" gets its
        // default answer, no, and nothing is migrated.
        $this->app['env'] = 'production';
        $this->writeEnv('');

        $this->artisan('snare:install')
            ->expectsOutputToContain('did not run')
            ->assertFailed()
            ->run();

        $this->assertFalse(Schema::hasTable('snare_events'));
    }

    public function test_production_with_force_migrates_without_asking(): void
    {
        $this->app['env'] = 'production';
        $this->writeEnv('');

        $this->artisan('snare:install', ['--force' => true])->assertSuccessful()->run();

        $this->assertTrue(Schema::hasTable('snare_events'));
    }

    public function test_snippet_follows_the_config(): void
    {
        $this->writeEnv('');
        config([
            'snare.decoys.env_file.enabled' => false,
            'snare.decoys.config_backup.path' => '/.config.php.bak',
        ]);

        $this->artisan('snare:install')
            ->expectsOutputToContain('location = /.config.php.bak {')
            ->doesntExpectOutputToContain('location = /.env {')
            ->doesntExpectOutputToContain('location = /backup.sql {')
            ->assertSuccessful()
            ->run();
    }

    public function test_no_snippet_without_dotfile_decoys_and_robots(): void
    {
        $this->writeEnv('');
        config(['snare.decoys.env_file.enabled' => false, 'snare.robots.enabled' => false]);
        file_put_contents($this->envDir.'/robots.txt', "Disallow: /private/\n");

        $this->artisan('snare:install')
            ->expectsOutputToContain('no nginx change needed')
            ->doesntExpectOutputToContain('location =')
            ->assertSuccessful()
            ->run();
    }

    public function test_robots_line_is_in_the_snippet(): void
    {
        $this->writeEnv('');
        config(['snare.decoys.env_file.enabled' => false]);

        $this->artisan('snare:install')
            ->expectsOutputToContain('location = /robots.txt {')
            ->doesntExpectOutputToContain('public/robots.txt exists')
            ->assertSuccessful()
            ->run();
    }

    public function test_skeleton_robots_file_is_mentioned_without_rules_to_move(): void
    {
        $this->writeEnv('');
        // Laravel's skeleton file: allows everything.
        file_put_contents($this->envDir.'/robots.txt', "User-agent: *\nDisallow:\n");

        $this->artisan('snare:install')
            ->expectsOutputToContain('public/robots.txt exists')
            ->doesntExpectOutputToContain('has its own rules')
            ->assertSuccessful()
            ->run();

        $this->assertFileExists($this->envDir.'/robots.txt'); // never touched
    }

    public function test_robots_file_rules_are_listed_for_the_config(): void
    {
        $this->writeEnv('');
        file_put_contents($this->envDir.'/robots.txt', "# ours\nUser-agent: *\nDisallow: /private/\n\nSitemap: https://shop.test/sitemap.xml\n");

        $this->artisan('snare:install')
            ->expectsOutputToContain('has its own rules')
            ->expectsOutputToContain("'Disallow: /private/',")
            ->expectsOutputToContain("'Sitemap: https://shop.test/sitemap.xml',")
            // Kept: in extra, a Disallow line needs its User-agent group.
            ->expectsOutputToContain("'User-agent: *',")
            ->doesntExpectOutputToContain("'# ours',")
            ->assertSuccessful()
            ->run();
    }

    private function writeEnv(string $contents): void
    {
        file_put_contents($this->envDir.'/.env', $contents);
    }

    private function readEnv(): string
    {
        return file_get_contents($this->envDir.'/.env');
    }

    private function removePublishedConfig(): void
    {
        @unlink(config_path('snare.php'));
    }
}
