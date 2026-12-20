"""The shared fixture: the Python mirror must give exactly what PHP gives.

The file is generated and committed by laravel-snare
(packages/laravel-snare/tests/SharedVectorsTest.php). compose.test.yml mounts
that folder read-only at /shared; without it (plain `docker run`) this file is
skipped, and -rs lists the skip.

    docker compose -f compose.test.yml run --rm --build tests
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.content import site as site_module
from app.content.generator import VERSION, Generator
from app.content.session_key import session_key
from app.content.site import FakeSite

FILE = Path(os.environ.get("SNARE_SHARED_VECTORS", "/shared/content-vectors.json"))
pytestmark = pytest.mark.skipif(not FILE.is_file(), reason=f"shared fixture not mounted ({FILE})")


@pytest.fixture(scope="module")
def data() -> dict:
    return json.loads(FILE.read_text(encoding="utf-8"))


def _call(g: Generator, v: dict, word_lists: dict) -> object:
    path, label, args = v["path"], v["label"], v["args"]
    match v["call"]:
        case "bytes":
            return g.bytes(path, label, *args).hex()
        case "pick":
            return g.pick(path, label, word_lists[args[0]])
        case "int":
            return g.int(path, label, *args)
        case other:
            return getattr(g, other)(path, label, *args)


def test_same_spec_version_and_word_lists(data):
    assert data["spec"] == VERSION
    assert data["alnum"] == site_module.ALNUM
    lists = data["word_lists"]
    assert lists["ONE"] == ["only"]
    for name in ("COMPANY_FIRST", "COMPANY_SECOND", "DB_USERS", "FIRST_NAMES", "LAST_NAMES"):
        assert list(getattr(site_module, name)) == lists[name], name


def test_every_generator_vector(data):
    generators: dict[str, Generator] = {}
    wrong = []
    for v in data["generator"]:
        g = generators.setdefault(v["secret"], Generator(v["secret"]))
        got = _call(g, v, data["word_lists"])
        if got != v["expected"]:
            wrong.append(f'{v["call"]}{tuple(v["args"])[:2]} {v["path"]!r} {v["label"]!r}: {got!r} != {v["expected"]!r}')
    assert len(data["generator"]) > 1000
    assert wrong == [], f"{len(wrong)} of {len(data['generator'])} differ, e.g. " + "; ".join(wrong[:3])


def test_every_site_value(data):
    wrong = []
    for case in data["site"]:
        s = FakeSite(Generator(case["secret"]), case["name"], case["key_prefix"])
        for name, expected in case["values"].items():
            got = getattr(s, name)()
            if got != expected:
                wrong.append(f'{case["name"]!r}/{case["key_prefix"]!r} {name}: {got!r} != {expected!r}')
    assert len(data["site"]) > 20
    assert wrong == [], "; ".join(wrong[:5])


def test_every_session_key(data):
    for case in data["session_keys"]:
        assert session_key(case["secret"], case["ip"], case["user_agent"]) == case["expected"], case
    assert len(data["session_keys"]) > 15
