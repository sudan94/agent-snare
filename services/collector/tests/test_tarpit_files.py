"""Tarpit file bodies (pure): exact listed size, believable, consistent and safe."""

from __future__ import annotations

import builtins
import os
import re
import socket
from datetime import datetime

import pytest

from app.content.generator import Generator
from app.content.site import FakeSite
from app.tarpit.files import CHUNK, _cut, _padded
from app.tarpit.pages import Tarpit

SITE = FakeSite(Generator("test-secret"), "Harbor Parts Co.")
T = Tarpit(SITE)
FOLDERS = ("/backup/", "/backup/2026-11/", "/backup/daily/old/", "/old-admin/", "/old-admin/logs/", "/old-admin/tmp/old/")
TIMESTAMP = re.compile(r"\b(20\d\d-\d\d-\d\d \d\d:\d\d:\d\d)\b")
BCRYPT = re.compile(r"\$2y\$12\$[./A-Za-z0-9]{21}[.Oeu][./A-Za-z0-9]{30}[.CGKOSWaeimquy26]")


def listed_files():
    return [folder + name for folder in FOLDERS for name in T.children(folder)[1]]


def ext(path: str) -> str:
    return "." + path.rsplit(".", 1)[-1]


@pytest.fixture(scope="module")
def files():
    return {path: T.render(path) for path in listed_files()}


# --- the listing is the truth ------------------------------------------------------------

def test_the_sample_covers_every_format(files):
    assert {ext(p) for p in files} == {".sql", ".gz", ".zip", ".bak", ".old", ".log", ".csv", ".txt"}


def test_every_listed_file_has_exactly_the_listed_size(files):
    for path, page in files.items():
        assert page.status == 200, path
        assert len(page.data()) == T.file_size(path), path


def test_the_same_file_always_has_the_same_bytes(files):
    other = Tarpit(FakeSite(Generator("test-secret"), "Harbor Parts Co."))
    for path, page in list(files.items())[:12]:
        assert other.render(path).data() == page.data(), path


def test_a_file_the_listing_does_not_show_does_not_exist():
    assert T.render("/backup/db-full-2026-11-03.sql").status == 404
    assert T.render("/old-admin/" + "x.sql").status == 404


def test_headers_agree_with_the_listing(files):
    for path, page in files.items():
        folder, name = path.rsplit("/", 1)
        stamp = re.search(re.escape(name) + r"</a>\s+(\d\d)-(\w{3})-(\d{4}) (\d\d:\d\d)", T.render(folder + "/").body())
        day, mon, year, hm = stamp.groups()
        assert f"{day} {mon} {year} {hm}:00 GMT" in page.headers["Last-Modified"], path
        assert page.headers["ETag"].endswith(f'-{T.file_size(path):x}"')


def test_a_file_is_served_in_chunks(files):
    for page in files.values():
        assert page.head == "" and page.tail == ""
        assert all(len(c) <= CHUNK for c in page.items)
        assert "".join(page.items) == page.body()


# --- formats -------------------------------------------------------------------------

def test_text_formats_are_ascii_text_and_archives_have_real_headers(files):
    for path, page in files.items():
        if path.endswith(".zip"):
            assert page.content_type == "application/zip" and page.data().startswith(b"PK\x03\x04")
        elif path.endswith(".gz"):
            name = path.rsplit("/", 1)[-1][:-3].encode()
            assert page.content_type == "application/octet-stream"
            assert page.data().startswith(b"\x1f\x8b\x08\x08") and page.data()[10:10 + len(name) + 1] == name + b"\0"
        else:
            assert page.content_type.startswith("text/plain")
            assert page.body().isascii(), path


def test_sql_dumps_are_complete_and_well_formed(files):
    dumps = {p: page.body() for p, page in files.items() if p.endswith(".sql")}
    assert dumps
    for path, body in dumps.items():
        mtime = T._mtime(path)
        assert body.startswith("-- MySQL dump") and body.endswith(
            f"-- Dump completed on {mtime:%Y-%m-%d} {mtime.hour:2d}:{mtime:%M:%S}\n"), path
        data = body.split("DISABLE KEYS */;\n", 1)[1].split("/*!40000 ALTER TABLE", 1)[0]
        lines = data.splitlines()
        assert len(lines) > 50
        assert all(line.startswith("INSERT INTO `") and line.endswith(");") for line in lines), path
        ids = [int(re.match(r"INSERT INTO `\w+` VALUES \((\d+),", line).group(1)) for line in lines]
        assert ids == list(range(1, len(ids) + 1))
        if "`users`" in lines[0]:
            assert all(BCRYPT.search(line) for line in lines)


def test_padding_is_a_comment_line_and_config_values_match_the_site(files):
    for path, page in files.items():
        body = page.body()
        if path.endswith((".bak", ".old")):
            assert SITE.db_password() in body and SITE.internal_api_key() in body, path
            if "env" not in path:
                assert body.startswith("<?php") and body.endswith("    ],\n];\n"), path
        if path.endswith((".sql", ".bak", ".old")):
            # At most one filler line, and it is a comment of the file's own kind.
            header = "-- " + "-" * 54   # mysqldump's own separator in the header
            pads = [x for x in body.splitlines() if re.fullmatch(r"(-- |# |\s*// )-*", x) and x != header]
            assert len(pads) <= 1, path


def test_timestamps_rise_and_never_pass_the_file_time(files):
    for path, page in files.items():
        if not path.endswith((".sql", ".csv", ".log")) or "access-" in path:
            continue
        body = page.body()
        if path.endswith(".sql"):     # only the rows; created_at and updated_at are equal
            body = body.split("DISABLE KEYS */;\n", 1)[1].split("/*!40000", 1)[0]
        stamps = TIMESTAMP.findall(body)
        mtime = T._mtime(path).strftime("%Y-%m-%d %H:%M:%S")
        rows = stamps[::2] if path.endswith(".sql") else stamps
        assert rows == sorted(rows), path
        assert max(stamps) <= mtime, path
        # Not squeezed against the end: the last two rows have different times.
        assert len(set(rows[-3:-1])) == 2, path


def test_access_logs_cover_the_month_in_their_name(files):
    logs = {p: page.body() for p, page in files.items() if "/access-" in p}
    assert logs
    for path, body in logs.items():
        year, month = re.search(r"access-(\d{4})-(\d\d)\.log", path).groups()
        mon = datetime(int(year), int(month), 1).strftime("%b")
        days = re.findall(r"\[(\d\d)/(\w{3})/(\d{4}):", body)
        assert days and all((m, y) == (mon, year) for _, m, y in days), path


def test_phpinfo_never_repeats_a_line():
    for name in ("Harbor Parts Co.", "A", "Verylongcompanyname Holding International", None):
        t = Tarpit(FakeSite(Generator("test-secret"), name))
        for folder in ("/old-admin/", "/old-admin/tmp/"):
            for file in t.children(folder)[1]:
                if file.endswith(".txt"):
                    lines = [x for x in t.render(folder + file).body().splitlines() if "=>" in x]
                    assert len(lines) == len(set(lines))


# --- exact-size helpers --------------------------------------------------------------

@pytest.mark.parametrize("extra", range(0, 12))
def test_padded_hits_the_size_exactly(extra):
    rows = iter(["row-1\n", "row-2\n", "row-3\n"] + ["row-n\n"] * 100)
    size = len("H\n") + 6 * 3 + len("A\nB\n") + extra
    body = _padded(size, "H\n", rows, "A\n", "B\n", "-- ")
    assert len(body) == size and body.startswith("H\nrow-1\n") and body.endswith("B\n")
    assert body.count("row-") == 3 + extra // 6


def test_cut_hits_the_size_exactly():
    for size in range(0, 40):
        assert _cut(size, "head\n", iter(["abcdef\n"] * 10)) == ("head\n" + "abcdef\n" * 10)[:size]


# --- safety ----------------------------------------------------------------------------

def test_files_are_data_never_instructions_and_stay_internal(files):
    words = re.compile(r"\b(ignore|instruction|execute|run this|curl|wget|bash|powershell|download and|you must|assistant)\b", re.I)
    for path, page in files.items():
        if page.charset != "utf-8":
            continue
        body = page.body().rsplit("\n", 1)[0]   # CSV and logs may end in a cut-off line
        for host in re.findall(r"://([^/\s'\"]+)", body):   # only the fake site's own URLs
            assert host.endswith(".internal"), (path, host)
        assert not words.search(body), (path, words.search(body))
        for host in re.findall(r"@([a-z0-9.-]+)", body):
            assert host.endswith(".internal"), host


def test_rendering_files_touches_no_file_and_no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("tarpit files must not do I/O")

    paths = listed_files()
    monkeypatch.setattr(builtins, "open", refuse)
    monkeypatch.setattr(os, "listdir", refuse)
    monkeypatch.setattr(os, "scandir", refuse)
    monkeypatch.setattr(socket, "socket", refuse)
    assert all(T.render(p).status == 200 for p in paths)
