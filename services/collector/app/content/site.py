"""Shared site values (path "@site"): the story every decoy tells.

Mirror of packages/laravel-snare/src/Decoys/FakeSite.php. The word lists are
part of the output: same words, same order. Change both or neither.

Safety: every hostname ends in ".internal" and every IP is in 10.0.0.0/8.
"""

from __future__ import annotations

import re
import unicodedata

from app.content.generator import Generator

SCOPE = "@site"

COMPANY_FIRST = (
    "Bluefin", "Ironwood", "Copperline", "Redstone", "Silverleaf", "Oakridge",
    "Brightwater", "Stonegate", "Northfield", "Harrowgate", "Kestrel", "Larchmont",
)
COMPANY_SECOND = ("Systems", "Labs", "Group", "Supply", "Digital", "Works", "Logistics", "Trading")
DB_USERS = ("app", "laravel", "web", "prod_app", "appuser", "backend")
FIRST_NAMES = (
    "Anna", "Ben", "Clara", "David", "Elif", "Felix", "Greta", "Hannah", "Ivan", "Jonas",
    "Katrin", "Lukas", "Mira", "Noah", "Olga", "Paul", "Rosa", "Samir", "Tina", "Yusuf",
)
LAST_NAMES = (
    "Becker", "Costa", "Dubois", "Fischer", "Hoffmann", "Jansen", "Kaya", "Lehmann",
    "Marino", "Novak", "Peters", "Richter", "Schulz", "Vogel", "Wagner", "Zimmermann",
)
ALNUM = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"

# PHP: /^[\p{L}\p{N} .,&()-]{1,60}$/u. Python's re has no \p{...}, so the
# character test uses the Unicode category instead (L* = letter, N* = number).
_NAME_EXTRA = set(" .,&()-")
# PHP trim() strips exactly these; str.strip() would also strip Unicode spaces.
_PHP_TRIM = " \t\n\r\0\x0b"
_USABLE_PREFIX = re.compile(r"[A-Za-z0-9_]{2,19}_")
_ASCII_UPPER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_NOT_SLUG = re.compile(r"[^a-z0-9]+")


def slugify(name: str) -> str:
    """PHP: trim(preg_replace('/[^a-z0-9]+/', '-', strtolower($name)), '-').

    strtolower only lowercases A-Z (PHP 8.2+), so "Ä" stays "Ä" and becomes "-".
    PHP works on bytes and Python on characters, but a run of non-[a-z0-9]
    collapses to one "-" either way, so a multi-byte letter gives the same result.
    """
    return _NOT_SLUG.sub("-", name.translate(_ASCII_UPPER)).strip("-")


def _usable_name(name: str) -> bool:
    if not 1 <= len(name) <= 60:  # /u: counted in code points, like len() here
        return False
    return all(c in _NAME_EXTRA or unicodedata.category(c)[0] in "LN" for c in name)


class FakeSite:
    def __init__(self, generator: Generator, real_name: str | None = None, key_prefix: str | None = None) -> None:
        self._gen = generator
        self._real_name = real_name
        self._key_prefix = key_prefix

    @property
    def generator(self) -> Generator:
        return self._gen

    def company_name(self) -> str:
        name = (self._real_name or "").strip(_PHP_TRIM)
        if _usable_name(name) and slugify(name) != "":
            return name
        return (self._gen.pick(SCOPE, "company.first", COMPANY_FIRST) + " "
                + self._gen.pick(SCOPE, "company.second", COMPANY_SECOND))

    def slug(self) -> str:
        return slugify(self.company_name())

    def domain(self) -> str:
        return self.slug() + ".internal"

    def app_url(self) -> str:
        return "https://app." + self.domain()

    def app_key(self) -> str:
        return "base64:" + self._gen.base64(SCOPE, "app_key", 32)

    def db_host(self) -> str:
        return self._private_ip("db_host")

    def db_name(self) -> str:
        return self.slug().replace("-", "_") + "_prod"

    def db_user(self) -> str:
        return self._gen.pick(SCOPE, "db_user", DB_USERS)

    def db_password(self) -> str:
        return self._gen.string(SCOPE, "db_password", 24, ALNUM)

    def redis_host(self) -> str:
        return self._private_ip("redis_host")

    def redis_password(self) -> str:
        return self._gen.string(SCOPE, "redis_password", 32, ALNUM)

    def mail_host(self) -> str:
        return "mail." + self.domain()

    def mail_password(self) -> str:
        return self._gen.string(SCOPE, "mail_password", 20, ALNUM)

    def api_key_prefix(self) -> str:
        configured = self._key_prefix or ""
        if _USABLE_PREFIX.fullmatch(configured):
            return configured
        # The slug is ASCII, so word[0] is the same character PHP's byte offset gives.
        initials = "".join(word[:1] for word in self.slug().split("-"))[:4]
        return (initials if len(initials) >= 2 else "app") + "_live_"

    def internal_api_key(self) -> str:
        return self.api_key_prefix() + self._gen.string(SCOPE, "internal_api_key", 32, ALNUM)

    def _private_ip(self, label: str) -> str:
        return "10.{}.{}.{}".format(
            self._gen.int(SCOPE, f"{label}.b", 0, 255),
            self._gen.int(SCOPE, f"{label}.c", 0, 255),
            self._gen.int(SCOPE, f"{label}.d", 2, 254),
        )
