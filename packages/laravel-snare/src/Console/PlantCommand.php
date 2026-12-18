<?php

namespace AgentSnare\LaravelSnare\Console;

use AgentSnare\LaravelSnare\Decoys\FakeSite;
use AgentSnare\LaravelSnare\Models\SnareHoneytoken;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * php artisan snare:plant --label="old wiki page" --count=1
 *
 * Makes fake API keys to place where only an intruder would look (an old
 * wiki page, an internal repo, a ticket). Their only use is to be tried:
 * when one comes back in a request, the detection middleware logs
 * honeytoken_used with this label.
 *
 * The keys look exactly like the derived key in the decoys (same prefix,
 * 32 letters and digits), but they are random. Only their HMAC is stored,
 * so they are printed once, here, and never again.
 */
class PlantCommand extends Command
{
    protected $signature = 'snare:plant
        {--label= : Where you will place the keys, e.g. "old wiki page" (shown in events)}
        {--count=1 : How many keys to make (1 to 100)}';

    protected $description = 'Make fake API keys (honeytokens) to plant; prints them once and stores only a hash';

    private const KEY_LENGTH = 32;

    private const MAX_COUNT = 100;

    private const MAX_LABEL = 100;

    public function handle(): int
    {
        $secret = (string) config('snare.secret');
        if ($secret === '') {
            $this->components->error('SNARE_SECRET is not set. Run `php artisan snare:install` first.');

            return self::FAILURE;
        }

        $count = filter_var($this->option('count'), FILTER_VALIDATE_INT, [
            'options' => ['min_range' => 1, 'max_range' => self::MAX_COUNT],
        ]);
        if ($count === false) {
            $this->components->error('--count must be a whole number from 1 to '.self::MAX_COUNT.'.');

            return self::FAILURE;
        }

        $label = trim((string) $this->option('label'));
        if (mb_strlen($label) > self::MAX_LABEL) {
            $this->components->error('--label can be at most '.self::MAX_LABEL.' characters.');

            return self::FAILURE;
        }

        // Resolved only now: FakeSite needs the secret, and without one the
        // container would throw before the friendly error above.
        $site = $this->laravel->make(FakeSite::class);

        $keys = [];
        for ($i = 0; $i < $count; $i++) {
            $keys[] = $site->apiKeyPrefix().$this->randomString(self::KEY_LENGTH);
        }

        try {
            // All or nothing: a key the user has seen but we did not store
            // would never be detected.
            DB::transaction(function () use ($keys, $label, $secret) {
                foreach ($keys as $key) {
                    SnareHoneytoken::create([
                        'label' => $label === '' ? null : $label,
                        'key_hash' => SnareHoneytoken::hashKey($secret, $key),
                    ]);
                }
            });
        } catch (Throwable $e) {
            $this->components->error('Could not store the keys, so none were made: '.$e->getMessage());
            $this->line('  Has the migration run? `php artisan snare:install` runs it.');

            return self::FAILURE;
        }

        $this->newLine();
        foreach ($keys as $key) {
            $this->line('  '.$key);
        }
        $this->newLine();

        $this->components->warn('These keys are shown only now. Only a hash is stored.');
        $this->line('  Place them where only an intruder would look, never in public pages or real config.');
        $this->line('  They are tied to SNARE_SECRET: if it changes, these keys are no longer recognised.');

        return self::SUCCESS;
    }

    /** Uniform random letters and digits from a CSPRNG (random_int has no modulo bias). */
    private function randomString(int $length): string
    {
        $alphabet = FakeSite::ALNUM;
        $max = strlen($alphabet) - 1;
        $out = '';
        for ($i = 0; $i < $length; $i++) {
            $out .= $alphabet[random_int(0, $max)];
        }

        return $out;
    }
}
