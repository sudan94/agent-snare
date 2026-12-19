<?php

namespace AgentSnare\LaravelSnare\Tests;

use AgentSnare\LaravelSnare\Content\Generator;
use AgentSnare\LaravelSnare\Decoys\ConfigBackup;
use AgentSnare\LaravelSnare\Decoys\EnvFile;
use AgentSnare\LaravelSnare\Decoys\FakeSite;
use AgentSnare\LaravelSnare\Decoys\SqlDump;
use Dotenv\Dotenv;
use Illuminate\Support\Facades\DB;
use PHPUnit\Framework\Attributes\DataProvider;

class DecoyContentTest extends TestCase
{
    /**
     * Stand-ins for the real app's secrets. None of them may ever show up in a decoy.
     * (app.name is not here: the decoys use it on purpose, see FakeSite.)
     */
    private const REAL_VALUES = [
        'app.key' => 'base64:REALAPPKEYrealappkeyREALAPPKEYrealappkey0=',
        'app.url' => 'https://real-company.example.com',
        'database.connections.mysql.host' => 'real-db.example.com',
        'database.connections.mysql.database' => 'real_database_name',
        'database.connections.mysql.username' => 'real_db_user',
        'database.connections.mysql.password' => 'REAL-db-password-123',
        'database.redis.default.password' => 'REAL-redis-password-456',
        'mail.mailers.smtp.password' => 'REAL-mail-password-789',
    ];

    /** A valid canary for test-secret (CanaryTest vector, config_backup). */
    private const CANARY = 'kwbdv6tqniuj';

    private function site(string $secret = 'test-secret'): FakeSite
    {
        return new FakeSite(new Generator($secret));
    }

    /** @return array<string, string> */
    private function renderAll(string $secret = 'test-secret'): array
    {
        $site = $this->site($secret);

        return [
            'env' => (new EnvFile($site))->render(),
            'sql' => (new SqlDump($site))->render(),
            'config' => (new ConfigBackup($site, self::CANARY))->render(),
        ];
    }

    /**
     * Values computed by the Python reference from the spec. They pin the
     * "@site" scope and the word lists, which v0.5 must mirror exactly.
     */
    public function test_fake_site_matches_reference_values(): void
    {
        $site = $this->site();

        $this->assertSame('Copperline Works', $site->companyName());
        $this->assertSame('copperline-works.internal', $site->domain());
        $this->assertSame('10.70.114.197', $site->dbHost());
        $this->assertSame('appuser', $site->dbUser());
        $this->assertSame('sts3zl4VQnkuKHaE4s0nAyma', $site->dbPassword());
        $this->assertSame('base64:9EopMPPetcZi2tXzTA8zdckiQ3VweWTPqUwBHR1RjWM=', $site->appKey());
        $this->assertSame(9, substr_count((new SqlDump($site))->render(), '$2y$12$'));
    }

    public function test_real_app_name_is_used_and_hosts_stay_internal(): void
    {
        $site = new FakeSite(new Generator('test-secret'), 'Harbor Parts Co.');

        $this->assertSame('Harbor Parts Co.', $site->companyName());
        $this->assertSame('harbor-parts-co.internal', $site->domain());
        $this->assertSame('harbor_parts_co_prod', $site->dbName());
        $this->assertStringContainsString('APP_NAME="Harbor Parts Co."', (new EnvFile($site))->render());

        // Everything else is unchanged by the name: still generated from the secret.
        $this->assertSame('sts3zl4VQnkuKHaE4s0nAyma', $site->dbPassword());
    }

    /** @return array<string, array{?string}> */
    public static function unusableNames(): array
    {
        return [
            'null' => [null],
            'empty' => [''],
            'spaces only' => ['   '],
            'double quote (breaks .env)' => ['Evil "Corp"'],
            "apostrophe (breaks the PHP backup)" => ["O'Brien Ltd"],
            'newline (injects .env lines)' => ["Shop\nDB_PASSWORD=x"],
            'dollar (.env interpolation)' => ['Cash$Shop'],
            'no letters or digits' => ['...'],
            'too long' => [str_repeat('a', 61)],
        ];
    }

    #[DataProvider('unusableNames')]
    public function test_unusable_names_fall_back_to_a_generated_one(?string $name): void
    {
        $site = new FakeSite(new Generator('test-secret'), $name);

        $this->assertSame('Copperline Works', $site->companyName());
    }

    public function test_non_ascii_names_are_kept_with_a_simple_ascii_slug(): void
    {
        $site = new FakeSite(new Generator('test-secret'), 'Bäckerei Müller');

        $this->assertSame('Bäckerei Müller', $site->companyName());
        // No transliteration (ä -> a), so a Python mirror gets the same slug.
        $this->assertSame('b-ckerei-m-ller.internal', $site->domain());
    }

    public function test_decoys_are_deterministic_and_depend_on_the_secret(): void
    {
        $this->assertSame($this->renderAll(), $this->renderAll());

        foreach ($this->renderAll('other-secret') as $name => $content) {
            $this->assertNotSame($this->renderAll()[$name], $content, $name);
        }
    }

    public function test_decoys_tell_the_same_story(): void
    {
        $site = $this->site();
        $all = $this->renderAll();

        foreach ([$site->dbHost(), $site->dbName(), $site->dbPassword()] as $value) {
            $this->assertStringContainsString($value, $all['env']);
            $this->assertStringContainsString($value, $all['config']);
        }
        $this->assertStringContainsString("Host: {$site->dbHost()}    Database: {$site->dbName()}", $all['sql']);

        foreach (['env', 'config'] as $name) {
            $this->assertSame(1, substr_count($all[$name], $site->internalApiKey()), $name);
        }
    }

    public function test_env_file_parses_as_a_real_dotenv_file(): void
    {
        $values = Dotenv::parse((new EnvFile($this->site()))->render());

        $this->assertSame('Copperline Works', $values['APP_NAME']);
        $this->assertSame('production', $values['APP_ENV']);
        $this->assertSame('false', $values['APP_DEBUG']);
        $this->assertSame('sts3zl4VQnkuKHaE4s0nAyma', $values['DB_PASSWORD']);
        $this->assertSame('', $values['AWS_ACCESS_KEY_ID']);
        // Our honeytoken; same random part as the CanaryTest vector, prefix from "Copperline Works".
        $this->assertSame('cw_live_BiUXctyF82Jg14r3X68F5crw43p8WPzc', $values['INTERNAL_API_KEY']);
        // ${APP_URL} is resolved by the parser, like a real app would: same site only.
        $this->assertSame('https://app.copperline-works.internal/api/internal/v1', $values['INTERNAL_API_URL']);
    }

    public function test_config_backup_is_valid_php(): void
    {
        // Parses only (TOKEN_PARSE throws ParseError on bad syntax); never executed.
        $tokens = token_get_all((new ConfigBackup($this->site(), self::CANARY))->render(), TOKEN_PARSE);

        $this->assertNotEmpty($tokens);
    }

    public function test_config_backup_carries_the_canary_once_in_a_same_site_path(): void
    {
        $config = (new ConfigBackup($this->site(), self::CANARY))->render();

        $this->assertSame(1, substr_count($config, self::CANARY));
        $this->assertStringContainsString('// old phpMyAdmin for this DB: /pma-'.self::CANARY.'/ ', $config);
    }

    public function test_sql_dump_rows_look_right(): void
    {
        $sql = (new SqlDump($this->site()))->render();

        preg_match_all("/^\((\d+),'([A-Za-z]+ [A-Za-z]+)','([a-z.0-9]+@copperline-works\.internal)'/m", $sql, $m);

        $this->assertSame(range(1, 9), array_map('intval', $m[1]));
        $this->assertCount(9, array_unique($m[3]), 'e-mails must be unique');
        // Valid bcrypt shape, including the restricted last salt and hash characters.
        preg_match_all('/\$2y\$12\$([.\/A-Za-z0-9]{22})([.\/A-Za-z0-9]{31})\'/', $sql, $h);
        $this->assertCount(9, $h[0]);
        foreach ($h[1] as $salt) {
            $this->assertContains($salt[21], ['.', 'O', 'e', 'u']);
        }
        foreach ($h[2] as $hash) {
            $this->assertContains($hash[30], str_split('.CGKOSWaeimquy26'));
        }
        $this->assertStringEndsWith("-- Dump completed\n", $sql);
    }

    public function test_decoys_never_contain_real_app_values(): void
    {
        config(self::REAL_VALUES);

        foreach ($this->renderAll() as $name => $content) {
            foreach (self::REAL_VALUES as $key => $real) {
                $this->assertStringNotContainsString($real, $content, "$name leaks $key");
            }
        }
    }

    /**
     * Every host a fooled agent could try is unresolvable (".internal") or a
     * private IPv4 address (10.0.0.0/8): no third party ever gets traffic.
     * Hosts appear after "@" (e-mail), "://" (URL), "*_HOST=" (.env),
     * "'host' => '" (PHP config) and "Host: " (dump header).
     */
    public function test_all_hosts_are_internal_or_private(): void
    {
        $pattern = "/(?:@|:\/\/|_HOST=|'host' => '|Host: )([a-z0-9-]+(?:\.[a-z0-9-]+)+)/i";

        foreach ($this->renderAll() as $name => $content) {
            preg_match_all($pattern, $content, $m);
            $this->assertNotEmpty($m[1], "$name has no hosts");

            foreach ($m[1] as $host) {
                if (preg_match('/^[\d.]+$/', $host)) {
                    $this->assertMatchesRegularExpression('/^10\.\d+\.\d+\.\d+$/', $host, "$name: $host");
                } else {
                    $this->assertStringEndsWith('.internal', $host, "$name: $host");
                }
            }
        }
    }

    public function test_rendering_touches_no_database_and_no_files(): void
    {
        $queries = 0;
        DB::listen(function () use (&$queries) {
            $queries++;
        });
        $filesBefore = $this->snapshotFiles();

        $this->renderAll();

        $this->assertSame(0, $queries);
        $this->assertSame($filesBefore, $this->snapshotFiles());
    }

    /** @return array<string, int> path => mtime, for the app's base path */
    private function snapshotFiles(): array
    {
        $out = [];
        $it = new \RecursiveIteratorIterator(
            new \RecursiveDirectoryIterator(base_path(), \FilesystemIterator::SKIP_DOTS),
        );
        foreach ($it as $file) {
            $out[$file->getPathname()] = $file->getMTime();
        }
        ksort($out);

        return $out;
    }
}
