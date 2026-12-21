# laravel-snare

Deception for Laravel apps against AI-driven attacks. AI attack agents grab anything that looks
like credentials, configs or backups. This package plants fake but believable bait, notices when
something touches it or uses what it found, and scores each visitor on how agent-like it behaves.

- **Decoys:** `/.env`, `/backup.sql`, `/config.php.bak` and a fake `/admin/login`, served by routes.
  Nothing is written to disk, and no decoy touches your database, files or shell.
- **Honeytokens:** fake API keys with a prefix unique to your install. Any request that uses one is logged.
- **Reflection canaries:** per-visitor strings hidden in the bait. When one comes back in a later request,
  that visitor read the bait and acted on it.
- **robots.txt:** every decoy is listed under `Disallow`, so well-behaved crawlers never touch them.
- **Lite mode** (this package alone): events in your app's database, a rule-based score, Artisan commands.
  **Full mode** adds a tarpit, a stronger score and a Grafana dashboard through the optional
  [snare-collector](https://github.com/sudan94/agent-snare#full-mode-the-collector).

Passive only: nothing it sends tells a visitor's software to run anything or contact anyone.

## Requirements

PHP 8.3+, Laravel 12 or 13 (tested on PHP 8.3 to 8.6; Laravel 12 itself does not run on PHP 8.6, use Laravel 13 there).
Your web server must let the decoy paths reach Laravel (see nginx below).

## Install

```bash
composer require sudan94/laravel-snare
php artisan snare:install    # writes SNARE_SECRET to .env, runs the migration, prints the nginx snippet
php artisan snare:check      # requests each decoy over HTTP and reports which ones are blocked
```

The service provider is auto-discovered.

### nginx

Many nginx setups (Laravel Forge's default too) deny every path that starts with a dot, and serve
`public/robots.txt` directly. `snare:install` prints the lines you need; put them **above** the
dotfile rule:

```nginx
# laravel-snare: let decoy dotfiles and robots.txt reach Laravel
location = /.env {
    rewrite ^ /index.php last;
}
location = /robots.txt {
    rewrite ^ /index.php last;
}
```

Exact-match locations win over regex ones, so your real dotfiles stay denied. If you have your own
`public/robots.txt`, move its rules into `snare.robots.extra` in the config.

### Retention (GDPR)

Events hold IP addresses and user agents. `snare:prune` deletes events older than
`SNARE_RETENTION_DAYS` (default 30, allowed 1 to 3650). The package schedules it daily, which only
runs if your app runs Laravel's scheduler:

```cron
* * * * * cd /path-to-your-app && php artisan schedule:run >> /dev/null 2>&1
```

## Commands

| Command | What it does |
|---|---|
| `snare:install [--force]` | Secret, config, migration; prints the nginx snippet |
| `snare:check [--url=]` | Requests every decoy over HTTP; reports served, blocked or skipped |
| `snare:plant [--label=] [--count=1]` | Makes fake API keys to plant (a wiki page, a test repo). Shown once, stored hashed |
| `snare:sessions [--days=7] [--all] [--limit=20] [--session=]` | Visitors that touched bait, with the lite-mode score; one visitor's timeline |
| `snare:prune` | Deletes events older than the retention period (scheduled daily) |

## Configuration

`php artisan vendor:publish --tag=snare-config` gives you `config/snare.php`.

| `.env` | Default | Meaning |
|---|---|---|
| `SNARE_ENABLED` | `true` | Master switch: `false` registers no decoy routes and no detection |
| `SNARE_SECRET` | set by `snare:install` | Seed for all decoy content and keys. Never reuse `APP_KEY` |
| `SNARE_KEY_PREFIX` | from `APP_NAME` | Honeytoken prefix, e.g. `hpc_live_` for "Harbor Parts Co." |
| `SNARE_DETECTION` | `true` | The global middleware that spots keys and canaries coming back |
| `SNARE_RETENTION_DAYS` | `30` | Events older than this are deleted by `snare:prune` |
| `SNARE_COLLECTOR_URL` | empty | Set = full mode (events are also sent, signed, to the collector) |
| `SNARE_COLLECTOR_QUEUE` | `false` | `true` = send events through your queue (needs a worker); otherwise after the response |

In the config file you can switch each decoy off or move it, change the score weights and add your
own `robots.txt` lines. A decoy steps aside automatically if your app has a real route on the same path.
Decoys answer instantly and events are written after the response, so real requests are not slowed down.

## More

Full documentation, the full-mode collector, the attack lab and measured results:
[github.com/sudan94/agent-snare](https://github.com/sudan94/agent-snare). This repository is a
read-only copy of `packages/laravel-snare` from there: please open issues and pull requests in
agent-snare. Security reports: see [SECURITY.md](https://github.com/sudan94/agent-snare/security/policy).

## License

MIT, see [LICENSE](LICENSE).
