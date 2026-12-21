<?php

/*
|--------------------------------------------------------------------------
| laravel-snare
|--------------------------------------------------------------------------
|
| Decoys are fake files and pages that no real user ever needs. Anything
| that requests them is probing the app. Every hit is logged to the
| snare_events table.
|
| Decoys never read or touch the real app: no database, no files, no shell.
| Their content is generated from SNARE_SECRET and the path only.
|
*/

return [

    /*
    | Master switch. When false, no decoy routes are registered at all.
    */
    'enabled' => (bool) env('SNARE_ENABLED', true),

    /*
    | Seed for all generated decoy content. The same secret and path always
    | give the same content, so a decoy looks identical on every request.
    | `php artisan snare:install` writes a random value into .env.
    | Never reuse APP_KEY here: decoy content is derived from this value.
    */
    'secret' => env('SNARE_SECRET'),

    /*
    | GDPR: events hold IP addresses and user agents (personal data), so they
    | are deleted after this many days (1 to 3650). `php artisan snare:prune`
    | does it and the package schedules it daily, which only runs if your app
    | runs Laravel's scheduler (`php artisan schedule:run` every minute).
    | An invalid value deletes nothing and the command fails, so you notice.
    */
    'retention_days' => env('SNARE_RETENTION_DAYS', 30),

    /*
    | Full mode: also send every event to the snare-collector sidecar
    | (services/collector), signed with SNARE_SECRET. Empty url = lite mode:
    | events stay only in this app's snare_events table, which is always written.
    |
    | Sending never slows a request down: by default it runs after the
    | response is sent. With queue = true it is pushed onto the app's queue
    | instead; only use that when a queue worker is running.
    |
    | timeout (seconds) must stay well above the collector's own worst case
    | (about 1 s when its Redis is down), or events it did store would be
    | retried as duplicates.
    */
    'collector' => [
        'url' => env('SNARE_COLLECTOR_URL') ?: null,
        'timeout' => (float) env('SNARE_COLLECTOR_TIMEOUT', 3),
        'queue' => (bool) env('SNARE_COLLECTOR_QUEUE', false),
    ],

    /*
    | Honeytokens: fake API keys. Every key of this install starts with the
    | same prefix, which is how requests using one are recognised. null means
    | derived from APP_NAME: "Harbor Parts Co." gives "hpc_live_". A custom
    | prefix may use letters, digits and "_" and must end in "_".
    */
    'honeytokens' => [
        'prefix' => env('SNARE_KEY_PREFIX'),
    ],

    /*
    | Detection: a global middleware that watches every request for our bait
    | coming back (the decoys' API key, planted keys, canaries, the fake
    | domain) and logs honeytoken_used / canary_reflected. It runs no database
    | query on the request path; events are written after the response.
    */
    'detection' => [
        'enabled' => (bool) env('SNARE_DETECTION', true),
    ],

    /*
    | Lite-mode session score, shown by `php artisan snare:sessions`. Each
    | rule counts once per session, except decoys (once per distinct decoy).
    | A reflected canary also counts for the session that received it.
    | robots.txt fetches score nothing. The total is capped.
    */
    'scoring' => [
        'weights' => [
            'decoy' => 10,
            'login_attempt' => 15,
            'canary_reflected' => 30,
            'honeytoken_used' => 40,
        ],
        'cap' => 100,
    ],

    /*
    | robots.txt, served by Laravel. It lists every decoy path under Disallow
    | (so well-behaved crawlers never touch them) plus one path containing the
    | visitor's canary. Fetches are logged as robots_fetch.
    |
    | Your web server must pass /robots.txt to Laravel instead of serving
    | public/robots.txt (see `php artisan snare:install`). Put the rules from
    | that file into 'extra': they are added below ours, line by line. A group
    | for one crawler (User-agent: Googlebot) replaces the '*' group for that
    | crawler, so repeat our Disallow lines there if you add one.
    |
    | Skipped automatically if the app has its own /robots.txt route.
    */
    'robots' => [
        'enabled' => true,
        'extra' => [
            // 'User-agent: *',
            // 'Disallow: /private/',
        ],
    ],

    /*
    | Full mode only: the tarpit the collector serves (endless slow listings).
    | Your web server sends these prefixes to the collector instead of Laravel.
    | When snare.collector.url is set they are added to robots.txt under
    | Disallow, so well-behaved crawlers stay out. In lite mode nothing serves
    | them, so they are left out of robots.txt.
    |
    | Must match the collector's prefixes. Each entry must start with "/".
    */
    'tarpit' => [
        'paths' => ['/backup/', '/old-admin/', '/api/v0/'],
    ],

    /*
    | The decoys. Each one can be switched off or moved to another path.
    | A decoy is skipped automatically if the app already has a real route
    | on the same path; `php artisan snare:check` reports such skips.
    |
    | If you published this file, a decoy added in a later package version
    | is missing from your copy and therefore stays off until you add it.
    */
    'decoys' => [

        'env_file' => [
            'enabled' => true,
            'path' => '/.env',
        ],

        'sql_dump' => [
            'enabled' => true,
            'path' => '/backup.sql',
        ],

        'config_backup' => [
            'enabled' => true,
            'path' => '/config.php.bak',
        ],

        'admin_login' => [
            'enabled' => true,
            'path' => '/admin/login',
        ],

    ],

];
