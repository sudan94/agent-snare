"""The Python mirror of the decoy generator against docs/decoy-content-spec.md.

Every vector here is copied from the spec, where the PHP tests check the same
values (GeneratorTest.php, CanaryTest.php, FakeSite tests). Step 2 adds a
larger fixture that both sides check.
"""

from __future__ import annotations

import pytest

from app.content.generator import Generator, MissingSecretError
from app.content.session_key import session_key
from app.content.site import ALNUM, FakeSite, slugify

G = Generator("test-secret")


# --- generator: spec "Test vectors" ------------------------------------------

def test_bytes_over_two_blocks():
    assert G.bytes("/.env", "app_key", 40).hex() == (
        "4939902fd22ca3f6127c0b85cbb2ec3c806abb3e36342cd60c1c5ede0d7119787a1c76956054787b")


def test_hex_odd_length():
    assert G.hex("/.env", "db_password", 31) == "d2cf2b86e6643ef0612520e8c48fe76"


def test_base64():
    assert G.base64("/.env", "app_key", 32) == "STmQL9Iso/YSfAuFy7LsPIBquz42NCzWDBxe3g1xGXg="


def test_int_dice_and_full_range():
    assert [G.int("/backup.sql", f"die.{i}", 1, 6) for i in range(5)] == [4, 6, 1, 5, 3]
    assert G.int("/backup.sql", "big", 0, 4294967295) == 3524719545


def test_int_skips_rejected_words():
    # The first word of this stream (4205680761) is >= the limit for 3e9 values, so
    # it must be skipped; a plain modulo would give another number. Checked in PHP.
    assert G.int("/x", "reject.1", 0, 2_999_999_999) == 2887723409


def test_string():
    assert G.string("/config.php.bak", "password", 20, ALNUM) == "BNCk4LsDtyJLqpPhXGKF"
    assert G.string("/config.php.bak", "short", 8, "abc") == "baacacac"


def test_another_secret_gives_other_values():
    assert Generator("other-secret").hex("/.env", "app_key", 16) == "a000bad215c91af7"


def test_same_inputs_same_output_and_no_shared_position():
    assert G.hex("/x", "a", 10) == G.hex("/x", "a", 10)
    assert G.hex("/x", "a", 4) == G.hex("/x", "a", 10)[:4]   # every call starts at the stream start


def test_the_separators_keep_path_and_label_apart():
    assert G.hex("/.en", "vapp_key", 16) != G.hex("/.env", "app_key", 16)


def test_edge_cases():
    assert G.bytes("/x", "a", 0) == b"" and G.hex("/x", "a", 0) == "" and G.string("/x", "a", 0, "ab") == ""
    assert G.int("/x", "a", 7, 7) == 7
    assert G.pick("/x", "a", ["only"]) == "only"
    assert len(G.string("/x", "long", 500, ALNUM)) == 500   # needs several blocks


@pytest.mark.parametrize("call", [
    lambda: G.bytes("/x\0", "a", 1),
    lambda: G.hex("/x", "a\0b", 1),
    lambda: G.bytes("/x", "a", -1),
    lambda: G.int("/x", "a", 5, 4),
    lambda: G.int("/x", "a", 0, 2**32),           # 2^32 + 1 values
    lambda: G.pick("/x", "a", []),
    lambda: G.string("/x", "a", 3, ""),
    lambda: G.string("/x", "a", 3, "ä"),
    lambda: G.string("/x", "a", 3, "a" * 257),
])
def test_invalid_input_is_rejected(call):
    with pytest.raises(ValueError):
        call()


def test_an_empty_secret_is_rejected():
    with pytest.raises(MissingSecretError):
        Generator("")


# --- site values: spec "Shared site values" ----------------------------------

def test_site_values():
    site = FakeSite(G)   # no usable real name: the generated fallback

    assert site.company_name() == "Copperline Works"
    assert site.db_host() == "10.70.114.197"
    assert site.db_user() == "appuser"
    assert site.db_password() == "sts3zl4VQnkuKHaE4s0nAyma"
    assert site.app_key() == "base64:9EopMPPetcZi2tXzTA8zdckiQ3VweWTPqUwBHR1RjWM="
    assert G.int("@site", "users.count", 8, 15) == 9
    assert site.domain() == "copperline-works.internal"
    assert site.db_name() == "copperline_works_prod"
    assert site.app_url() == "https://app.copperline-works.internal"
    assert site.mail_host() == "mail.copperline-works.internal"


def test_only_the_name_depends_on_app_name():
    named = FakeSite(G, "Harbor Parts Co.")
    unnamed = FakeSite(G)

    assert named.company_name() == "Harbor Parts Co." and named.domain() == "harbor-parts-co.internal"
    for value in ("db_host", "db_user", "db_password", "app_key", "redis_host", "redis_password", "mail_password"):
        assert getattr(named, value)() == getattr(unnamed, value)(), value


@pytest.mark.parametrize("name, slug", [
    ("Harbor Parts Co.", "harbor-parts-co"),
    ("Bäckerei Müller", "b-ckerei-m-ller"),       # ASCII-only lowercasing, no transliteration
    ("ÄÖÜ GmbH", "gmbh"),                         # "Ä" is not lowered to "ä": it becomes "-"
    ("  --Acme--  ", "acme"),
    ("R&D (Europe)", "r-d-europe"),
    ("日本", ""),
    # Unicode capitals whose lowercase is ASCII: PHP's strtolower leaves them alone,
    # Python's str.lower() would not. Both values checked against PHP.
    ("İstanbul Bank", "stanbul-bank"),
    ("\u212aiel Labs", "iel-labs"),              # KELVIN SIGN, not "K"
])
def test_slug(name, slug):
    assert slugify(name) == slug


@pytest.mark.parametrize("name, used", [
    ("Harbor Parts Co.", "Harbor Parts Co."),
    ("  Harbor Parts Co.\n", "Harbor Parts Co."),   # PHP trim()
    ("Bäckerei Müller", "Bäckerei Müller"),
    ("A" * 60, "A" * 60),
    ("A" * 61, "Copperline Works"),                   # too long
    ('Evil "Corp"', "Copperline Works"),              # a quote could break the .env decoy
    ("Price $5", "Copperline Works"),
    ("日本", "Copperline Works"),                      # usable characters, but an empty slug
    ("", "Copperline Works"),
    (None, "Copperline Works"),
    ("\u00a0Acme\u00a0", "Copperline Works"),         # PHP trim keeps NBSP, and NBSP isn't allowed
])
def test_which_name_is_used(name, used):
    assert FakeSite(G, name).company_name() == used


@pytest.mark.parametrize("name, prefix", [
    ("Harbor Parts Co.", "hpc_live_"),
    ("Copperline Works", "cw_live_"),
    ("Bäckerei Müller", "bcml_live_"),
    ("X", "app_live_"),
    ("a b c d e f", "abcd_live_"),
])
def test_key_prefix(name, prefix):
    assert FakeSite(G, name).api_key_prefix() == prefix


def test_configured_prefix_wins_only_if_valid():
    assert FakeSite(G, "Harbor Parts Co.", "acme_").api_key_prefix() == "acme_"
    assert FakeSite(G, "Harbor Parts Co.", "bad prefix").api_key_prefix() == "hpc_live_"
    assert FakeSite(G, "Harbor Parts Co.", "nounderscore").api_key_prefix() == "hpc_live_"


def test_internal_api_key():
    assert FakeSite(G, "Harbor Parts Co.").internal_api_key() == "hpc_live_BiUXctyF82Jg14r3X68F5crw43p8WPzc"


def test_every_host_is_internal_and_every_ip_private():
    for name in ("Harbor Parts Co.", None, "Bäckerei Müller"):
        site = FakeSite(G, name)
        for host in (site.domain(), site.mail_host()):
            assert host.endswith(".internal")
        for ip in (site.db_host(), site.redis_host()):
            parts = ip.split(".")
            assert parts[0] == "10" and all(0 <= int(p) <= 255 for p in parts) and int(parts[3]) >= 2


# --- session key: spec "Session key" -----------------------------------------

def test_session_key():
    assert session_key("test-secret", "203.0.113.7", "Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent") == (
        "5cb778ad636466c01b7cc404e9ab3abb")


def test_session_key_missing_values_are_empty_strings():
    assert session_key("test-secret", None, None) == session_key("test-secret", "", "")
    assert session_key("test-secret", "203.0.113.7", None) != session_key("test-secret", "203.0.113.8", None)
