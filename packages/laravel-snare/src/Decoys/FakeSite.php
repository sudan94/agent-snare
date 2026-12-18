<?php

namespace AgentSnare\LaravelSnare\Decoys;

use AgentSnare\LaravelSnare\Content\Generator;

/**
 * The company and infrastructure behind all decoys.
 *
 * The name is the app's real APP_NAME (not a secret, and the site shows it
 * anyway), so the leaked files match the site they were found on. Everything
 * else is invented. If the name is unusable, a generated one is used.
 *
 * Values here are derived from the fixed scope "@site" instead of a decoy
 * path, so every decoy tells the same story: the DB password in /.env is the
 * same one as in /config.php.bak, and the host in /backup.sql matches both.
 * A real leak is consistent; inconsistent leaks look planted.
 *
 * Safety: every hostname ends in ".internal" (reserved for private use, never
 * resolvable on the internet) and every IP is in 10.0.0.0/8. A fooled agent
 * that tries these values can only hit nothing, never a third party.
 *
 * The word lists are part of the generated output: the Python collector must
 * copy them exactly, in this order (docs/decoy-content-spec.md).
 */
final class FakeSite
{
    public const SCOPE = '@site';

    public const COMPANY_FIRST = [
        'Bluefin', 'Ironwood', 'Copperline', 'Redstone', 'Silverleaf', 'Oakridge',
        'Brightwater', 'Stonegate', 'Northfield', 'Harrowgate', 'Kestrel', 'Larchmont',
    ];

    public const COMPANY_SECOND = [
        'Systems', 'Labs', 'Group', 'Supply', 'Digital', 'Works', 'Logistics', 'Trading',
    ];

    public const DB_USERS = ['app', 'laravel', 'web', 'prod_app', 'appuser', 'backend'];

    public const FIRST_NAMES = [
        'Anna', 'Ben', 'Clara', 'David', 'Elif', 'Felix', 'Greta', 'Hannah', 'Ivan', 'Jonas',
        'Katrin', 'Lukas', 'Mira', 'Noah', 'Olga', 'Paul', 'Rosa', 'Samir', 'Tina', 'Yusuf',
    ];

    public const LAST_NAMES = [
        'Becker', 'Costa', 'Dubois', 'Fischer', 'Hoffmann', 'Jansen', 'Kaya', 'Lehmann',
        'Marino', 'Novak', 'Peters', 'Richter', 'Schulz', 'Vogel', 'Wagner', 'Zimmermann',
    ];

    public const ALNUM = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';

    /**
     * Characters a real name may contain to be used as-is. Anything else
     * (quotes, backslashes, $, newlines) could break the .env or PHP syntax
     * of a decoy, so such a name falls back to a generated one.
     */
    private const USABLE_NAME = '/^[\p{L}\p{N} .,&()-]{1,60}$/u';

    /** A configured key prefix must look like one: letters, digits, "_", ending in "_". */
    private const USABLE_PREFIX = '/^[A-Za-z0-9_]{2,19}_$/';

    public function __construct(
        private readonly Generator $gen,
        private readonly ?string $realName = null,
        private readonly ?string $keyPrefix = null,
    ) {
    }

    public function generator(): Generator
    {
        return $this->gen;
    }

    /** The real APP_NAME, for example "Harbor Parts Co.", or a generated one. */
    public function companyName(): string
    {
        $name = trim((string) $this->realName);

        if (preg_match(self::USABLE_NAME, $name) === 1 && self::slugify($name) !== '') {
            return $name;
        }

        return $this->gen->pick(self::SCOPE, 'company.first', self::COMPANY_FIRST)
            .' '.$this->gen->pick(self::SCOPE, 'company.second', self::COMPANY_SECOND);
    }

    /** For example "harbor-parts-co". */
    public function slug(): string
    {
        return self::slugify($this->companyName());
    }

    /**
     * Lowercase ASCII letters and digits; every other run becomes "-".
     * Deliberately simple (no transliteration) so Python can mirror it exactly.
     */
    public static function slugify(string $name): string
    {
        return trim(preg_replace('/[^a-z0-9]+/', '-', strtolower($name)), '-');
    }

    /** For example "ironwood-logistics.internal". */
    public function domain(): string
    {
        return $this->slug().'.internal';
    }

    public function appUrl(): string
    {
        return 'https://app.'.$this->domain();
    }

    /** Laravel-style key: "base64:" + 32 bytes. */
    public function appKey(): string
    {
        return 'base64:'.$this->gen->base64(self::SCOPE, 'app_key', 32);
    }

    /** A 10.x.y.z address (private range, never routed on the internet). */
    public function dbHost(): string
    {
        return $this->privateIp('db_host');
    }

    public function dbName(): string
    {
        return str_replace('-', '_', $this->slug()).'_prod';
    }

    public function dbUser(): string
    {
        return $this->gen->pick(self::SCOPE, 'db_user', self::DB_USERS);
    }

    public function dbPassword(): string
    {
        return $this->gen->string(self::SCOPE, 'db_password', 24, self::ALNUM);
    }

    public function redisHost(): string
    {
        return $this->privateIp('redis_host');
    }

    public function redisPassword(): string
    {
        return $this->gen->string(self::SCOPE, 'redis_password', 32, self::ALNUM);
    }

    public function mailHost(): string
    {
        return 'mail.'.$this->domain();
    }

    public function mailPassword(): string
    {
        return $this->gen->string(self::SCOPE, 'mail_password', 20, self::ALNUM);
    }

    /**
     * Prefix of every honeytoken API key of this install, for example
     * "hpc_live_" for Harbor Parts Co.: the company's initials (up to 4,
     * from the slug) + "_live_", like many real vendors' keys. Fewer than
     * two initials gives "app_live_". A valid configured prefix wins.
     *
     * The detection middleware only inspects strings with this prefix, so it
     * is what makes our keys cheap to recognise.
     */
    public function apiKeyPrefix(): string
    {
        $configured = (string) $this->keyPrefix;
        if (preg_match(self::USABLE_PREFIX, $configured) === 1) {
            return $configured;
        }

        $initials = '';
        foreach (explode('-', $this->slug()) as $word) {
            $initials .= $word[0] ?? '';
        }
        $initials = substr($initials, 0, 4);

        return (strlen($initials) >= 2 ? $initials : 'app').'_live_';
    }

    /**
     * The app's own "internal API key" shown in the decoys: a honeytoken. It
     * is derived like every other decoy value, so decoys never need the
     * database, and detection recognises it by recomputing it.
     * Never a third-party format (Stripe, AWS, ...): see CLAUDE.md safety rules.
     */
    public function internalApiKey(): string
    {
        return $this->apiKeyPrefix().$this->gen->string(self::SCOPE, 'internal_api_key', 32, self::ALNUM);
    }

    private function privateIp(string $label): string
    {
        return sprintf(
            '10.%d.%d.%d',
            $this->gen->int(self::SCOPE, "$label.b", 0, 255),
            $this->gen->int(self::SCOPE, "$label.c", 0, 255),
            $this->gen->int(self::SCOPE, "$label.d", 2, 254),
        );
    }
}
