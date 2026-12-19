<?php

namespace AgentSnare\LaravelSnare\Console;

use AgentSnare\LaravelSnare\Models\SnareEvent;
use AgentSnare\LaravelSnare\Scoring\LiteScore;
use Illuminate\Console\Command;
use Illuminate\Support\Collection;
use Throwable;

/**
 * php artisan snare:sessions [--days=7] [--all] [--limit=20]
 * php artisan snare:sessions --session=5cb778ad
 *
 * Lists visitors (sessions = IP + user agent) that touched our bait, with
 * the lite score, or shows one session's timeline. Read-only.
 *
 * Events are sorted by created_at, not id: rows are written after each
 * response, so a later request on another PHP worker can get a lower id.
 */
class SessionsCommand extends Command
{
    protected $signature = 'snare:sessions
        {--days=7 : Only events from the last N days}
        {--all : Also list sessions that score 0 (e.g. crawlers that only fetched robots.txt)}
        {--limit=20 : At most this many sessions, highest score first}
        {--session= : Show the timeline of one session (its key, or the first 6+ characters)}';

    protected $description = 'List sessions that touched snare bait, with a lite-mode score';

    private const SHORT = 12;

    public function handle(): int
    {
        $days = filter_var($this->option('days'), FILTER_VALIDATE_INT, ['options' => ['min_range' => 1]]);
        $limit = filter_var($this->option('limit'), FILTER_VALIDATE_INT, ['options' => ['min_range' => 1]]);
        if ($days === false || $limit === false) {
            $this->components->error('--days and --limit must be whole numbers of 1 or more.');

            return self::FAILURE;
        }

        try {
            $events = SnareEvent::where('created_at', '>=', now()->subDays($days))
                ->orderBy('created_at')
                ->orderBy('id')
                ->get();
        } catch (Throwable $e) {
            $this->components->error('Could not read snare_events: '.$e->getMessage());
            $this->line('  Has the migration run? `php artisan snare:install` runs it.');

            return self::FAILURE;
        }

        $scorer = new LiteScore(
            (array) config('snare.scoring.weights', []),
            (int) config('snare.scoring.cap', LiteScore::DEFAULT_CAP),
        );

        $session = $this->option('session');

        return $session !== null
            ? $this->timeline($events, $scorer, (string) $session, $days)
            : $this->list($events, $scorer, $days, $limit);
    }

    /** @param Collection<int, SnareEvent> $events */
    private function list(Collection $events, LiteScore $scorer, int $days, int $limit): int
    {
        $rows = [];

        foreach ($events->whereNotNull('session_key')->groupBy('session_key') as $key => $own) {
            $related = $own->concat($this->reflectionsFrom($events, $key));
            ['score' => $score, 'reasons' => $reasons] = $scorer->score($key, $related);

            if ($score === 0 && ! $this->option('all')) {
                continue;
            }

            $last = $own->last();
            $rows[] = [
                'score' => $score,
                'last' => $last->created_at,
                'row' => [
                    substr($key, 0, self::SHORT),
                    $score,
                    $own->first()->created_at->format('Y-m-d H:i:s'),
                    $last->created_at->format('Y-m-d H:i:s'),
                    (string) $last->ip,
                    mb_strimwidth((string) $last->user_agent, 0, 40, '…'),
                    $own->countBy('type')->map(fn ($n, $type) => "{$type} {$n}")->implode(', '),
                    implode(', ', $reasons) ?: '-',
                    $this->linked($events, $key, $own) ?: '-',
                ],
            ];
        }

        if ($rows === []) {
            $this->components->info("No session touched any bait in the last {$days} days.");

            return self::SUCCESS;
        }

        usort($rows, fn ($a, $b) => [$b['score'], $b['last']] <=> [$a['score'], $a['last']]);
        $shown = array_slice($rows, 0, $limit);

        $this->table(
            ['Session', 'Score', 'First seen', 'Last seen', 'IP', 'User agent', 'Events', 'Why', 'Linked'],
            array_column($shown, 'row'),
        );
        $this->line('  Sessions = IP + user agent. Details: php artisan snare:sessions --session=<key>'
            .(count($rows) > $limit ? '  ('.(count($rows) - $limit).' more, raise --limit)' : ''));

        return self::SUCCESS;
    }

    /** @param Collection<int, SnareEvent> $events */
    private function timeline(Collection $events, LiteScore $scorer, string $prefix, int $days): int
    {
        if (strlen($prefix) < 6) {
            $this->components->error('--session needs at least the first 6 characters of a session key.');

            return self::FAILURE;
        }

        $keys = $events->pluck('session_key')->filter(fn ($k) => $k !== null && str_starts_with($k, $prefix))->unique()->values();
        if ($keys->count() !== 1) {
            $this->components->error($keys->isEmpty()
                ? "No session starting with {$prefix} in the last {$days} days."
                : "{$prefix} matches {$keys->count()} sessions; use more characters.");

            return self::FAILURE;
        }

        $key = $keys->first();
        $own = $events->where('session_key', $key);
        $related = $own->concat($this->reflectionsFrom($events, $key))->sortBy([['created_at', 'asc'], ['id', 'asc']]);
        ['score' => $score, 'reasons' => $reasons] = $scorer->score($key, $related);

        $last = $own->last();
        $this->line("Session {$key}");
        $this->line("  IP {$last->ip}, user agent: {$last->user_agent}");
        $this->line("  Score {$score}".($reasons === [] ? '' : ': '.implode(', ', $reasons)));
        $this->newLine();

        $this->table(['Time', 'Type', 'Decoy', 'Request', 'Status', 'Detail'], $related->map(fn (SnareEvent $e) => [
            $e->created_at->format('Y-m-d H:i:s'),
            $e->type,
            $e->decoy ?? '-',
            mb_strimwidth("{$e->method} {$e->path}", 0, 60, '…'),
            $e->status,
            trim(($e->detail ?? '').($e->session_key !== $key ? ' (sent by session '.substr($e->session_key, 0, self::SHORT).')' : '')) ?: '-',
        ])->values()->all());

        return self::SUCCESS;
    }

    /**
     * Reflections sent by other sessions of a canary that $key received.
     *
     * @param  Collection<int, SnareEvent>  $events
     * @return Collection<int, SnareEvent>
     */
    private function reflectionsFrom(Collection $events, string $key): Collection
    {
        return $events->filter(fn (SnareEvent $e) => $e->type === SnareEvent::TYPE_CANARY_REFLECTED
            && $e->origin_session_key === $key
            && $e->session_key !== $key);
    }

    /**
     * Other sessions tied to this one by a canary: those that sent back a
     * canary it received, and those whose canary it sent back.
     *
     * @param  Collection<int, SnareEvent>  $events
     * @param  Collection<int, SnareEvent>  $own
     */
    private function linked(Collection $events, string $key, Collection $own): string
    {
        $senders = $this->reflectionsFrom($events, $key)->pluck('session_key');
        $origins = $own->where('type', SnareEvent::TYPE_CANARY_REFLECTED)
            ->pluck('origin_session_key')
            ->filter(fn ($k) => $k !== null && $k !== $key);

        return $senders->concat($origins)->unique()->map(fn ($k) => substr($k, 0, self::SHORT))->implode(', ');
    }
}
