# Decoy content generator: specification (snare/v1)

Laravel (`packages/laravel-snare/src/Content/Generator.php`) and the Python collector (`services/collector/app/content/`) must produce **byte-for-byte identical** decoy values for the same secret, path and label. Inconsistent decoys give a honeypot away. This document is the shared definition. Change the code on both sides together, or bump the version string.

## Inputs

| Input | Type | Meaning |
|---|---|---|
| `secret` | byte string | `SNARE_SECRET`, used as its raw UTF-8 bytes (no base64 decoding, no trimming). Must not be empty. |
| `path` | UTF-8 string | The decoy path exactly as configured, for example `/.env`. No normalisation: `/.env` and `/.env/` are different. |
| `label` | UTF-8 string | Names one field inside a decoy, for example `db_password`. Each field uses its own label. A field that needs several values uses numbered labels (`user.0`, `user.1`). |

`path` and `label` must not contain the byte `0x00`. Implementations reject them.

## The byte stream

For one `(secret, path, label)` there is one endless byte stream, built from 32-byte blocks:

```
block_i = HMAC-SHA256(key = secret,
                      msg = "snare/v1" || 0x00 || path || 0x00 || label || 0x00 || uint32_be(i))

stream  = block_0 || block_1 || block_2 || ...       (i = 0, 1, 2, ...)
```

- `||` is byte concatenation; strings are UTF-8.
- `uint32_be(i)` is the block counter as 4 bytes, big-endian.
- The `0x00` separators keep the encoding unambiguous: without them, path `/.en` + label `vapp_key` would hash the same as path `/.env` + label `app_key`.
- `"snare/v1"` is a domain separator and version. Changing it changes every decoy.

Every helper below starts reading at the start of the stream. Helpers never share a stream position: two calls with the same inputs return the same value.

## Helpers

| Helper | Definition |
|---|---|
| `bytes(n)` | The first `n` bytes of the stream. |
| `hex(n)` | Lowercase hex of `bytes(ceil(n / 2))`, cut to `n` characters. |
| `base64(n)` | Standard base64 (RFC 4648 alphabet `A–Z a–z 0–9 + /`, with `=` padding) of `bytes(n)`. |
| `int(min, max)` | `range = max − min + 1`, which must be 1 to 2^32. `limit = floor(2^32 / range) × range`. Read the stream as consecutive big-endian uint32 words `w` (bytes 0–3, 4–7, …). Return `min + (w mod range)` for the first `w < limit`; skip the others (rejection sampling, so no modulo bias). |
| `pick(list)` | `list[int(0, len(list) − 1)]`. The list must be non-empty, and its order is part of the output. |
| `string(n, alphabet)` | `alphabet` is 1 to 256 ASCII characters; `size = len(alphabet)`, `limit = floor(256 / size) × size`. Read the stream one byte `b` at a time; for each `b < limit`, append `alphabet[b mod size]`; skip the others. Stop after `n` characters. |

Word lists used by `pick` (fake names, hostnames, …) are part of the output too. They live in the decoy code and must be mirrored exactly, in the same order.

## Shared site values (path `@site`)

Values that several decoys share (company name, DB host and password, APP_KEY, …) use the fixed path `@site` instead of a decoy path, so every decoy tells the same story. `@site` cannot clash with a real decoy path, because decoy paths start with `/`.

The labels, ranges and word lists are defined in `packages/laravel-snare/src/Decoys/FakeSite.php` and `SqlDump.php`. A mirror must copy them exactly. Reference values for secret `test-secret`:

| Value | Derivation | Expected |
|---|---|---|
| company name (fallback only, see below) | `pick("company.first", COMPANY_FIRST)` + space + `pick("company.second", COMPANY_SECOND)` | `Copperline Works` |
| DB host | `"10." int("db_host.b",0,255) "." int("db_host.c",0,255) "." int("db_host.d",2,254)` | `10.70.114.197` |
| DB user | `pick("db_user", DB_USERS)` | `appuser` |
| DB password | `string("db_password", 24, ALNUM)` | `sts3zl4VQnkuKHaE4s0nAyma` |
| APP_KEY | `"base64:" + base64("app_key", 32)` | `base64:9EopMPPetcZi2tXzTA8zdckiQ3VweWTPqUwBHR1RjWM=` |
| user rows in the dump | `int("users.count", 8, 15)` | `9` |

**Company name.** The decoys use the app's real `APP_NAME`, trimmed, if it matches `^[\p{L}\p{N} .,&()-]{1,60}$` (Unicode letters and digits, space, `. , & ( ) -`) and its slug is not empty. Otherwise they use the generated fallback above. The other values do not depend on the name.

**Slug** (used for the domain `<slug>.internal` and the DB name `<slug with - replaced by _>_prod`): lowercase the name with ASCII-only lowercasing (`strtolower`: `Ä` stays `Ä`), replace every run of characters outside `a-z0-9` with `-`, then trim `-` at both ends. There is no transliteration: `Bäckerei Müller` becomes `b-ckerei-m-ller`.

Safety rule for all generated content: every hostname ends in `.internal` (reserved for private use, never resolvable on the internet), and every IP address is in `10.0.0.0/8`. Credentials for real third-party services are never generated.

## Test vectors

Computed with an independent Python implementation of this spec. The PHP tests (`tests/GeneratorTest.php`) check them, and the Python collector must pass them too.

Alphabet `ALNUM` = `ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789`.

| secret | path | label | call | expected |
|---|---|---|---|---|
| `test-secret` | `/.env` | `app_key` | `bytes(40)` as hex | `4939902fd22ca3f6127c0b85cbb2ec3c806abb3e36342cd60c1c5ede0d7119787a1c76956054787b` |
| `test-secret` | `/.env` | `db_password` | `hex(31)` | `d2cf2b86e6643ef0612520e8c48fe76` |
| `test-secret` | `/.env` | `app_key` | `base64(32)` | `STmQL9Iso/YSfAuFy7LsPIBquz42NCzWDBxe3g1xGXg=` |
| `test-secret` | `/backup.sql` | `die.0` … `die.4` | `int(1, 6)` each | `4, 6, 1, 5, 3` |
| `test-secret` | `/backup.sql` | `big` | `int(0, 4294967295)` | `3524719545` |
| `test-secret` | `/config.php.bak` | `password` | `string(20, ALNUM)` | `BNCk4LsDtyJLqpPhXGKF` |
| `test-secret` | `/config.php.bak` | `short` | `string(8, "abc")` | `baacacac` |
| `other-secret` | `/.env` | `app_key` | `hex(16)` | `a000bad215c91af7` |
| `test-secret` | `/x` | `reject.1` | `int(0, 2999999999)` | `2887723409` (the first word, 4205680761, is rejected) |

The `bytes(40)` vector covers two blocks (32 + 8 bytes), so it also checks the block counter.

### Shared fixture (v0.5)

`packages/laravel-snare/tests/fixtures/content-vectors.json` holds about 1,650 generator vectors (every helper, Unicode and long paths, rejection cases), the word lists, the site values for 23 app names and prefixes, and 20 session keys. `tests/SharedVectorsTest.php` generates it from the PHP code and fails if the committed file differs; the collector's `tests/test_shared_vectors.py` checks the same file (mounted by its `compose.test.yml`). A change to either implementation without the other fails a test. Regenerate it only for an intended change, together with this spec and the Python mirror.

Slug cases where a naive port differs (checked in the fixture): `İstanbul Bank` → `stanbul-bank`, `Kiel Labs` with the Kelvin sign U+212A → `iel-labs` (PHP's `strtolower` lowercases A–Z only).

## Session key

Groups requests from one visitor. Not part of the generator stream:

    session_key = lowercase hex of HMAC-SHA256(secret, "snare/session" 0x00 ip 0x00 user_agent), first 32 characters

`ip` is the client IP as the app sees it (string form, e.g. `203.0.113.7`); a missing user agent is the empty string. Stored with every event, so it must never change.

## Canaries (per session and location)

    BASE32   = "abcdefghijklmnopqrstuvwxyz234567"      (RFC 4648, lowercase)
    head     = string(path "@canary",     label location + ":" + session_key, 6, BASE32)
    tail     = string(path "@canary-mac", label head,                         6, BASE32)
    canary   = head + tail                                                    (12 characters)

Locations: `robots`, `admin_login`, `config_backup`. A candidate is a canary of this install if it is exactly 12 characters from BASE32 and its last 6 equal `tail(first 6)` (constant-time compare). This needs no stored state; finding *which* session received a canary from another session needs the events table.

Accepted tell: two visitors (different IP or user agent) see different canaries in the same decoy.

## Honeytoken API key

    prefix  = configured prefix if it matches ^[A-Za-z0-9_]{2,19}_$
              else: first character of each "-"-separated word of the slug, at most 4;
                    if that gives fewer than 2 characters: "app"; then + "_live_"
    key     = prefix + string(path "@site", label "internal_api_key", 32, ALNUM)

The same key appears in every decoy that shows an API key. Keys from `snare:plant` share the prefix but are random and stored only as a hash.

### Vectors (secret `test-secret`)

| Input | Expected |
|---|---|
| session key, ip `203.0.113.7`, user agent `Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent` | `5cb778ad636466c01b7cc404e9ab3abb` |
| canary, that session, `robots` | `c4mhxtjksyli` |
| canary, that session, `admin_login` | `mwrzesclsqm2` |
| canary, that session, `config_backup` | `kwbdv6tqniuj` |
| canary, session of ip `203.0.113.8` + user agent `curl/8.0`, `robots` | `cqy4jhpfdyou` |
| prefix: `Harbor Parts Co.` / `Copperline Works` / `Bäckerei Müller` / `X` / `a b c d e f` | `hpc_live_` / `cw_live_` / `bcml_live_` / `app_live_` / `abcd_live_` |
| key for `Harbor Parts Co.` | `hpc_live_BiUXctyF82Jg14r3X68F5crw43p8WPzc` |

Checked by `tests/CanaryTest.php`.

## Tarpit pages (collector only, v0.5)

Served only by the Python collector (`services/collector/app/tarpit/pages.py`). Laravel doesn't serve them, so they aren't part of the shared fixture, but they use the same stream, keyed by the request path, so every visitor sees the same page.

- **Prefixes:** `/backup/` and `/old-admin/` are nginx-autoindex-style HTML listings; `/api/v0/` is JSON. A path without the trailing slash (`/backup`) answers 301 to the slash form.
- **Valid paths:** at most 512 characters, segments of `[A-Za-z0-9._-]{1,64}`, no `.`/`..` segments, no `//`. Anything else is a quick 404 that echoes nothing.
- **Folders** (`children(path)`):
  - `/backup/` starts with 3–6 consecutive month folders ending at the anchor month (`ANCHOR` = 2026-12-01).
  - Then `int(path,"dirs.count",2,6)` folder names are picked (`dir.<i>`) from the word list for that depth: `BACKUP_TOP_DIRS` / `OLD_ADMIN_DIRS` at the top, `DEEP_DIRS` below.
  - Every folder has at least 2 sub-folders, so the tree never ends.
- **Files:** `int(path,"files.count",6,16)` names from templates (`file.<i>`). Dates come from `file.<i>.date`: 0–364 days before `ANCHOR`, or a day in the month when the folder is a `YYYY-MM` folder.
  - The listed size is `file_size(path)`, an `int(path,"size",…)` with a range per extension. The file body (Step 3b) has exactly that many bytes.
- **Modification times:**
  - A name with a date → that day, 01:00–04:59.
  - A month folder → a day in that month, not after `ANCHOR`.
  - A monthly file → the 1st of the next month.
  - Anything else → `mtime.*` labels within the year before `ANCHOR`.
- **API:**
  - `/api/v0/` lists the endpoints.
  - `/api/v0/keys` shows the site's internal API key (the same honeytoken the Laravel decoys leak).
  - `/api/v0/{users,orders,invoices,exports}?cursor=<16 hex>` returns 15–20 records and `next` = `hex(key,"next",16)`, endless.
  - `/{collection}/{id}` returns the same record that a list page shows for that id.
- **Drip:** each page is `head` + `items` + `tail`. The server sends `head` at once and `items` one at a time.

### Tarpit file bodies (`app/tarpit/files.py`)

- **When a file exists:** only when its folder's listing shows it; any other file name is a 404.
- **Size, time and headers:**
  - The body is exactly `file_size(path)` bytes.
  - `Last-Modified` is the listing's modification time.
  - `ETag` is `"<mtime hex>-<size hex>"`, like nginx.
  - The body is served as chunks of 4096 characters (the drip unit).
- **Formats:**

  | Name | Content | How it reaches its size |
  |---|---|---|
  | `*.sql` | mysqldump of `users` (or `orders` if the name says so), one `INSERT` per row, ids 1, 2, ...; bcrypt-shaped password hashes that hash nothing | Whole rows, then one `-- ----` comment line, then the footer with `Dump completed on <mtime>` |
  | `*env*.bak` | Laravel `.env` with the FakeSite values, plus commented "previous" DB passwords | Whole rows, then one `# ----` line |
  | other `*.bak` / `*.old` | PHP `$config` array with the FakeSite values and a list of admin e-mails | Whole rows, then one `        // ----` line inside the list |
  | `*.csv` | `id,name,email,role,created_at` rows | Cut at the size |
  | `access-*.log` | nginx combined log of `/old-admin/` pages, 10.x addresses, covering the month in the name | Cut at the size |
  | other `*.log` | Laravel-style log: a dump log covers the hour before its time; an app log covers its day | Cut at the size |
  | `*.txt` (phpinfo) | phpinfo text: environment with the FakeSite values, then `Core` directives; the size range is below the full text, so nothing repeats | Cut at the size |
  | `*.gz` / `*.zip` | A real gzip header (with the inner file name and mtime) or zip local header, then generator bytes (`body` label); not a valid archive | Exact |

- **Values:** the configs, `.env` and phpinfo carry the same FakeSite values as the Laravel decoys. That includes the site's internal API key, so using it is detected as `honeytoken_used`.
- **Timestamps:** within a file they rise and never pass the file's modification time.
- **Content type:** text formats are served as `text/plain; charset=utf-8`, archives as `application/octet-stream` (`.zip`: `application/zip`). Real nginx would send `application/octet-stream` for `.sql`/`.bak`/`.log`, but many agent tools (our lab harness too) don't show bodies with a binary content type, so the bait would never be read.
