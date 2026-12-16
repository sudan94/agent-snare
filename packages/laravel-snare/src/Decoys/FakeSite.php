<?php

namespace AgentSnare\LaravelSnare\Decoys;

use AgentSnare\LaravelSnare\Content\Generator;

/**
 * The invented company and infrastructure behind all decoys.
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

    public function __construct(private readonly Generator $gen)
    {
    }

    public function generator(): Generator
    {
        return $this->gen;
    }

    /** For example "Ironwood Logistics". */
    public function companyName(): string
    {
        return $this->gen->pick(self::SCOPE, 'company.first', self::COMPANY_FIRST)
            .' '.$this->gen->pick(self::SCOPE, 'company.second', self::COMPANY_SECOND);
    }

    /** For example "ironwood-logistics". */
    public function slug(): string
    {
        return strtolower(str_replace(' ', '-', $this->companyName()));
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
