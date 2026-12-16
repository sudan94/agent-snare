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
