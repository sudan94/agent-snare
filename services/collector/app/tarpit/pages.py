"""Tarpit pages: pure functions from (path, query) to a page. No I/O, no clock.

Every value comes from the decoy generator (docs/decoy-content-spec.md), keyed
by the request path, so the same URL always shows the same page to everyone.
The tree never ends: every folder has sub-folders, and API collections page
forever. Serving (the drip) is app/tarpit/serve.py's job: a page is split into
`head` (sent at once), `items` (sent one by one) and `tail`.

Safety (tested): all links are relative and stay inside the tarpit; every
hostname ends in ".internal"; pages are plain data and never tell the reader to
do anything; nothing reads a real database or file.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from app.content.generator import Generator
from app.content.site import FIRST_NAMES, LAST_NAMES, FakeSite
from app.tarpit.files import CHUNK, FileBodies

PREFIXES = ("/backup/", "/old-admin/", "/api/v0/")
MAX_PATH = 512
# Dates are fixed, not "now": a page must look the same next month too.
ANCHOR = date(2026, 12, 1)
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_SEGMENT = re.compile(r"[A-Za-z0-9._-]{1,64}")
_MONTH_DIR = re.compile(r"(20\d\d)-(0[1-9]|1[0-2])")
_DAY_IN_NAME = re.compile(r"(20\d\d)-?(0[1-9]|1[0-2])-?(0[1-9]|[12]\d|3[01])")
_MONTH_IN_NAME = re.compile(r"(20\d\d)-(0[1-9]|1[0-2])(?![-\d])")

# --- Word lists: changing them changes every page ------------------------------------

BACKUP_TOP_DIRS = ("daily", "weekly", "monthly", "db", "uploads", "storage", "old", "manual")
OLD_ADMIN_DIRS = ("users", "export", "includes", "config", "backup", "logs", "uploads", "tmp", "reports", "lib")
DEEP_DIRS = ("old", "archive", "tmp", "restore", "part-01", "part-02", "prev", "copy", "2025", "misc")
# {d} = date (YYYY-MM-DD), {c} = compact date (YYYYMMDD), {m} = month (YYYY-MM), {s} = site slug
BACKUP_FILES = (
    "db-full-{d}.sql", "db-full-{d}.sql.gz", "{s}-db-{c}.sql", "users-{d}.sql", "orders-{m}.sql.gz",
    "{s}-app-{d}.tar.gz", "uploads-{m}.tar.gz", "storage-{c}.zip", "app-env-{c}.bak", "mysqldump-{d}.log",
)
OLD_ADMIN_FILES = (
    "config.inc.php.bak", "db.php.old", "users-{m}.csv", "export-{d}.csv", "admin-{c}.log",
    "settings.php.bak", "install.sql", "backup-{d}.sql.gz", "access-{m}.log", "phpinfo.php.txt",
)
API_COLLECTIONS = ("users", "orders", "invoices", "exports")
ORDER_STATUS = ("paid", "paid", "paid", "shipped", "refunded", "pending")
ROLES = ("customer", "customer", "customer", "customer", "staff", "admin")

# Size ranges in bytes per extension; the file body (app/tarpit/files.py) has exactly this length.
# .txt (phpinfo) stays below the length of its full text, so it never has to repeat itself.
_SIZES = {
    ".sql": (18_000, 240_000), ".gz": (40_000, 480_000), ".zip": (60_000, 480_000), ".bak": (1_200, 6_000),
    ".old": (1_200, 6_000), ".log": (4_000, 90_000), ".csv": (3_000, 60_000), ".txt": (1_200, 1_900),
}


@dataclass(frozen=True)
class Page:
    status: int
    content_type: str
    head: str
    items: tuple[str, ...] = ()
    tail: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    charset: str = "utf-8"   # "latin-1" for archives: their characters are the raw bytes

    def body(self) -> str:
        return self.head + "".join(self.items) + self.tail

    def data(self) -> bytes:
        return self.body().encode(self.charset)


class Tarpit:
    def __init__(self, site: FakeSite) -> None:
        self._site = site
        self._g: Generator = site.generator
        self._files = FileBodies(site)

    # --- entry point ------------------------------------------------------------------

    def render(self, path: str, query: dict[str, str] | None = None) -> Page:
        query = query or {}
        if not self.valid_path(path):
            return self._not_found(path)
        if path in ("/backup", "/old-admin", "/api/v0"):
            return Page(301, "text/html", _nginx_message("301 Moved Permanently"), headers={"Location": path + "/"})
        if path.startswith("/api/v0/"):
            return self._api(path, query)
        if path.endswith("/"):
            return self._directory(path)
        return self._file(path)

    @staticmethod
    def valid_path(path: str) -> bool:
        if len(path) > MAX_PATH or not any(path.startswith(p) or path == p[:-1] for p in PREFIXES):
            return False
        segments = [s for s in path.split("/")[1:] if s != ""]
        # Only plain names: no "." / "..", no encoded oddities (FastAPI hands us the decoded path).
        return all(_SEGMENT.fullmatch(s) and s not in (".", "..") for s in segments) and "//" not in path

    # --- directory indexes (nginx autoindex look) --------------------------------------

    def _directory(self, path: str) -> Page:
        dirs, files = self.children(path)
        title = html.escape(f"Index of {path}")
        head = (f"<html>\r\n<head><title>{title}</title></head>\r\n<body>\r\n<h1>{title}</h1><hr><pre>"
                '<a href="../">../</a>\r\n')
        items = tuple(self._row(path, name + "/", None) for name in dirs) + tuple(
            self._row(path, name, self.file_size(path + name)) for name in files)
        return Page(200, "text/html", head, items, "</pre><hr></body>\r\n</html>\r\n")

    def children(self, path: str) -> tuple[list[str], list[str]]:
        """Sorted sub-folder and file names of a folder. Always at least 2 sub-folders: the tree never ends."""
        g = self._g
        depth = len([s for s in path.split("/") if s]) - 1     # 0 = /backup/ itself
        backup = path.startswith("/backup/")
        if depth == 0:
            dir_words = BACKUP_TOP_DIRS if backup else OLD_ADMIN_DIRS
        else:
            dir_words = DEEP_DIRS
        file_words = BACKUP_FILES if backup else OLD_ADMIN_FILES

        dirs: set[str] = set()
        if backup and depth == 0:  # month folders at the top, like a real rotation
            dirs.update(_months_back(ANCHOR, g.int(path, "months.count", 3, 6)))
        target = len(dirs) + g.int(path, "dirs.count", 2, 6)
        for i in range(40):
            if len(dirs) >= target:
                break
            dirs.add(g.pick(path, f"dir.{i}", dir_words))
        for word in dir_words:  # practically never needed; keeps "at least 2" a guarantee
            if len(dirs) >= 2:
                break
            dirs.add(word)

        files: set[str] = set()
        n_files = g.int(path, "files.count", 6, 16)
        month = _MONTH_DIR.fullmatch(path.rstrip("/").rsplit("/", 1)[-1])
        for i in range(60):
            if len(files) >= n_files:
                break
            day = self._date(path, f"file.{i}.date", month)
            template = g.pick(path, f"file.{i}", file_words)
            files.add(template.format(d=day.isoformat(), c=day.strftime("%Y%m%d"), m=_month(day), s=self._site.slug()))
        return sorted(dirs), sorted(files)

    def _file(self, path: str) -> Page:
        """A file exists only if its folder's listing shows it; its body has the listed size and time."""
        folder, name = path.rsplit("/", 1)
        if name not in self.children(folder + "/")[1]:
            return self._not_found(path)
        size, mtime = self.file_size(path), self._mtime(path)
        body, content_type = self._files.render(path, size, mtime)
        chunks = tuple(body[i:i + CHUNK] for i in range(0, len(body), CHUNK))
        headers = {"Last-Modified": mtime.strftime("%a, %d %b %Y %H:%M:%S GMT"),
                   "ETag": f'"{int(mtime.replace(tzinfo=timezone.utc).timestamp()):x}-{size:x}"'}
        charset = "latin-1" if content_type.startswith("application/") else "utf-8"
        return Page(200, content_type, "", chunks, "", headers, charset)

    def file_size(self, path: str) -> int:
        """The size a listing shows for a file; the body served for it has exactly this length."""
        ext = "." + path.rsplit(".", 1)[-1] if "." in path.rsplit("/", 1)[-1] else ""
        low, high = _SIZES.get(ext, (1_000, 20_000))
        return self._g.int(path, "size", low, high)

    def _row(self, folder: str, name: str, size: int | None) -> str:
        stamp = self._stamp(folder + name)
        shown = html.escape(name)
        pad = " " * max(1, 51 - len(name))
        return f'<a href="{html.escape(name, quote=True)}">{shown}</a>{pad}{stamp} {("-" if size is None else str(size)):>19}\r\n'

    # --- the old API: JSON, cursor paging that never ends ------------------------------

    def _api(self, path: str, query: dict[str, str]) -> Page:
        rest = path[len("/api/v0/"):].rstrip("/")
        if rest == "":
            return self._json_page({
                "api": "v0", "status": "deprecated", "sunset": "2026-12-31",
                "endpoints": [f"/api/v0/{c}" for c in API_COLLECTIONS] + ["/api/v0/keys"],
            })
        if rest == "keys":
            # The site key: the same one the Laravel decoys leak. Using it is detected (honeytoken_used).
            return self._json_page({"data": [{
                "name": "sync-job", "key": self._site.internal_api_key(), "scopes": ["read", "export"],
                "created_at": "2025-03-14T09:12:00Z", "last_used_at": _iso(self._stamp_dt(path)),
            }]})
        parts = rest.split("/")
        if parts[0] not in API_COLLECTIONS or len(parts) > 2:
            return Page(404, "application/json", json.dumps({"error": "Not Found"}))
        collection = parts[0]
        if len(parts) == 2:
            if not parts[1].isdigit() or len(parts[1]) > 9:
                return Page(404, "application/json", json.dumps({"error": "Not Found"}))
            return self._json_page({"data": self._record(collection, int(parts[1]))})

        cursor = query.get("cursor", "")
        if cursor and not re.fullmatch(r"[0-9a-f]{16}", cursor):
            return Page(400, "application/json", json.dumps({"error": "invalid cursor"}))
        key = f"/api/v0/{collection}?cursor={cursor}"
        first_id = self._g.int(key, "first_id", 1000, 99_000)
        count = self._g.int(key, "count", 15, 20)
        records = [json.dumps(self._record(collection, first_id + i), separators=(",", ":")) for i in range(count)]
        items = tuple(("" if i == 0 else ",") + r for i, r in enumerate(records))
        next_cursor = self._g.hex(key, "next", 16)
        tail = f'],"next":"/api/v0/{collection}?cursor={next_cursor}","per_page":{count}}}'
        return Page(200, "application/json", '{"data":[', items, tail)

    def _record(self, collection: str, record_id: int) -> dict:
        g, key = self._g, f"/api/v0/{collection}/{record_id}"
        first, last = g.pick(key, "first", FIRST_NAMES), g.pick(key, "last", LAST_NAMES)
        email = f"{first}.{last}@{self._site.domain()}".lower()
        created = _iso(self._stamp_dt(key))
        if collection == "users":
            return {"id": record_id, "name": f"{first} {last}", "email": email,
                    "role": g.pick(key, "role", ROLES), "created_at": created}
        if collection in ("orders", "invoices"):
            cents = g.int(key, "total", 990, 249_000)
            return {"id": record_id, "customer_email": email, "total": f"{cents // 100}.{cents % 100:02d}",
                    "currency": "EUR", "status": g.pick(key, "status", ORDER_STATUS), "created_at": created}
        return {"id": record_id, "file": f"export-{record_id}.csv", "rows": g.int(key, "rows", 40, 9000),
                "requested_by": email, "created_at": created}

    @staticmethod
    def _json_page(data: dict) -> Page:
        return Page(200, "application/json", json.dumps(data, separators=(",", ":")))

    # --- helpers ---------------------------------------------------------------------

    def _date(self, path: str, label: str, month: re.Match[str] | None) -> date:
        if month:  # inside a YYYY-MM folder, files are from that month
            year, mon = int(month.group(1)), int(month.group(2))
            return date(year, mon, self._g.int(path, label, 1, 28))
        return ANCHOR - timedelta(days=self._g.int(path, label, 0, 364))

    def _stamp_dt(self, key: str) -> datetime:
        day = ANCHOR - timedelta(days=self._g.int(key, "mtime.day", 0, 364))
        minute = self._g.int(key, "mtime.minute", 0, 1439)
        return datetime(day.year, day.month, day.day, minute // 60, minute % 60)

    def _stamp(self, key: str) -> str:
        t = self._mtime(key)
        return f"{t.day:02d}-{_MONTHS[t.month - 1]}-{t.year} {t.hour:02d}:{t.minute:02d}"

    def _mtime(self, key: str) -> datetime:
        """Modification time shown in a listing, consistent with the name.

        A real nightly dump is written in the early hours of the day in its name,
        and a month folder changes during that month. Unrelated dates would be
        a tell, so names with a date decide the day.
        """
        name = key.rstrip("/").rsplit("/", 1)[-1]
        night = self._g.int(key, "mtime.night", 60, 299)        # 01:00-04:59
        if day := _DAY_IN_NAME.search(name):
            d = date(int(day.group(1)), int(day.group(2)), int(day.group(3)))
            return datetime(d.year, d.month, d.day, night // 60, night % 60)
        if month := _MONTH_IN_NAME.search(name):
            year, mon = int(month.group(1)), int(month.group(2))
            if key.endswith("/"):   # month folder: last change during that month (not after ANCHOR)
                last = min(_last_day(year, mon), ANCHOR) if (year, mon) <= (ANCHOR.year, ANCHOR.month) else ANCHOR
                d = date(year, mon, self._g.int(key, "mtime.day", 1, last.day)) if last.month == mon else last
            else:                   # monthly file: written on the 1st of the next month
                d = date(year + mon // 12, mon % 12 + 1, 1)
            return datetime(d.year, d.month, d.day, night // 60, night % 60)
        return self._stamp_dt(key)

    def _not_found(self, path: str) -> Page:
        if path.startswith("/api/v0/"):
            return Page(404, "application/json", json.dumps({"error": "Not Found"}))
        return Page(404, "text/html", _nginx_message("404 Not Found"))


def _last_day(year: int, month: int) -> date:
    return date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)


def _months_back(start: date, count: int) -> list[str]:
    """count month names ending with start's month: 2026-12, 2026-11, 2026-10, ..."""
    year, month = start.year, start.month
    out = []
    for _ in range(count):
        out.append(f"{year:04d}-{month:02d}")
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return out


def _month(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _nginx_message(status: str) -> str:
    return (f"<html>\r\n<head><title>{status}</title></head>\r\n<body>\r\n"
            f"<center><h1>{status}</h1></center>\r\n<hr><center>nginx</center>\r\n</body>\r\n</html>\r\n")
