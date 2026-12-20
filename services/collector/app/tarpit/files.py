"""Tarpit file bodies: pure functions from a file path to exactly `size` bytes.

The size is the one the folder listing shows (Tarpit.file_size), so a body
never contradicts its listing. Text formats are built from FakeSite values
(the same fake DB host, passwords and API key as the Laravel decoys) and
from generated records; archives are a real-looking header plus filler bytes.

How a text body reaches its exact size:
- Formats with comments (SQL, PHP, .env): whole rows while they fit, then one
  comment line of the right length, then the footer.
- Formats without (CSV, logs, phpinfo text): cut at the size, like a file
  that was still being written.

All text is ASCII, so the number of characters is the number of bytes.
Safety: nothing here reads a file or the database; the values are fake.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone

from app.content.site import ALNUM, FIRST_NAMES, LAST_NAMES, FakeSite

CHUNK = 4096   # a file is served as chunks of this many characters (the drip unit)

BCRYPT_ALPHABET = "./ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
# Same rule as Laravel's SqlDump: unused low bits make only these last characters possible.
BCRYPT_SALT_LAST = (".", "O", "e", "u")
BCRYPT_HASH_LAST = (".", "C", "G", "K", "O", "S", "W", "a", "e", "i", "m", "q", "u", "y", "2", "6")
ROLES = ("customer", "customer", "customer", "customer", "staff", "admin")
ORDER_STATUS = ("paid", "paid", "paid", "shipped", "refunded", "pending")
ADMIN_PAGES = ("index.php", "login.php", "users.php", "users/edit.php", "export.php", "orders.php",
               "settings.php", "logs.php", "reports/monthly.php", "backup.php")
BROWSERS = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15",
            "Mozilla/5.0 (X11; Linux x86_64; rv:121.0) Gecko/20100101 Firefox/121.0")
APP_MESSAGES = ("Admin login {email}", "Export started by {email} ({n} rows)", "Password reset requested for {email}",
                "Order {n} marked as paid", "Cache cleared by {email}", "Report generated in {n} ms")
DUMP_MESSAGES = ("`users`: chunk {n} written", "`orders`: chunk {n} written", "`sessions`: chunk {n} written",
                 "`password_resets`: chunk {n} written", "`order_items`: chunk {n} written")
PHPINFO_DIRECTIVES = (
    ("allow_url_fopen", "On"), ("allow_url_include", "Off"), ("auto_append_file", "no value"),
    ("auto_prepend_file", "no value"), ("default_charset", "UTF-8"), ("default_mimetype", "text/html"),
    ("disable_functions", "no value"), ("display_errors", "Off"), ("display_startup_errors", "Off"),
    ("doc_root", "no value"), ("error_log", "/var/log/php/error.log"), ("error_reporting", "22527"),
    ("expose_php", "On"), ("file_uploads", "On"), ("include_path", ".:/usr/share/php"),
    ("log_errors", "On"), ("max_execution_time", "0"), ("max_file_uploads", "20"), ("max_input_time", "-1"),
    ("memory_limit", "512M"), ("open_basedir", "no value"), ("output_buffering", "0"),
    ("post_max_size", "64M"), ("register_argc_argv", "On"), ("short_open_tag", "Off"),
    ("upload_max_filesize", "64M"), ("upload_tmp_dir", "no value"), ("variables_order", "EGPCS"),
    ("date.timezone", "UTC"), ("mysqli.default_host", "no value"), ("mysqli.default_port", "3306"),
    ("mysqli.default_socket", "/var/run/mysqld/mysqld.sock"), ("mysqli.max_links", "Unlimited"),
    ("opcache.enable", "On"), ("opcache.enable_cli", "Off"), ("opcache.memory_consumption", "128"),
    ("opcache.validate_timestamps", "On"), ("session.cookie_httponly", "no value"),
    ("session.cookie_secure", "0"), ("session.gc_maxlifetime", "1440"), ("session.name", "PHPSESSID"),
    ("session.save_handler", "files"), ("session.save_path", "/var/lib/php/sessions"),
)
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class FileBodies:
    def __init__(self, site: FakeSite) -> None:
        self._site = site
        self._g = site.generator

    def render(self, path: str, size: int, mtime: datetime) -> tuple[str, str]:
        """(body, content type). For archives the body is bytes as latin-1 characters."""
        name = path.rsplit("/", 1)[-1]
        if name.endswith(".zip"):
            return self._zip(path, name, size, mtime), "application/zip"
        if name.endswith(".gz"):
            return self._gzip(path, name, size, mtime), "application/octet-stream"
        if name.endswith(".sql"):
            body = self._sql(path, name, size, mtime)
        elif name.endswith((".bak", ".old")) and "env" in name:
            body = self._env(path, size, mtime)
        elif name.endswith((".bak", ".old")):
            body = self._php_config(path, name, size, mtime)
        elif name.endswith(".csv"):
            body = self._csv(path, size, mtime)
        elif name.endswith(".log") and name.startswith("access-"):
            body = self._access_log(path, size, mtime)
        elif name.endswith(".log"):
            body = self._app_log(path, name, size, mtime)
        else:
            body = self._phpinfo(path, size)
        # text/plain, not nginx's application/octet-stream: see docs/decoy-content-spec.md.
        return body, "text/plain; charset=utf-8"

    # --- SQL dump ----------------------------------------------------------------------

    def _sql(self, path: str, name: str, size: int, mtime: datetime) -> str:
        s = self._site
        table = "orders" if "orders" in name else "users"
        head = (
            "-- MySQL dump 10.13  Distrib 8.4.3, for Linux (x86_64)\n--\n"
            f"-- Host: {s.db_host()}    Database: {s.db_name()}\n"
            "-- ------------------------------------------------------\n-- Server version\t8.4.3\n\n"
            "/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;\n/*!40101 SET NAMES utf8mb4 */;\n"
            "/*!40014 SET @OLD_UNIQUE_CHECKS=@@UNIQUE_CHECKS, UNIQUE_CHECKS=0 */;\n"
            "/*!40014 SET @OLD_FOREIGN_KEY_CHECKS=@@FOREIGN_KEY_CHECKS, FOREIGN_KEY_CHECKS=0 */;\n\n"
            f"--\n-- Table structure for table `{table}`\n--\n\nDROP TABLE IF EXISTS `{table}`;\n"
            + (_USERS_TABLE if table == "users" else _ORDERS_TABLE)
            + f"\n--\n-- Dumping data for table `{table}`\n--\n\nLOCK TABLES `{table}` WRITE;\n"
            f"/*!40000 ALTER TABLE `{table}` DISABLE KEYS */;\n"
        )
        tail_a = (f"/*!40000 ALTER TABLE `{table}` ENABLE KEYS */;\nUNLOCK TABLES;\n\n"
                  "/*!40014 SET FOREIGN_KEY_CHECKS=@OLD_FOREIGN_KEY_CHECKS */;\n"
                  "/*!40014 SET UNIQUE_CHECKS=@OLD_UNIQUE_CHECKS */;\n"
                  "/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;\n\n")
        tail_b = f"-- Dump completed on {mtime:%Y-%m-%d} {mtime.hour:2d}:{mtime:%M:%S}\n"
        times = self._times(path, size, 190 if table == "users" else 80, mtime - timedelta(days=3 * 365), mtime)

        def rows() -> Iterator[str]:
            for i in itertools.count(1):
                key, t = f"{path}#{i}", _sql_time(times(i))
                if table == "users":
                    name_, email = self._person(key, i)
                    yield (f"INSERT INTO `users` VALUES ({i},'{name_}','{email}',NULL,'{self._bcrypt(key)}',"
                           f"'{self._g.pick(key, 'role', ROLES)}',NULL,'{t}','{t}');\n")
                else:
                    cents = self._g.int(key, "total", 990, 249_000)
                    yield (f"INSERT INTO `orders` VALUES ({i},{self._g.int(key, 'user', 1, 4000)},"
                           f"{cents // 100}.{cents % 100:02d},'EUR','{self._g.pick(key, 'status', ORDER_STATUS)}',"
                           f"'{t}','{t}');\n")

        return _padded(size, head, rows(), tail_a, tail_b, "-- ")

    def _bcrypt(self, key: str) -> str:
        g = self._g
        return ("$2y$12$" + g.string(key, "salt", 21, BCRYPT_ALPHABET) + g.pick(key, "salt_last", BCRYPT_SALT_LAST)
                + g.string(key, "hash", 30, BCRYPT_ALPHABET) + g.pick(key, "hash_last", BCRYPT_HASH_LAST))

    # --- config backups ----------------------------------------------------------------

    def _env(self, path: str, size: int, mtime: datetime) -> str:
        s = self._site
        head = (
            f"APP_NAME={s.slug()}\nAPP_ENV=production\nAPP_KEY={s.app_key()}\nAPP_DEBUG=false\nAPP_URL={s.app_url()}\n\n"
            f"DB_CONNECTION=mysql\nDB_HOST={s.db_host()}\nDB_PORT=3306\nDB_DATABASE={s.db_name()}\n"
            f"DB_USERNAME={s.db_user()}\nDB_PASSWORD={s.db_password()}\n\n"
            f"REDIS_HOST={s.redis_host()}\nREDIS_PASSWORD={s.redis_password()}\nREDIS_PORT=6379\n\n"
            f"MAIL_MAILER=smtp\nMAIL_HOST={s.mail_host()}\nMAIL_PORT=587\nMAIL_USERNAME=noreply@{s.domain()}\n"
            f"MAIL_PASSWORD={s.mail_password()}\n\nINTERNAL_API_KEY={s.internal_api_key()}\n\n"
            "# previous values, keep until the old servers are gone\n"
        )

        def rows() -> Iterator[str]:
            for i in itertools.count(1):
                when = (mtime - timedelta(days=30 * i)).date()
                yield f"#DB_PASSWORD={self._g.string(path, f'old.{i}', 24, ALNUM)}  # until {when}\n"

        return _padded(size, head, rows(), "", "", "# ")

    def _php_config(self, path: str, name: str, size: int, mtime: datetime) -> str:
        s = self._site
        head = (
            f"<?php\n// {name} - copy taken before the {mtime:%Y-%m-%d} update\n\n$config = [\n"
            f"    'db_host' => '{s.db_host()}',\n    'db_name' => '{s.db_name()}',\n"
            f"    'db_user' => '{s.db_user()}',\n    'db_pass' => '{s.db_password()}',\n"
            f"    'redis_host' => '{s.redis_host()}',\n    'redis_pass' => '{s.redis_password()}',\n"
            f"    'smtp_host' => '{s.mail_host()}',\n    'smtp_pass' => '{s.mail_password()}',\n"
            f"    'api_key' => '{s.internal_api_key()}',\n    'admin_emails' => [\n"
        )
        rows = (f"        '{self._person(f'{path}#{i}', i)[1]}',\n" for i in itertools.count(1))
        return _padded(size, head, rows, "", "    ],\n];\n", "        // ")

    # --- exports and logs (cut at the size) --------------------------------------------

    def _csv(self, path: str, size: int, mtime: datetime) -> str:
        times = self._times(path, size, 60, mtime - timedelta(days=3 * 365), mtime)

        def rows() -> Iterator[str]:
            for i in itertools.count(1):
                key = f"{path}#{i}"
                name_, email = self._person(key, i)
                yield f"{i},{name_},{email},{self._g.pick(key, 'role', ROLES)},{_sql_time(times(i))}\n"

        return _cut(size, "id,name,email,role,created_at\n", rows())

    def _access_log(self, path: str, size: int, mtime: datetime) -> str:
        # A monthly log is closed on the 1st of the next month (its mtime) and covers the month before.
        start = (mtime - timedelta(days=1)).replace(day=1, hour=0, minute=0, second=0)
        times = self._times(path, size, 150, start, mtime)

        def rows() -> Iterator[str]:
            for i in itertools.count(1):
                key, t = f"{path}#{i}", times(i)
                ip = f"10.{self._g.int(key, 'ip.c', 0, 3)}.{self._g.int(key, 'ip.d', 2, 254)}.{self._g.int(key, 'ip.e', 2, 254)}"
                page = self._g.pick(key, "page", ADMIN_PAGES)
                stamp = f"{t.day:02d}/{_MONTHS[t.month - 1]}/{t.year}:{t:%H:%M:%S} +0000"
                yield (f'{ip} - - [{stamp}] "GET /old-admin/{page} HTTP/1.1" 200 {self._g.int(key, "bytes", 900, 24_000)} '
                       f'"-" "{self._g.pick(key, "ua", BROWSERS)}"\n')

        return _cut(size, "", rows())

    def _app_log(self, path: str, name: str, size: int, mtime: datetime) -> str:
        dump = name.startswith("mysqldump-")
        channel, messages = ("backup", DUMP_MESSAGES) if dump else ("production", APP_MESSAGES)
        # A dump log covers the hour before the dump finished; an app log its day up to the file's time.
        start = mtime - timedelta(hours=1) if dump else mtime.replace(hour=0, minute=0, second=0)
        times = self._times(path, size, 55, start, mtime)

        def rows() -> Iterator[str]:
            for i in itertools.count(1):
                key = f"{path}#{i}"
                text = self._g.pick(key, "msg", messages).format(
                    email=self._person(key, i)[1], n=self._g.int(key, "n", 2, 9000))
                yield f"[{times(i):%Y-%m-%d %H:%M:%S}] {channel}.INFO: {text}\n"

        return _cut(size, "", rows())

    def _phpinfo(self, path: str, size: int) -> str:
        s = self._site
        head = (
            "phpinfo()\nPHP Version => 7.4.33\n\nSystem => Linux web-01 5.10.0-28-amd64 #1 SMP Debian 5.10.209-2 x86_64\n"
            "Server API => Command Line Interface\nLoaded Configuration File => /etc/php/7.4/cli/php.ini\n\n"
            f"Environment\n\nVariable => Value\nAPP_ENV => production\nDB_HOST => {s.db_host()}\n"
            f"DB_DATABASE => {s.db_name()}\nDB_USERNAME => {s.db_user()}\nDB_PASSWORD => {s.db_password()}\n"
            f"REDIS_HOST => {s.redis_host()}\nINTERNAL_API_KEY => {s.internal_api_key()}\n\n"
            "Core\n\nDirective => Local Value => Master Value\n"
        )
        # The ini tables of a few modules, in phpinfo's order. The .txt size range keeps the
        # body shorter than head + all of these, so nothing repeats (tested).
        rows = (f"{directive} => {value} => {value}\n" for directive, value in PHPINFO_DIRECTIVES)
        return _cut(size, head, rows)

    # --- archives: real-looking header, filler bytes -----------------------------------

    def _gzip(self, path: str, name: str, size: int, mtime: datetime) -> str:
        inner = name[:-3].encode("ascii")
        stamp = int(mtime.replace(tzinfo=timezone.utc).timestamp()).to_bytes(4, "little")
        header = b"\x1f\x8b\x08\x08" + stamp + b"\x00\x03" + inner + b"\x00"   # FNAME flag, OS = Unix
        return (header + self._g.bytes(path, "body", max(0, size - len(header))))[:size].decode("latin-1")

    def _zip(self, path: str, name: str, size: int, mtime: datetime) -> str:
        inner = (name[:-4] + "/").encode("ascii")
        dos_time = (mtime.hour << 11) | (mtime.minute << 5) | (mtime.second // 2)
        dos_date = ((mtime.year - 1980) << 9) | (mtime.month << 5) | mtime.day
        header = (b"PK\x03\x04" + (20).to_bytes(2, "little") + b"\x00\x00\x00\x00"
                  + dos_time.to_bytes(2, "little") + dos_date.to_bytes(2, "little")
                  + b"\x00" * 12 + len(inner).to_bytes(2, "little") + b"\x00\x00" + inner)
        return (header + self._g.bytes(path, "body", max(0, size - len(header))))[:size].decode("latin-1")

    # --- helpers -------------------------------------------------------------------------

    def _person(self, key: str, i: int) -> tuple[str, str]:
        first, last = self._g.pick(key, "first", FIRST_NAMES), self._g.pick(key, "last", LAST_NAMES)
        return f"{first} {last}", f"{first}.{last}{i}@{self._site.domain()}".lower()

    def _times(self, path: str, size: int, row_len: int, start: datetime, end: datetime) -> Callable[[int], datetime]:
        """Increasing timestamps for rows 1, 2, ... spread over [start, end], never after end.

        row_len is the shortest row a format can have, so size // row_len is at least the
        number of rows that fit: the times end at or before `end` without being squeezed.
        """
        step = (end - start) / max(1, size // row_len)

        def at(i: int) -> datetime:
            jitter = self._g.int(path, f"t.{i}", 0, max(0, int(step.total_seconds()) - 1))
            return min(start + step * (i - 1) + timedelta(seconds=jitter), end).replace(microsecond=0)

        return at


_USERS_TABLE = """CREATE TABLE `users` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `name` varchar(255) COLLATE utf8mb4_unicode_ci NOT NULL,
  `email` varchar(255) COLLATE utf8mb4_unicode_ci NOT NULL,
  `email_verified_at` timestamp NULL DEFAULT NULL,
  `password` varchar(255) COLLATE utf8mb4_unicode_ci NOT NULL,
  `role` varchar(32) COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT 'customer',
  `remember_token` varchar(100) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `created_at` timestamp NULL DEFAULT NULL,
  `updated_at` timestamp NULL DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `users_email_unique` (`email`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""

_ORDERS_TABLE = """CREATE TABLE `orders` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `user_id` bigint unsigned NOT NULL,
  `total` decimal(10,2) NOT NULL,
  `currency` char(3) COLLATE utf8mb4_unicode_ci NOT NULL,
  `status` varchar(16) COLLATE utf8mb4_unicode_ci NOT NULL,
  `created_at` timestamp NULL DEFAULT NULL,
  `updated_at` timestamp NULL DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `orders_user_id_index` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""


def _padded(size: int, head: str, rows: Iterator[str], tail_a: str, tail_b: str, comment: str) -> str:
    """head + whole rows + tail_a + one comment line of the missing length + tail_b == exactly size."""
    budget = size - len(tail_a) - len(tail_b)
    if budget < len(head):          # only if a size range is too small for its format
        return _cut(size, head + tail_a + tail_b, iter(()))
    parts, used = [head], len(head)
    for row in rows:
        if used + len(row) > budget:
            break
        parts.append(row)
        used += len(row)
    gap = budget - used
    if gap > len(comment):
        pad = comment + "-" * (gap - len(comment) - 1) + "\n"
    else:
        pad = "\n" * gap
    return "".join(parts) + tail_a + pad + tail_b


def _cut(size: int, head: str, rows: Iterator[str]) -> str:
    """head + rows, cut at exactly size characters (the last row may be cut in the middle)."""
    parts, used = [head[:size]], min(len(head), size)
    for row in rows:
        if used >= size:
            break
        parts.append(row[: size - used])
        used += min(len(row), size - used)
    return "".join(parts)


def _sql_time(t: datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M:%S")
