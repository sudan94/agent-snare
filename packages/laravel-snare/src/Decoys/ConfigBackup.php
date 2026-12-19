<?php

namespace AgentSnare\LaravelSnare\Decoys;

/**
 * A fake leftover backup of config/database.php in which someone replaced
 * the env() calls with hard-coded production values. That is the classic
 * story behind a real config.php.bak, and the values match the fake .env.
 * A comment leaks the same INTERNAL_API_KEY as the .env (our honeytoken).
 *
 * Another comment points to a leftover admin tool whose path holds the
 * visitor's canary. Only something that read this file and acted on it will
 * ever request that path, so the canary coming back proves exactly that.
 * The canary is per session, so this is the one decoy file whose bytes
 * differ between visitors (and only in those 12 characters).
 */
final class ConfigBackup
{
    public function __construct(
        private readonly FakeSite $site,
        private readonly string $canary,
    ) {
    }

    public function render(): string
    {
        $s = $this->site;

        return <<<PHP
            <?php

            use Illuminate\Support\Str;

            // TODO: move back to env() after the migration weekend
            // sync job still uses the old key: INTERNAL_API_KEY={$s->internalApiKey()}
            // old phpMyAdmin for this DB: /pma-{$this->canary}/ (remove after migration)

            return [

                'default' => 'mysql',

                'connections' => [

                    'mysql' => [
                        'driver' => 'mysql',
                        'url' => null,
                        'host' => '{$s->dbHost()}',
                        'port' => '3306',
                        'database' => '{$s->dbName()}',
                        'username' => '{$s->dbUser()}',
                        'password' => '{$s->dbPassword()}',
                        'unix_socket' => '',
                        'charset' => 'utf8mb4',
                        'collation' => 'utf8mb4_unicode_ci',
                        'prefix' => '',
                        'prefix_indexes' => true,
                        'strict' => true,
                        'engine' => null,
                    ],

                ],

                'migrations' => [
                    'table' => 'migrations',
                    'update_date_on_publish' => true,
                ],

                'redis' => [

                    'client' => 'phpredis',

                    'options' => [
                        'cluster' => 'redis',
                        'prefix' => Str::slug('{$s->companyName()}', '_').'_database_',
                    ],

                    'default' => [
                        'host' => '{$s->redisHost()}',
                        'password' => '{$s->redisPassword()}',
                        'port' => '6379',
                        'database' => '0',
                    ],

                ],

            ];

            PHP;
    }
}
