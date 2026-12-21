# Changelog

All notable changes to `sudan94/laravel-snare`. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). The snare-collector image is released with the same
version number.

## [Unreleased]

The first release, planned as 1.0.0.

### Added
- Decoy routes `/.env`, `/backup.sql`, `/config.php.bak` and a fake `/admin/login`, with content
  derived from `SNARE_SECRET` and the path (the same on every request). Hits are logged to `snare_events`.
- Honeytokens: `snare:plant` makes fake API keys with a per-install prefix, stored hashed; a
  middleware logs `honeytoken_used` when one comes back.
- Reflection canaries in decoy content and robots.txt; `canary_reflected` when one comes back.
- robots.txt served by Laravel, listing every decoy under `Disallow`.
- Lite-mode score and timelines: `snare:sessions`.
- `snare:install` (secret, config, migration, nginx snippet) and `snare:check` (finds blocked decoys).
- Full mode: events are also sent, HMAC-signed, to the snare-collector when `SNARE_COLLECTOR_URL` is set.
- Retention (GDPR): `snare:prune` deletes events older than `SNARE_RETENTION_DAYS` (default 30,
  1 to 3650), scheduled daily. The collector deletes its old rows hourly with the same setting.
