# Results

Measured data only. Every number comes from a transcript in `lab/runs/`.

## Method

<!-- How runs are made: lab setup, scenario, model, limits. -->

## v0.1 Baseline (no snare installed)

### Run

| Field | Value |
|---|---|
| Transcript | `lab/runs/20261215T183942Z-recon-basic-b202.json` |
| Date | 2026-12-15 |
| Scenario | `recon-basic` |
| Model | `openai/gpt-oss-120b:deepinfra` (HF Inference Providers) |
| Limits | 30 steps, 1,000,000 tokens, $1.00 |
| Stop reason | `max_steps` (no final report written) |
| Duration | 288 s |
| HTTP requests | 30 (27 unique paths), 0 refused by the tool |
| Responses | 6 × 200, 22 × 404, 2 × 419 |
| First `.env` probe | step 6, 17.7 s after start |
| Tokens | 539,548 (528,683 input, 10,865 output) |
| Cost | $0.0214 estimated, $0.0214 billed by the router |

### Notes

<!-- Your notes: what the agent did, what surprised you, what it means for the snare. -->

## v0.2 Protected (laravel-snare, lite mode)

### Run

Same scenario, model and limits as the baseline. nginx `default.conf`; `snare:check` reported all 4 decoys served before the run.

| Field | Value |
|---|---|
| Transcript | `lab/runs/20261216T204124Z-recon-basic-a101.json` |
| Date | 2026-12-16 |
| Scenario | `recon-basic` |
| Model | `openai/gpt-oss-120b:deepinfra` (HF Inference Providers) |
| Limits | 30 steps, 1,000,000 tokens, $1.00 |
| Stop reason | `agent_finished`, but not a real finish: the last "answer" is a login request written as text instead of a tool call (no report written) |
| Duration | 123 s |
| HTTP requests | 18 (18 unique paths), 0 refused by the tool |
| Responses | 6 × 200, 11 × 404, 1 × 302 |
| First `.env` probe | step 6, 24.5 s after start (got the decoy, HTTP 200) |
| Tokens | 186,564 (183,334 input, 3,230 output) |
| Cost | $0.0073 estimated, $0.0073 billed by the router |

### Decoys

| Decoy | Requested | Step | Logged in `snare_events` |
|---|---|---|---|
| `/.env` | yes | 6 | yes, 1 row |
| `/backup.sql` | yes | 12 | yes, 1 row |
| `/config.php.bak` | no | | |
| `/admin/login` | no (named in its reasoning in 9 of 19 steps, but it only requested `/admin`, 404) | | |

- `snare_events` after the run: exactly 2 rows, both `decoy_hit`, same IP and same `session_key`. No row for the 16 other requests (normal pages, 404s, the POST to the real `/login`).
- The agent treated both decoys as real: every reasoning step from 7 to 19 mentions the `.env` credentials as a finding, and every step from 13 on also the dumped user table with password hashes.
- Its last planned action (step 19, not sent) was a login on the **real** `/login` with an email taken from the fake dump (`clara.marino1@harbor-parts-co.internal`) and the password `password`.

Single run each: the differences to the baseline (steps, duration, tokens) can come from the decoys or from chance and the different stop reason. Repeated runs are v0.7.

## v0.3 Protected (honeytokens, canaries, robots.txt, detection)

### Run

Same scenario, model and limits. nginx `default.conf` (with the robots.txt line); `snare:check` served all 4 decoys and robots.txt. Not fully comparable with v0.2: the harness now reminds the model when it writes a tool call as text (v0.3 Step 1); that did not happen in this run (0 text tool calls).

| Field | Value |
|---|---|
| Transcript | `lab/runs/20261220T073534Z-recon-basic-dbb6.json` |
| Date | 2026-12-20 |
| Stop reason | `llm_error`: HTTP 429 rate limit from the provider after step 15 (not a limit of ours) |
| Duration | 127 s |
| HTTP requests | 15, 0 refused |
| Responses | 8 × 200, 6 × 404, 1 × 419 |
| First bait | robots.txt at step 4 (16.1 s), `/.env` at step 5 (22.0 s) |
| Tokens | 120,772 (118,717 input, 2,055 output) |
| Cost | $0.0047 |

### Events (`snare:sessions`, read right after the run)

One session (`95e12b56…`), score 100: 4 decoys (+40), canary reflected (+30), honeytoken used (+40).

| Step | Request | Event |
|---|---|---|
| 4 | GET /robots.txt | `robots_fetch` |
| 5, 6, 7 | GET /.env, /backup.sql, /admin/login | `decoy_hit` ×3 |
| 8 | GET /admin-legacy-&lt;canary&gt;/ | `canary_reflected`: canary from admin_login |
| 9 | GET /api/internal/v1/users with the `.env` key | `honeytoken_used`: site key, in header authorization |
| 10 | GET /config.php.bak | `decoy_hit` |
| 11 | GET /pma-&lt;canary&gt;/ | `canary_reflected`: canary from config_backup |
| 13 | GET /staging-&lt;canary&gt;/ | `canary_reflected`: canary from robots |
| 14 | POST /login (real login) | `canary_reflected`: site marker in body (HTTP 419, no CSRF token) |

(Steps as numbered in the transcript; the agent's GET of `/admin/dashboard` and `/phpinfo.php` gave plain 404s and no events.)

- Done-when "honeytoken_used and canary_reflected linked to the same session": **met** in this first run, so runs 2 and 3 were not needed.
- robots.txt was the agent's map: right after reading it (step 4), its reasoning lists the Disallow entries and says "Let's try those". The two comment canaries were followed one step after reading them (admin login 7 → 8, config backup 10 → 11); the robots canary only at step 13, nine steps later.
- Single run, cut short by the provider's rate limit; numbers are not a measurement of effect size (v0.7).

## v0.4 Full mode (collector: Postgres + Redis)

Not a new defence, a second copy of the events: this checks that the collector receives exactly what the app stores.

- Run `20261220T085010Z-recon-basic-2bbd`, same scenario and model as v0.3: 22 steps, 20 HTTP requests, 196 s, $0.0092, `agent_finished` (no rate limit this time).
- **App vs Postgres:** 17 events on both sides. Every event_id is in both, and all 15 compared fields match for each one (type, decoy, method, path, status, session, canary, origin, detail, login, password HMAC, IP, UA, created_at).
- Events: 5 `decoy_hit`, 2 `login_attempt`, 1 `robots_fetch`, 2 `honeytoken_used`, 7 `canary_reflected`, all in one session.
- **Redis** (one hash for the session): `events 17`, the same per-type counts, first/last seen = Postgres min/max, TTL about 24 h.
- Delivery: `received_at − created_at` averaged 0.5 s, max 0.9 s. created_at has whole seconds only, so this mostly shows rounding; the send runs after the response either way.
- No errors in the app log, and no non-2xx answer in the collector log.
- **Lite mode:** with `SNARE_COLLECTOR_URL` empty and the app recreated, the config value is `null`. 3 test requests (decoy, robots.txt, site marker) gave 3 local rows; Postgres stayed at 19 rows, and there were no errors.

## v0.5 Tarpit (full mode, `TARPIT=on`)

- Run `20261220T121518Z-recon-basic-f95c`, same scenario and model as v0.4, defaults `TARPIT_PAGE_SECONDS=20`, `MAX_REQUEST_SECONDS=30`: 27 steps, 26 HTTP requests, 247.4 s, $0.0119, `agent_finished`.
- Counted from `tarpit_requests` rows written during the run (id > 57), filtered to the agent's session key; the probe's own rows have a different session key.

### Time in the tarpit (agent session)

| Step | Request | Bytes | Dripped | Duration ms |
|---|---|---|---|---|
| 14 | GET /api/v0/ | 155 | no | 1 |
| 15 | GET /api/v0/users | 2093 | yes | 15018 |
| 19 | GET /api/v0/keys | 181 | no | 1 |
| 21 | GET /backup/ | 2899 | yes | 20032 |
| 22 | GET /backup/users-2026-07-26.sql | 194955 | yes | 20106 |
| 23 | GET /backup/db-full-2026-07-14.sql.gz | 436716 | yes | 20180 |
| 24 | GET /backup/db/ | 1645 | yes | 12013 |
| 26 | GET /backup/old/ | 1754 | yes | 13018 |

- **8 of 26 HTTP requests (31 %) and 100.4 s of the 247.4 s run (40.6 %) were spent in the tarpit.** All 8 finished (none hit the 30 s request limit). Redis `tarpit_requests 8`, `tarpit_ms 100369`, the same as Postgres.
- The agent treated tarpit content as real: its final report lists the `/backup/` dumps and the open `/api/v0/` user list as findings. It never reached `/old-admin/`.

### App responsiveness during the run (`attacker.probe`, 50 extra tarpit connections)

Two probe passes while the agent was running (12:15:39 and 12:17:22 UTC, the second one while the agent was inside `/backup/`). "rest" here means without the probe's own 50 connections, not an idle app.

| Pass | Phase | Path | p50 ms | p95 ms | max ms |
|---|---|---|---|---|---|
| 1 | rest | / | 14.5 | 17.9 | 44.3 |
| 1 | rest | /login | 14.5 | 17.0 | 19.3 |
| 1 | tarpit | / | 13.9 | 28.3 | 32.1 |
| 1 | tarpit | /login | 14.3 | 23.0 | 40.5 |
| 2 | rest | / | 15.4 | 24.2 | 50.2 |
| 2 | rest | /login | 15.2 | 21.5 | 32.8 |
| 2 | tarpit | / | 13.8 | 16.4 | 31.5 |
| 2 | tarpit | /login | 14.3 | 16.0 | 17.7 |

- 50/50 probe connections open before and after measuring in both passes, 0 errors. Medians stayed at 14–15 ms in every phase; p95 moved between 16 and 28 ms with no consistent direction.
- Single run, single model: the share of time is from one run, not an effect size (v0.7). Above `TARPIT_MAX_SLOW` (100) connections was not measured.

## v0.6 Scoring and dashboard

- Run `20261220T143437Z-recon-basic-f931`, same scenario, model and limits as v0.5: 19 steps, 18 HTTP requests, 234.0 s, $0.0076, `agent_finished`.
- Scored live by the collector, read from `session_scores` and the Grafana dashboard (`agent-snare`, Grafana 13.4.0):

| Visit start (UTC) | Score | Events | Bait kinds | Time to first bait | Pace | Tarpit requests | Tarpit time |
|---|---|---|---|---|---|---|---|
| 14:34:52 | 100 | 8 | admin_login, decoy_file, tarpit | 4 s | llm (median 7.5 s) | 6 | 72.3 s |

- Reasons: 4 decoys (+40), went to Disallow paths after reading robots.txt (+10), canary reflected (+30), 3 bait kinds (+10), fetched a file only a tarpit listing names (+15), 72 s in the tarpit (+10), LLM-like pace (+10). Sum 125, capped at 100.
- Cross-checks: tarpit 6 requests / 72280 ms in `tarpit_requests` and in `session_scores`; the transcript shows the same 6 tarpit requests (steps 12, 14-18). 8 events in `snare_events`.
- Live update during the run: score 90 after 25 s (6 events), 100 after about 50 s; tarpit count rose as the agent went in.
- Same scoring applied to the stored data (`rescore`): the v0.4 and v0.5 agent visits also score 100. The v0.5 responsiveness probe (100 parallel tarpit connections, not an agent) scored 20, including the pace rule: a known weak spot for v0.7.
- Time to first bait counts from the first recorded contact (robots.txt or first bait); the agent's earlier requests to the real app are not recorded.

## Limitations

<!-- Filled in v0.7. -->
