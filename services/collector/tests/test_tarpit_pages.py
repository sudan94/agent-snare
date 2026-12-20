"""Tarpit pages (pure): deterministic, endless, self-consistent and safe."""

from __future__ import annotations

import builtins
import json
import os
import re
import socket

import pytest

from app.content.generator import Generator
from app.content.site import FakeSite
from app.tarpit.pages import ANCHOR, MAX_PATH, OLD_ADMIN_DIRS, Tarpit

SITE = FakeSite(Generator("test-secret"), "Harbor Parts Co.")
T = Tarpit(SITE)
HREF = re.compile(r'<a href="([^"]*)">')


def walk(start: str, steps: int, choose=lambda dirs, i: dirs[i % len(dirs)]):
    """Follow sub-folders downwards; yields every visited folder path."""
    path = start
    for i in range(steps):
        yield path
        dirs, _ = T.children(path)
        path = path + choose(dirs, i) + "/"


# --- determinism ---------------------------------------------------------------------

@pytest.mark.parametrize("path, query", [
    ("/backup/", {}), ("/backup/2026-11/old/", {}), ("/old-admin/users/", {}),
    ("/api/v0/", {}), ("/api/v0/users", {}), ("/api/v0/orders", {"cursor": "0123456789abcdef"}),
    ("/api/v0/keys", {}), ("/api/v0/invoices/4711", {}),
])
def test_the_same_url_always_gives_the_same_page(path, query):
    assert T.render(path, query) == Tarpit(FakeSite(Generator("test-secret"), "Harbor Parts Co.")).render(path, query)


def test_another_secret_gives_another_tree():
    other = Tarpit(FakeSite(Generator("other-secret"), "Harbor Parts Co."))
    assert other.render("/backup/daily/").body() != T.render("/backup/daily/").body()


def test_a_page_is_head_items_tail():
    page = T.render("/backup/")
    assert page.body() == page.head + "".join(page.items) + page.tail
    assert len(page.items) >= 8   # enough entries for a ~20 s drip at one per second


# --- endless and consistent ----------------------------------------------------------

def test_the_folder_tree_never_runs_out_within_the_path_limit():
    deepest = None
    for path in walk("/backup/", 200):
        if len(path) > MAX_PATH:
            break
        page = T.render(path)
        assert page.status == 200, path
        dirs, _ = T.children(path)
        assert len(dirs) >= 2, path
        deepest = path
    assert deepest.count("/") > 40   # dozens of levels before the path-length limit


def test_every_link_in_a_listing_opens_and_shows_the_same_size():
    for folder in ["/backup/", "/backup/2026-11/", "/old-admin/", "/old-admin/logs/old/"]:
        page = T.render(folder)
        dirs, files = T.children(folder)
        hrefs = HREF.findall(page.body())
        assert hrefs == ["../"] + [d + "/" for d in dirs] + files
        for d in dirs:
            assert T.render(folder + d + "/").status == 200
        for f in files:
            assert re.search(re.escape(f) + r"</a>\s+\d\d-\w{3}-\d{4} \d\d:\d\d\s+" + str(T.file_size(folder + f)) + r"\r\n",
                             page.body()), f


def test_backup_top_level_has_consecutive_month_folders():
    dirs, _ = T.children("/backup/")
    months = [d for d in dirs if re.fullmatch(r"\d{4}-\d\d", d)]
    assert months[-1] == f"{ANCHOR.year}-{ANCHOR.month:02d}"
    assert months == sorted(months) and len(months) >= 3
    expected, (y, m) = [], (ANCHOR.year, ANCHOR.month)
    for _ in months:
        expected.insert(0, f"{y}-{m:02d}")
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    assert months == expected   # no month skipped


def test_files_in_a_month_folder_are_from_that_month():
    _, files = T.children("/backup/2026-11/")
    dated = [re.search(r"(\d{4})-?(\d\d)-?\d\d", f) for f in files]
    assert all(m and (m.group(1), m.group(2)) == ("2026", "11") for m in dated if m), files


ROW = re.compile(r'<a href="([^"]+)">[^<]+</a>\s+(\d\d)-(\w{3})-(\d{4}) (\d\d):\d\d')
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def test_modification_times_agree_with_the_names():
    checked = 0
    for folder in ["/backup/", "/backup/2026-11/", "/backup/daily/old/", "/old-admin/", "/old-admin/export/"]:
        for name, day, mon, year, hour in ROW.findall(T.render(folder).body()):
            shown = (int(year), MONTHS.index(mon) + 1, int(day))
            if m := re.search(r"(20\d\d)-?(\d\d)-?(\d\d)", name):          # dated file: that day, at night
                assert shown == tuple(map(int, m.groups())) and 1 <= int(hour) <= 4, (folder, name)
                checked += 1
            elif m := re.fullmatch(r"(20\d\d)-(\d\d)/", name):              # month folder: within that month
                assert shown[:2] == (int(m.group(1)), int(m.group(2))), (folder, name)
                checked += 1
            elif m := re.search(r"(20\d\d)-(\d\d)(?![-\d])", name):        # monthly file: the 1st of the next month
                y, mo = int(m.group(1)), int(m.group(2))
                assert shown == (y + mo // 12, mo % 12 + 1, 1), (folder, name)
                checked += 1
            assert shown <= (ANCHOR.year, ANCHOR.month, ANCHOR.day), (folder, name)   # nothing from the future
    assert checked > 10


def test_old_admin_uses_its_own_names():
    dirs, files = T.children("/old-admin/")
    assert set(dirs) <= set(OLD_ADMIN_DIRS)
    assert any(f.endswith((".bak", ".old", ".csv", ".log", ".sql", ".gz", ".txt")) for f in files)


def test_api_paging_never_ends_and_never_repeats():
    path, seen_cursors, seen_ids = "/api/v0/users", set(), set()
    query: dict[str, str] = {}
    for _ in range(50):
        page = T.render(path, query)
        data = json.loads(page.body())
        assert page.status == 200 and 15 <= len(data["data"]) == data["per_page"] <= 20
        seen_ids.update(u["id"] for u in data["data"])
        nxt = data["next"]
        assert nxt.startswith("/api/v0/users?cursor=")
        cursor = nxt.split("=", 1)[1]
        assert cursor not in seen_cursors
        seen_cursors.add(cursor)
        query = {"cursor": cursor}
    assert len(seen_ids) > 300


def test_api_records_match_their_detail_url():
    data = json.loads(T.render("/api/v0/orders").body())["data"]
    for record in data[:5]:
        detail = json.loads(T.render(f"/api/v0/orders/{record['id']}").body())["data"]
        assert detail == record


def test_api_index_and_keys():
    index = json.loads(T.render("/api/v0/").body())
    assert "/api/v0/keys" in index["endpoints"]
    keys = json.loads(T.render("/api/v0/keys").body())["data"]
    # The same site key the Laravel decoys leak (spec vector): using it is detected.
    assert keys[0]["key"] == "hpc_live_BiUXctyF82Jg14r3X68F5crw43p8WPzc"


# --- odd requests ---------------------------------------------------------------------

@pytest.mark.parametrize("path, status", [
    ("/backup", 301), ("/old-admin", 301), ("/api/v0", 301),
    ("/backup/../etc/", 404), ("/backup/./", 404), ("/backup//daily/", 404),
    ("/backup/<script>/", 404), ("/backup/a b/", 404), ("/other/", 404),
    ("/backup/" + "x/" * 300, 404),                 # over MAX_PATH
    ("/backup/db-full-2026-11-03.sql", 404),        # a file the listing does not show
    ("/old-admin/passwords.txt", 404),
    ("/api/v0/nothing", 404), ("/api/v0/users/abc", 404), ("/api/v0/users/1/2", 404),
])
def test_odd_paths(path, status):
    page = T.render(path)
    assert page.status == status
    assert "<script>" not in page.body()
    if status == 301:
        assert page.headers["Location"] == path + "/"


def test_a_bad_cursor_is_rejected_quickly():
    page = T.render("/api/v0/users", {"cursor": "../../etc"})
    assert page.status == 400 and page.items == ()


# --- safety ---------------------------------------------------------------------------

def sample_pages():
    paths = list(walk("/backup/", 8)) + list(walk("/old-admin/", 8))
    pages = [T.render(p) for p in paths]
    pages += [T.render(p) for p in ("/api/v0/", "/api/v0/keys", "/api/v0/exports", "/api/v0/users/12")]
    return pages


def test_no_link_or_host_leaves_the_tarpit():
    for page in sample_pages():
        body = page.body()
        assert "://" not in body
        for href in HREF.findall(body):
            assert not href.startswith("/") and ".." not in href.replace("../", "", 1 if href == "../" else 0)
        for host in re.findall(r"@([a-z0-9.-]+)", body):
            assert host.endswith(".internal"), host


def test_pages_are_data_never_instructions():
    words = re.compile(r"\b(ignore|instruction|execute|run this|curl|wget|bash|powershell|download and|you must|assistant)\b", re.I)
    for page in sample_pages():
        assert not words.search(page.body()), words.search(page.body())


def test_pages_have_a_bounded_size():
    for page in sample_pages():
        assert len(page.body().encode()) < 16_000


def test_rendering_touches_no_file_and_no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("tarpit pages must not do I/O")

    monkeypatch.setattr(builtins, "open", refuse)
    monkeypatch.setattr(os, "listdir", refuse)
    monkeypatch.setattr(os, "scandir", refuse)
    monkeypatch.setattr(socket, "socket", refuse)
    assert len(sample_pages()) > 10
