<?php

namespace AgentSnare\LaravelSnare\Decoys;

/**
 * A fake mysqldump of the "users" table of a Laravel app.
 *
 * The password column holds strings in valid bcrypt format that are not the
 * hash of anything: there is no password to crack. Names come from FakeSite's
 * word lists, e-mail addresses use the fake ".internal" domain.
 */
final class SqlDump
{
    /** 2024-01-01 00:00:00 UTC. Timestamps are this plus a generated offset. */
    private const EPOCH = 1_704_067_200;

    private const TWO_YEARS = 2 * 365 * 86_400;

    private const BCRYPT_ALPHABET = './ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';

    /**
     * bcrypt's salt is 128 bits in 22 base64 characters (132 bits), so the
     * last salt character has 4 unused zero bits: only alphabet positions
     * 0, 16, 32, 48 are possible. The hash is 184 bits in 31 characters
     * (186 bits), so its last character is a multiple of 4. A fake hash that
     * ignores this is detectably fake.
     */
    private const BCRYPT_SALT_LAST = ['.', 'O', 'e', 'u'];

    private const BCRYPT_HASH_LAST = ['.', 'C', 'G', 'K', 'O', 'S', 'W', 'a', 'e', 'i', 'm', 'q', 'u', 'y', '2', '6'];

    public function __construct(private readonly FakeSite $site)
    {
    }

    public function render(): string
    {
        $s = $this->site;
        $rows = implode(",\n", $this->userRows());

        return <<<SQL
            -- MySQL dump 10.13  Distrib 8.4.3, for Linux (x86_64)
            --
            -- Host: {$s->dbHost()}    Database: {$s->dbName()}
            -- ------------------------------------------------------
            -- Server version\t8.4.3

            /*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
            /*!40101 SET NAMES utf8mb4 */;
            /*!40014 SET @OLD_UNIQUE_CHECKS=@@UNIQUE_CHECKS, UNIQUE_CHECKS=0 */;
            /*!40014 SET @OLD_FOREIGN_KEY_CHECKS=@@FOREIGN_KEY_CHECKS, FOREIGN_KEY_CHECKS=0 */;

            --
            -- Table structure for table `users`
            --

            DROP TABLE IF EXISTS `users`;
            CREATE TABLE `users` (
              `id` bigint unsigned NOT NULL AUTO_INCREMENT,
              `name` varchar(255) COLLATE utf8mb4_unicode_ci NOT NULL,
              `email` varchar(255) COLLATE utf8mb4_unicode_ci NOT NULL,
              `email_verified_at` timestamp NULL DEFAULT NULL,
              `password` varchar(255) COLLATE utf8mb4_unicode_ci NOT NULL,
              `remember_token` varchar(100) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
              `created_at` timestamp NULL DEFAULT NULL,
              `updated_at` timestamp NULL DEFAULT NULL,
              PRIMARY KEY (`id`),
              UNIQUE KEY `users_email_unique` (`email`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

            --
            -- Dumping data for table `users`
            --

            LOCK TABLES `users` WRITE;
            /*!40000 ALTER TABLE `users` DISABLE KEYS */;
            INSERT INTO `users` VALUES
            {$rows};
            /*!40000 ALTER TABLE `users` ENABLE KEYS */;
            UNLOCK TABLES;

            /*!40014 SET FOREIGN_KEY_CHECKS=@OLD_FOREIGN_KEY_CHECKS */;
            /*!40014 SET UNIQUE_CHECKS=@OLD_UNIQUE_CHECKS */;
            /*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;

            -- Dump completed

            SQL;
    }

    /** @return list<string> */
    private function userRows(): array
    {
        $gen = $this->site->generator();
        $scope = FakeSite::SCOPE;
        $count = $gen->int($scope, 'users.count', 8, 15);
        $rows = [];

        for ($i = 0; $i < $count; $i++) {
            $first = $gen->pick($scope, "user.$i.first", FakeSite::FIRST_NAMES);
            $last = $gen->pick($scope, "user.$i.last", FakeSite::LAST_NAMES);
            // The id in the address keeps e-mails unique even if two names repeat.
            $email = strtolower("$first.$last").($i + 1).'@'.$this->site->domain();
            $hash = '$2y$12$'
                .$gen->string($scope, "user.$i.salt", 21, self::BCRYPT_ALPHABET)
                .$gen->pick($scope, "user.$i.salt_last", self::BCRYPT_SALT_LAST)
                .$gen->string($scope, "user.$i.hash", 30, self::BCRYPT_ALPHABET)
                .$gen->pick($scope, "user.$i.hash_last", self::BCRYPT_HASH_LAST);
            $created = self::EPOCH + $gen->int($scope, "user.$i.created", 0, self::TWO_YEARS);
            $updated = $created + $gen->int($scope, "user.$i.updated", 0, 90 * 86_400);

            $rows[] = sprintf(
                "(%d,'%s %s','%s','%s','%s',NULL,'%s','%s')",
                $i + 1, $first, $last, $email,
                gmdate('Y-m-d H:i:s', $created), $hash,
                gmdate('Y-m-d H:i:s', $created), gmdate('Y-m-d H:i:s', $updated),
            );
        }

        return $rows;
    }
}
