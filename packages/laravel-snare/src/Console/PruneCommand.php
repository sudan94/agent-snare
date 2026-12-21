<?php

namespace AgentSnare\LaravelSnare\Console;

use AgentSnare\LaravelSnare\Models\SnareEvent;
use Illuminate\Console\Command;
use Illuminate\Support\Carbon;

/**
 * php artisan snare:prune
 *
 * Deletes snare_events older than snare.retention_days (GDPR: they hold IPs
 * and user agents). The provider schedules this daily. snare_honeytokens is
 * not touched: it holds only hashes and labels, and deleting a planted key's
 * row would stop the key from being recognised.
 *
 * Rows are deleted in chunks of CHUNK ids, so the first run on a big table
 * does not hold one long lock or build one huge transaction. Selecting ids
 * first and deleting by id works the same on every database Laravel supports.
 */
class PruneCommand extends Command
{
    protected $signature = 'snare:prune';

    protected $description = 'Delete snare events older than snare.retention_days (GDPR)';

    public const MIN_DAYS = 1;

    public const MAX_DAYS = 3650;

    public const CHUNK = 1000;

    public function handle(): int
    {
        $days = self::retentionDays(config('snare.retention_days'));
        if ($days === null) {
            $this->components->error(sprintf(
                'snare.retention_days (SNARE_RETENTION_DAYS) must be a whole number from %d to %d. Nothing was deleted.',
                self::MIN_DAYS,
                self::MAX_DAYS,
            ));

            return self::FAILURE;
        }

        // Rows from exactly this moment are kept; only older ones go.
        $cutoff = Carbon::now()->subDays($days);
        $deleted = 0;

        do {
            $ids = SnareEvent::where('created_at', '<', $cutoff)
                ->orderBy('id')
                ->limit(self::CHUNK)
                ->pluck('id');

            if ($ids->isNotEmpty()) {
                $deleted += SnareEvent::whereIn('id', $ids)->delete();
            }
        } while ($ids->count() === self::CHUNK);

        $this->components->info("Deleted {$deleted} snare events older than {$days} days (before {$cutoff->toDateTimeString()}).");

        return self::SUCCESS;
    }

    /**
     * The configured value as days, or null if it is not a whole number in range.
     * Accepts ints and digit strings ("30" from .env); refuses "30.5", "", "abc".
     */
    public static function retentionDays(mixed $value): ?int
    {
        $days = filter_var($value, FILTER_VALIDATE_INT, [
            'options' => ['min_range' => self::MIN_DAYS, 'max_range' => self::MAX_DAYS],
        ]);

        return $days === false ? null : $days;
    }
}
