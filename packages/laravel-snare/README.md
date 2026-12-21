# laravel-snare

[![Latest version](https://img.shields.io/packagist/v/sudan94/laravel-snare.svg)](https://packagist.org/packages/sudan94/laravel-snare)
[![Tests](https://github.com/sudan94/agent-snare/actions/workflows/tests.yml/badge.svg)](https://github.com/sudan94/agent-snare/actions/workflows/tests.yml)
[![License](https://img.shields.io/packagist/l/sudan94/laravel-snare.svg)](LICENSE)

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
Decoys answer instantly and events are written after the response, so real requests are not slowed down.

## Requirements

- PHP 8.3+ and Laravel 12 or 13 (tested on PHP 8.3 to 8.6; Laravel 12 itself does not run on PHP 8.6, use Laravel 13 there)
- A web server that lets the decoy paths reach Laravel (see [nginx](#nginx))

## Installation

```bash
composer require sudan94/laravel-snare
php artisan snare:install
```

`snare:install` writes a random `SNARE_SECRET` to `.env`, publishes `config/snare.php`, runs the
package's migration (the `snare_events` and `snare_honeytokens` tables) and prints the nginx
snippet below. The service provider is auto-discovered.

Then check that the decoys really reach Laravel through your web server:

```bash
php artisan snare:check
```

```
+---------------+-----------------+--------+----------------------------------------------+
| Decoy         | Path            | Result | Detail                                       |
+---------------+-----------------+--------+----------------------------------------------+
| env_file      | /.env           | served | HTTP 200, content matches                    |
| sql_dump      | /backup.sql     | served | HTTP 200, content matches                    |
| config_backup | /config.php.bak | served | HTTP 200, content matches                    |
| admin_login   | /admin/login    | served | HTTP 200, content matches                    |
| robots        | /robots.txt     | served | HTTP 200, lists the decoys and a canary path |
+---------------+-----------------+--------+----------------------------------------------+
```

### nginx

Many nginx setups (Laravel Forge's default too) deny every path that starts with a dot, and serve
`public/robots.txt` directly. Add these lines to your `server` block, **above** the dotfile rule,
and reload nginx:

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
`public/robots.txt`, move its rules into the config (see [robots.txt](#robotstxt)) and delete the file.
Apache with Laravel's default `public/.htaccess` needs no change for dotfiles.

### Scheduler (data retention)

Events hold IP addresses and user agents, which are personal data. `snare:prune` deletes events
older than `SNARE_RETENTION_DAYS` (default 30, allowed 1 to 3650). The package schedules it daily
by itself; you only need Laravel's scheduler running, as for any scheduled task:

```cron
* * * * * cd /path-to-your-app && php artisan schedule:run >> /dev/null 2>&1
```

## Usage

### See who touched the bait

```bash
php artisan snare:sessions                    # visitors of the last 7 days, highest score first
php artisan snare:sessions --days=30 --all    # also visitors that scored 0 (e.g. crawlers)
php artisan snare:sessions --session=5cb778ad # one visitor's timeline
```

A visitor (session) is an IP + user agent pair, stored as a keyed hash. The score counts decoys
touched, login attempts on the fake admin, canaries reflected and honeytokens used.

### Get notified

Every event is an Eloquent model, `AgentSnare\LaravelSnare\Models\SnareEvent`, so you can react
to new ones with a normal model event, for example in `AppServiceProvider::boot()`:

```php
use AgentSnare\LaravelSnare\Models\SnareEvent;
use App\Notifications\SnareAlert;
use Illuminate\Support\Facades\Notification;

SnareEvent::created(function (SnareEvent $event) {
    // Someone used a key they could only have found in the bait, or acted on a canary.
    if (in_array($event->type, [SnareEvent::TYPE_HONEYTOKEN_USED, SnareEvent::TYPE_CANARY_REFLECTED], true)) {
        Notification::route('mail', 'security@example.com')->notify(new SnareAlert($event));
    }
});
```

The hook runs after the visitor already has the response. Make the notification `ShouldQueue` if
it talks to a slow service. If the hook throws, the event row is already saved and the error goes
to your log, never to the visitor.

Event types:

| `type` | Meaning |
|---|---|
| `decoy_hit` | A decoy was requested (`decoy` says which: `env_file`, `sql_dump`, `config_backup`, `admin_login`) |
| `login_attempt` | Someone submitted the fake admin login (the password is stored only as a keyed hash) |
| `robots_fetch` | robots.txt was fetched. Every crawler does this; it scores nothing |
| `honeytoken_used` | One of your fake API keys was sent in a request (`detail` says which and where) |
| `canary_reflected` | A canary from the bait came back in a later request (`origin_session_key` = who received it) |

### Query events

```php
use AgentSnare\LaravelSnare\Models\SnareEvent;

$today = SnareEvent::query()
    ->where('type', SnareEvent::TYPE_DECOY_HIT)
    ->where('created_at', '>=', now()->subDay())
    ->latest('created_at')
    ->get(['type', 'decoy', 'path', 'ip', 'created_at']);
```

### Plant honeytokens

```bash
php artisan snare:plant --label="old wiki page" --count=2
```

This prints fake API keys (with your install's prefix, for example `hpc_live_…`) once and stores
only a hash. Put them where only an intruder would look: an old wiki page, a forgotten test repo, a
comment in an internal tool. Never in public pages or real config. When a request sends one in an
`Authorization` or `X-Api-Key` header, a `honeytoken_used` event names the label. The keys depend
on `SNARE_SECRET`: if you change the secret, plant new ones.

## Configuration

```bash
php artisan vendor:publish --tag=snare-config    # snare:install already did this
```

| `.env` | Default | Meaning |
|---|---|---|
| `SNARE_ENABLED` | `true` | Master switch: `false` registers no decoy routes and no detection |
| `SNARE_SECRET` | set by `snare:install` | Seed for all decoy content and keys. Never reuse `APP_KEY` |
| `SNARE_KEY_PREFIX` | from `APP_NAME` | Honeytoken prefix, e.g. `hpc_live_` for "Harbor Parts Co." |
| `SNARE_DETECTION` | `true` | The global middleware that spots keys and canaries coming back |
| `SNARE_RETENTION_DAYS` | `30` | Events older than this are deleted by `snare:prune` |
| `SNARE_COLLECTOR_URL` | empty | Set = full mode (events are also sent, signed, to the collector) |
| `SNARE_COLLECTOR_QUEUE` | `false` | `true` = send events to the collector through your queue (needs a worker) |

### Move or switch off a decoy

In `config/snare.php`:

```php
'decoys' => [
    'env_file'      => ['enabled' => true,  'path' => '/.env'],
    'sql_dump'      => ['enabled' => true,  'path' => '/db-backup-2024.sql'],  // moved
    'config_backup' => ['enabled' => false, 'path' => '/config.php.bak'],     // off
    'admin_login'   => ['enabled' => true,  'path' => '/admin/login'],
],
```

A decoy steps aside automatically if your app has a real route on the same path, and
`snare:check` reports it as skipped. If you move a dotfile decoy, run `snare:install` again for the
matching nginx lines.

### robots.txt

The package serves `/robots.txt` and lists every decoy under `Disallow`. Your own rules go into
`robots.extra`, line by line:

```php
'robots' => [
    'enabled' => true,
    'extra' => [
        'User-agent: *',
        'Disallow: /private/',
        'Sitemap: https://example.com/sitemap.xml',
    ],
],
```

If your app already defines a `/robots.txt` route, the package leaves it alone.

### Score weights

```php
'scoring' => [
    'weights' => [
        'decoy' => 10,            // per distinct decoy
        'login_attempt' => 15,
        'canary_reflected' => 30,
        'honeytoken_used' => 40,
    ],
    'cap' => 100,
],
```

## Testing your app

The decoys and the detection middleware are not needed in your own test suite. Switch them off in
`phpunit.xml`:

```xml
<env name="SNARE_ENABLED" value="false"/>
```

## Full mode

Set `SNARE_COLLECTOR_URL` (for example `http://snare-collector:8000`) and run the
[snare-collector](https://github.com/sudan94/agent-snare#full-mode-the-collector) image
`ghcr.io/sudan94/snare-collector` next to your app. Every event is then also sent, HMAC-signed, to
the collector, which adds the tarpit, a weighted score per visit and a Grafana dashboard. Removing
the variable falls back to lite mode without errors.

## Commands

| Command | What it does |
|---|---|
| `snare:install [--force]` | Secret, config, migration; prints the nginx snippet |
| `snare:check [--url=]` | Requests every decoy over HTTP; reports served, blocked or skipped |
| `snare:plant [--label=] [--count=1]` | Makes fake API keys to plant. Shown once, stored hashed |
| `snare:sessions [--days=7] [--all] [--limit=20] [--session=]` | Visitors that touched bait, with the lite-mode score; one visitor's timeline |
| `snare:prune` | Deletes events older than the retention period (scheduled daily) |

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## Contributing

This repository is a read-only copy of `packages/laravel-snare` from
[sudan94/agent-snare](https://github.com/sudan94/agent-snare), where the collector, the attack lab
and the measured results live too. Please open issues and pull requests there.

## Security

Please report vulnerabilities privately, see the
[security policy](https://github.com/sudan94/agent-snare/security/policy).

## License

MIT, see [LICENSE](LICENSE).
