<?php

namespace AgentSnare\LaravelSnare\Console;

use AgentSnare\LaravelSnare\Routing\DecoyRoutes;
use Illuminate\Console\Command;

/**
 * php artisan snare:install
 *
 * Everything an app needs after `composer require`, and safe to run again:
 *   1. SNARE_SECRET in .env (an existing secret is never replaced)
 *   2. config/snare.php published (an existing copy is never overwritten)
 *   3. our migration run (only ours, not the app's other pending ones)
 *   4. the nginx snippet printed, so dotfile decoys like /.env and robots.txt
 *      reach Laravel
 */
class InstallCommand extends Command
{
    protected $signature = 'snare:install
        {--force : Run the migration in production without asking}';

    protected $description = 'Set up laravel-snare: secret, config, migration, nginx snippet';

    private const MIGRATIONS = __DIR__.'/../../database/migrations';

    public function handle(): int
    {
        if (! $this->ensureSecret()) {
            return self::FAILURE;
        }

        // Without --force, vendor:publish skips files that already exist,
        // so a config the app has edited survives a second run.
        $this->call('vendor:publish', ['--tag' => 'snare-config']);

        // --path limits `migrate` to our folder. A plain `migrate` would also
        // run every other pending migration of the app, which an install
        // command has no business doing. In production, migrate asks for
        // confirmation itself unless --force is passed through.
        $migrated = $this->call('migrate', [
            '--path' => realpath(self::MIGRATIONS),
            '--realpath' => true,
            '--force' => (bool) $this->option('force'),
        ]);

        if ($migrated !== self::SUCCESS) {
            $this->components->error('The snare_events migration did not run. Run snare:install again (with --force in production).');

            return self::FAILURE;
        }

        $this->printNginxSnippet();
        $this->printRetention();

        $this->components->info('laravel-snare is installed. Run `php artisan snare:check` once the app is behind its web server.');

        return self::SUCCESS;
    }

    /**
     * Retention only happens if the app runs Laravel's scheduler, which many
     * apps never set up. Say so at install time instead of failing silently.
     */
    private function printRetention(): void
    {
        $days = PruneCommand::retentionDays(config('snare.retention_days'));

        $this->newLine();
        $this->line($days === null
            ? 'SNARE_RETENTION_DAYS is invalid (1 to 3650 allowed): snare:prune will refuse to run until it is fixed.'
            : "Events (they hold IP addresses) are deleted after {$days} days by `php artisan snare:prune`, scheduled daily.");
        $this->line('That needs Laravel\'s scheduler: a cron entry running `php artisan schedule:run` every minute.');
    }

    /**
     * Makes sure a secret exists. Returns false if we could not do that.
     * The secret itself is never printed: console output ends up in CI and
     * Docker build logs.
     */
    private function ensureSecret(): bool
    {
        $file = $this->laravel->environmentFilePath();
        $contents = is_file($file) ? file_get_contents($file) : null;

        // Matches "SNARE_SECRET=" at the start of a line; group 1 is the value.
        $line = '/^SNARE_SECRET=(.*)$/m';
        $fileValue = $contents !== null && preg_match($line, $contents, $m)
            ? trim($m[1], " \t\r\"'")
            : '';

        if ($fileValue !== '') {
            $this->components->info('SNARE_SECRET already set in .env, keeping it.');

            return true;
        }

        // Set some other way, e.g. a real environment variable in Docker or
        // on a platform like Forge/Vapor. That value wins over .env anyway.
        if ((string) config('snare.secret') !== '') {
            $this->components->info('SNARE_SECRET already set in the environment, keeping it.');

            return true;
        }

        if ($contents === null) {
            $this->components->error("No .env file at {$file}. Set SNARE_SECRET in your environment to a long random value, e.g. the output of: php -r \"echo bin2hex(random_bytes(32));\"");

            return false;
        }

        // 64 hex characters: no quoting problems in .env, 256 bits of entropy.
        $secret = bin2hex(random_bytes(32));

        $contents = preg_match($line, $contents)
            // An empty "SNARE_SECRET=" line exists (e.g. copied from .env.example): fill it in place.
            ? preg_replace($line, 'SNARE_SECRET='.$secret, $contents, 1)
            : $contents.($contents === '' || str_ends_with($contents, "\n") ? '' : "\n")."SNARE_SECRET={$secret}\n";

        file_put_contents($file, $contents);

        $this->components->info('SNARE_SECRET written to .env.');

        if ($this->laravel->configurationIsCached()) {
            $this->components->warn('Config is cached: run `php artisan config:cache` again so the new secret is used.');
        }

        return true;
    }

    /**
     * Many nginx configs (including Laravel Forge's default) contain
     *     location ~ /\.(?!well-known).* { deny all; }
     * which answers /.env with 403 before PHP ever sees it. An exact-match
     * location ("=") beats every regex location in nginx, so these blocks
     * win. `rewrite ... last` hands the request to index.php without ever
     * looking for a file on disk; Laravel still sees the original path,
     * because fastcgi_params passes REQUEST_URI from $request_uri.
     */
    private function printNginxSnippet(): void
    {
        $paths = [];

        foreach ((array) config('snare.decoys', []) as $decoy) {
            $path = (string) ($decoy['path'] ?? '');

            // Only paths with a segment starting with a dot are hit by the deny rule.
            if (($decoy['enabled'] ?? false) && preg_match('#(^|/)\.#', $path)) {
                $paths[] = '/'.ltrim($path, '/');
            }
        }

        // nginx serves public/robots.txt itself (try_files finds the file),
        // so our route would never be asked.
        $robots = (bool) config('snare.robots.enabled');
        if ($robots) {
            $paths[] = DecoyRoutes::ROBOTS_PATH;
        }

        if ($paths === []) {
            $this->components->info('No dotfile decoys or robots.txt enabled, no nginx change needed.');

            return;
        }

        $this->newLine();
        $this->line('Add this to your nginx server block, then reload nginx:');
        $this->newLine();
        $this->line('    # laravel-snare: let decoy dotfiles and robots.txt reach Laravel');

        foreach ($paths as $path) {
            $this->line("    location = {$path} {");
            $this->line('        rewrite ^ /index.php last;');
            $this->line('    }');
        }

        $this->newLine();
        $this->line('Apache with Laravel\'s default public/.htaccess needs no change for dotfiles.');

        if ($robots) {
            $this->explainStaticRobots();
        }
    }

    /**
     * Our robots.txt replaces public/robots.txt. The file is never changed
     * here; we only say what it means and which of its lines would be lost.
     */
    private function explainStaticRobots(): void
    {
        $file = public_path('robots.txt');
        if (! is_file($file)) {
            return;
        }

        $lines = array_values(array_filter(
            array_map('trim', preg_split('/\R/', (string) file_get_contents($file))),
            fn (string $line) => $line !== '' && ! str_starts_with($line, '#'),
        ));

        // Laravel's skeleton ships "User-agent: *" + an empty "Disallow:",
        // which allows everything: nothing worth moving. Anything beyond that
        // is listed with all its lines, User-agent included, because a
        // Disallow line outside a User-agent group is invalid.
        $default = ['user-agent:*', 'disallow:'];
        $hasRules = array_filter($lines, fn (string $line) => ! in_array(strtolower(preg_replace('/\s+/', '', $line)), $default, true));
        $rules = $hasRules === [] ? [] : $lines;

        $this->newLine();
        $this->line('public/robots.txt exists. With the snippet above, Laravel answers /robots.txt');
        $this->line('instead. Apache and other servers serve the file first: remove it there.');

        if ($rules !== []) {
            $this->components->warn('public/robots.txt has its own rules. Move them into config/snare.php, robots.extra:');
            foreach ($rules as $line) {
                $this->line('    '.var_export($line, true).',');
            }
        }
    }
}
