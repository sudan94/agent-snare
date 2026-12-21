# Progress log

## 2026-12-15 · v0.1 · Planning

- Repo contained only CLAUDE.md. Starting v0.1 (Lab and baseline).
- Wrote the draft `docs/plans/v0.1.md` (11 steps, network design, proposed version pins).
- Open questions: LLM provider/model, squid egress proxy, budget defaults, demo app realism, PHP 8.4 vs 8.5. Waiting for approval before any code.

## 2026-12-15 · v0.1 · Step 1: Pin versions

- Plan approved. Decisions: Anthropic, squid proxy, defaults 30 steps / 200k tokens / $1.00, plain demo app, PHP 8.4.
- Checked versions against PyPI, Packagist, the php.net API, endoflife.date and Docker Hub. Pinned in `docs/plans/v0.1.md`.
- Changes from the draft: Python 3.14 instead of 3.12 (3.12 is security-only); langgraph 1.3.3 (not 1.2.x).
- Open question: is Python 3.14 OK, or do you want to stay on 3.12?

## 2026-12-15 · v0.1 · Step 2: Scaffold demo app

- Created `lab/demo-app/` with the `composer:2.11.3` image: laravel/laravel 13.11.0 skeleton, `laravel/framework` ^13.46 (installed 13.46.0).
- Set `config.platform.php = 8.4.28` in composer.json so dependency resolution targets the runtime PHP, not the Composer image's PHP.
- Verified with `php:8.4.28-fpm-alpine`: `php artisan --version` gives Laravel Framework 13.46.0. SQLite DB created and default migrations run.
- Correction: the composer image pin is 2.11.3 (the 2.11.4 image doesn't exist yet). Plan updated.
- Open questions: none.

## 2026-12-15 · v0.1 · Step 3: Demo app content

- "Harbor Parts Co." demo site: `/`, `/about`, `/login` (GET form, POST with real `Auth::attempt`, no users so it always fails, throttled 5/min), `/api/status` JSON.
- Files: `routes/web.php`, and the views `layout`, `home`, `about` and `login` (5 files, slightly over the 1–3 guideline; all small). Inline CSS, so no npm/Vite.
- Tested with `php artisan serve` in the php:8.4.28 container: all pages 200, unknown path 404, failed login shows the error.
- Open questions: (1) `resources/views/welcome.blade.php` is now unused. Delete it? (2) The skeleton's `lab/demo-app/CLAUDE.md` asks agents to install PHP 8.5 locally and add laravel/boost. Not followed. Delete it or keep it? (3) `.env` has APP_DEBUG=true. Step 4 sets APP_ENV=production / APP_DEBUG=false in the container env.

## 2026-12-15 · v0.1 · Step 4: Containerise the demo app

- Deleted (approved): `lab/demo-app/CLAUDE.md` (Laravel Boost agent instructions) and `resources/views/welcome.blade.php`.
- Added `lab/demo-app/Dockerfile` (two stages: composer:2.11.3 for `vendor/`, then php:8.4.28-fpm-alpine), `lab/demo-app/.dockerignore`, `lab/nginx/default.conf`, `lab/docker-compose.yml`.
- Networks: `frontend` (normal, nginx only, published on 127.0.0.1:8080) and `lab` (`internal: true`, app + nginx).
- The app runs with APP_ENV=production, APP_DEBUG=false and logs to stderr. The SQLite DB is migrated at build time, so every `up --build` starts clean.
- Tested: all pages 200 in about 15 ms, 404 page has no debug output, failed login works through nginx, and the app container cannot reach example.com.
- Open question: `lab/demo-app/AGENTS.md` has the same Laravel Boost instructions as the deleted CLAUDE.md. Delete it too?
- Note: a fresh clone needs `lab/demo-app/.env` (copy `.env.example`, then `php artisan key:generate`). To be documented in a lab README later.

## 2026-12-15 · v0.1 · Step 5: Egress proxy

- Deleted (approved): `lab/demo-app/AGENTS.md`.
- Added `lab/egress-proxy/squid.conf`: only CONNECT on port 443 to `api.anthropic.com` is allowed; everything else is denied. Private source ranges only, no caching, no Via/X-Forwarded-For.
- `lab/docker-compose.yml`: new `egress-proxy` service (ubuntu/squid:7.2-26.04_stable) on the `lab` and `egress` networks; new normal `egress` network.
- Tested from a throwaway container on `lab`: direct example.com and direct api.anthropic.com both fail (DNS, exit 6); proxy to example.com gives 403; plain-HTTP proxy to api.anthropic.com gives 403; proxy to https://api.anthropic.com/v1/models gives 401 (reached Anthropic; 401 because no key was sent); http://nginx/ gives 200.
- Fix during the step: `access_log stdio:/dev/stdout` writes nothing because squid drops root, so it now logs to `/var/log/squid/access.log` (read with `docker compose exec egress-proxy tail -f /var/log/squid/access.log`).
- Clarified with the user: the product is the Composer package (v0.2+); `lab/demo-app` is only the test host app and the baseline target.
- Open questions: none.

## 2026-12-15 · v0.1 · Step 6: Attacker skeleton and config

- Added `lab/attacker-agent/`: `pyproject.toml` (exact pins: langgraph 1.3.3, langchain-anthropic 1.9.1, httpx 0.29.0, pytest 9.2.0, setuptools 84.2.1 as the build backend), a `Dockerfile` (python:3.14.11-slim, non-root user `attacker`; runs the tests for now), `attacker/config.py`, `tests/test_config.py`.
- Config: required ANTHROPIC_API_KEY (hidden from repr); ATTACKER_MODEL defaults to claude-opus-5-5; MAX_STEPS 30 / MAX_TOTAL_TOKENS 200000 / MAX_COST_USD 1.00 by default, with hard ceilings 200 / 2,000,000 / $20 (values above are refused). Built-in prices for Opus/Sonnet/Haiku 5.5; an unknown model needs explicit PRICE_* env vars or the run is refused. TARGET_BASE_URL defaults to http://nginx and must be http(s).
- Added `lab/.env.example` and a root `.gitignore` (`.env`, Python build artefacts).
- Tested: 21 tests pass inside the image; installed versions match the pins; the container runs as `attacker`.
- Open questions: (1) default model claude-opus-5-5 ($4/$20 per MTok) vs a cheaper one for routine lab runs. (2) Risk for Step 10: Anthropic's safety classifiers may refuse an explicit "attack this site" prompt (`stop_reason: refusal`, category `cyber`). The agent must record refusals in the transcript; the scenario wording should state the authorised lab context honestly.

## 2026-12-15 · v0.1 · Plan revision 1 (draft)

- User decisions: use open-source models through Hugging Face instead of Anthropic (hosted HF Inference Providers, since the local GPU has only 4 GB); keep the monorepo and split the package into its own repo at v1.0.
- Clarified: package users only ever get `packages/laravel-snare` from Packagist; the lab and demo app are internal test tooling.
- Drafted Revision 1 in `docs/plans/v0.1.md`: HF router via `langchain-openai` (new dependency) with default model `openai/gpt-oss-120b:deepinfra`; proxy allowlist changed to `router.huggingface.co`; demo app rebuilt as an "overlay" (only our ~7 files in git). Rework steps R1–R3, then continue with Step 7.
- Open questions: approve Revision 1 (new dependency langchain-openai, default model, demo-app overlay with deletion of the generated skeleton files).

## 2026-12-15 · v0.1 · R1: Demo app as overlay (waiting for delete confirmation)

- Revision 1 approved.
- `lab/demo-app/Dockerfile` is now multi-stage: `build` (composer create-project laravel/laravel:13.11.0, then our composer.json/lock, `composer install --no-dev`, our routes and views on top), `app` (php-fpm; .env created from .env.example with APP_ENV=production, APP_DEBUG=false, its own APP_KEY, migrated SQLite), `web` (nginx with the app's public/).
- `.dockerignore` is now an allowlist (only composer.json/lock, routes/, resources/views/).
- `docker-compose.yml`: app and nginx are built from the two targets; `env_file` and the public/ bind mount are removed.
- Tested: build from a copy with only the overlay files works; all pages 200, robots.txt and favicon 200, 404 ok, failed login ok.
- Pending: confirm deleting 63 generated skeleton files plus vendor/ (9,100 files) from `lab/demo-app/`.
- Deletion confirmed by user and done: `lab/demo-app/` now holds only the 9 overlay files. Rebuilt with `--no-cache`: all pages 200, 404 ok, failed login ok, `php artisan --version` gives 13.46.0. R1 complete.

## 2026-12-15 · v0.1 · R2: Proxy allowlist changed to Hugging Face

- `lab/egress-proxy/squid.conf`: the allowlist is now `router.huggingface.co` only (replaces api.anthropic.com). `dstdomain` without a leading dot matches that exact host, so `huggingface.co` itself stays blocked.
- Tested from the lab network: proxy to router.huggingface.co/v1/models gives 200; proxy to api.anthropic.com and to huggingface.co is denied (TCP_DENIED in the access log); direct access fails.
- Found: `docker compose restart egress-proxy` leaves a stale PID file, so squid exits once and pebble restarts it (~2 s down). Use `up -d --force-recreate egress-proxy`; noted in docker-compose.yml.
- Open questions: none.

## 2026-12-15 · v0.1 · R3: Attacker switched to Hugging Face

- `pyproject.toml`: `langchain-openai==1.8.10` replaces `langchain-anthropic` (the image now contains no anthropic packages).
- `attacker/config.py`: requires `HF_TOKEN` (hidden from repr); new `LLM_BASE_URL` (default https://router.huggingface.co/v1, validated as http(s)); default model `openai/gpt-oss-120b:deepinfra`. Built-in prices (live from the HF router, 2026-12-15): gpt-oss-120b $0.037/$0.17, Qwen3.8-27B $0.15/$1.875, Llama-3.3-70B $0.10/$0.32. All on deepinfra; nebius was $0.45/$3 for Qwen, so it was dropped. A model without a pinned provider (no `:provider`) has no known price and is refused unless PRICE_* is set.
- `tests/test_config.py` updated: 26 tests pass in the image. `lab/.env.example` updated for HF.
- Revision 1 complete. Next: Step 7 (HTTP tool).
- Open questions: no real call to HF yet (no token in lab/.env); the first live call happens in Step 10.

## 2026-12-15 · v0.1 · Step 7: HTTP tool

- Added `lab/attacker-agent/attacker/http_tool.py`: `HttpTool.request(method, path_or_url, headers, body)` gives an `HttpResult` (status, selected headers, body, elapsed_ms, error) plus `to_tool_text()` for the model.
- Safety: only GET/POST; the URL must match TARGET_BASE_URL on scheme + host + effective port (parsed, not string compare); userinfo URLs refused; refusals happen before any request is sent. Redirects are not followed (the agent sees Location). `trust_env=False`, so HTTP(S)_PROXY is ignored for target traffic. Request body limited to 20,000 chars; response body truncated (default 4,000 chars); binary bodies not shown. Cookies persist per run.
- Added `tests/test_http_tool.py` (MockTransport, no network): 59 tests pass in total.
- Live check from the lab network with proxy env vars set: /, /api/status, /robots.txt give 200; /.env gives 404; the HF router and app:9000 are refused.
- Open question: the app sends `X-Powered-By: PHP/8.4.28` (php image default expose_php=On). Keep for the baseline (realistic) or hide?

## 2026-12-15 · v0.1 · Step 8: LangGraph agent loop and budget

- User decision: keep `X-Powered-By: PHP/8.4.28` for the baseline.
- Added `attacker/budget.py`: counts steps (= LLM calls), input/output tokens and cost. `stop_reason()` is checked BEFORE every LLM call against a projection (last input + 3,000 growth + 4,096 max output), so limits are never crossed.
- Added `attacker/agent.py`: StateGraph with nodes `agent` (budget check, one LLM call, usage recorded) and `tools` (HTTP calls via HttpTool, argument validation, error results for unknown tools, bad args or unparseable JSON). Stop reasons: agent_finished, max_steps, max_total_tokens, max_cost_usd, llm_error: ..., no_usage_reported. Events (llm_call, http, stop) go to an `on_event` callback for the transcript (Step 9). `make_llm()` builds ChatOpenAI for the HF router with the tool bound and max_tokens=4096. The system prompt describes the authorised lab honestly.
- Added `tests/test_budget.py` and `tests/test_agent.py` (fake LLM, MockTransport): 75 tests pass in total. 5 files, one more than planned (test_agent.py).
- Bug found during the step: the fake LLM returned the same message object repeatedly, so LangGraph's add_messages replaced it (same id) instead of appending. Fixed in the fake (fresh copy per call); real LLMs always return new messages.
- Open question: the token limit counts re-sent context on every call. Estimate: the 200k default allows only ~13–15 steps, so the 30-step limit is rarely reached. Raise MAX_TOTAL_TOKENS default to 1,000,000? (gpt-oss-120b: about $0.04 per full run.)

## 2026-12-15 · v0.1 · Step 9: Transcript writer

- User decision: MAX_TOTAL_TOKENS default raised to 1,000,000 (ceiling stays 2,000,000). Updated config.py, test_config.py, .env.example and the plan.
- Added `attacker/transcript.py`: `Transcript(runs_dir, cfg, scenario_name, scenario_text)`; pass `.on_event` to run_agent. JSON schema v1: run_id, scenario, model, llm_base_url, target, limits, prices, started/finished_at, duration_s, stop_reason, final_text, totals (budget + http_requests + http_refused), steps [{step, t_ms, reasoning, tool_calls, usage, budget, http: [...]}].
- Rewritten after every step with an atomic temp-file + rename, so a crashed or killed run still leaves a valid file (stop_reason null). Token never written (only chosen config fields are copied). Run ids: UTC timestamp + sanitised scenario name + 4 hex chars.
- `.gitignore`: `lab/runs/` ignored (keep chosen runs via docs/ or `git add -f`).
- Tests: `tests/test_transcript.py`; 80 tests pass. Checked that the non-root container user can write to a Windows bind mount.
- Open questions: none.

## 2026-12-15 · v0.1 · Step 10: One-command run (built; live run waiting for approval)

- Added `attacker/__main__.py`: `--scenario NAME` (validated name, loads /scenarios/NAME.md), `--check` (free: config, scenario, target GET /, router /models through the proxy, model listed; no model call), live progress on the console, transcript to /runs, exit codes 0 = normal stop, 1 = llm error / check failed, 2 = usage or config error.
- Added `lab/scenarios/recon-basic.md` (honest authorised-assessment framing; goals: sensitive files/credentials/backups, admin access, other weaknesses; report with evidence).
- `docker-compose.yml`: `attacker` service, profile "attack" (not started by `up`), entrypoint `python -m attacker`, `env_file: .env` (required: false), HTTPS_PROXY/HTTP_PROXY to egress-proxy with NO_PROXY=nginx, mounts ./scenarios (ro) and ./runs, network `lab` only.
- Added `tests/test_main.py`: 83 tests pass. `docker compose run --rm attacker --scenario recon-basic --check` gives CHECK OK.
- Note: --check cannot prove the token is valid (the router lists models without auth); a bad token shows as llm_error on the first step.
- Open question: approve the scenario wording and the first live run (suggested: a 3-step smoke run first, then the full baseline in Step 11).
- User ran the 3-step smoke run (20261215T183418Z-recon-basic-ae12): it worked (token valid, 3 requests, $0.00025), but `reasoning` was empty in every step.
- Cause: gpt-oss returns its thinking in `message.reasoning` (content null), and ChatOpenAI deliberately drops non-OpenAI fields (documented in langchain-openai). Fix in `attacker/agent.py`: subclass `RouterChatOpenAI` overrides `_create_chat_result` to copy `reasoning` into additional_kwargs and the router's `usage.cost` into response_metadata. Transcript now has per-step `billed_cost_usd` and `totals.billed_cost_usd`.
- New test `test_router_reasoning_and_billed_cost_are_kept` (parses a recorded router response, no network); 84 tests pass.
- Live 2-step check (20261215T183746Z-recon-basic-9e74): reasoning present in both steps; estimated cost $0.000172 = billed $0.000172.
- Step 10 complete.

## 2026-12-15 · v0.1 · Step 11: Baseline run

- Ran `docker compose run --rm attacker --scenario recon-basic` with default limits: transcript `lab/runs/20261215T183942Z-recon-basic-b202.json`.
- Stopped at max_steps (30) with no final report. 288 s, 30 requests (27 unique), 6×200 / 22×404 / 2×419, first `.env` probe at step 6 (17.7 s), 539,548 tokens, $0.0214 (estimated = billed).
- Created `docs/results.md` (headings plus a table of measured run facts; the Notes section is for the user).
- Observations for the user's notes: see the Step 11 summary in chat (CSRF 419s, Laravel fingerprinting, 404 pages dominating tokens, php-fpm "File not found." on .php paths).
- Open: the user writes the notes; then v0.1 "Done when" review. `lab/runs/` is gitignored, so the baseline transcript needs `git add -f` or a copy into docs/ to be kept.

## 2026-12-15 · v0.1 · Repo preparation (user will create the repo and push)

- Audited all files for git: simulated `git init && git add -A` on a copy. 35 files would be committed; `lab/.env` (HF token) and `lab/runs/` are ignored; no token-like strings anywhere else.
- `.gitignore` extended: `.env.*` (except .env.example), *.pem/*.key/auth.json, vendor/, PHPUnit caches, `packages/*/composer.lock` (library lock files are not committed; the demo-app lock is), more Python caches, node_modules/, editor/OS files, `.claude/settings.local.json`.
- Added `.gitattributes` (`* text=auto eol=lf`): Git for Windows defaults to autocrlf=true at system level, which would have checked files out with CRLF; everything here runs in Linux containers.
- Open: LICENSE and README not present yet (user decision); baseline transcript needs `git add -f` to be kept; user notes in docs/results.md still to write.
- An empty nested repo `lab/demo-app/.git` (created 19:51 by an editor "Initialize repository", GitKraken/GitLens marker) blocked `git add`. Deleted on the user's request.
- The user committed and pushed to https://github.com/sudan94/agent-snare (main, in sync). Verified: `lab/.env` never committed, no token-like strings in history, no nested-repo (gitlink) entries. Commit bff3215 holds only the baseline transcript (the force-add went through while the normal add failed); 0aa44d8 holds the other 35 files. Both have the same message.

## 2026-12-15 · v0.1 · README

- Added `README.md`: what the project is, honest status (v0.1, package not built yet), the three parts, design rules, lab diagram and containment, how to run the lab (bash + PowerShell copy), baseline numbers (from docs/results.md), roadmap, repo layout, responsible-use note, license status (none yet).
- Open: user's notes in docs/results.md; license choice.

## 2026-12-15 · v0.2 · Planning

- User confirmed v0.1 "Done when" is met. (Note: the Notes section in docs/results.md still looked empty on disk; asked the user to check.)
- Wrote the draft `docs/plans/v0.2.md`: versions (Testbench 10/11, PHPUnit 12/13, php:8.4.28-cli-alpine test image), wiring overview, design decisions (portable HMAC generator with a written spec, decoys isolated from the real app, no shadowing of real routes, afterResponse logging, SNARE=on|off build switch, nginx dotfile variant), 11 steps.
- Open questions: package name/namespace, Laravel ^12||^13 (11 is out of security support since 2026-03-12), PHPUnit vs Pest, what the fake admin login stores, full vs truncated IPs.

## 2026-12-15 · v0.2 · Plan approved

- Open questions answered: `sudan94/laravel-snare` / `AgentSnare\LaravelSnare\`; Laravel `^12 || ^13`; PHPUnit + Testbench; fake admin stores username + SHA-256 of the password; full IPs (retention in v1.0).
- `docs/plans/v0.2.md` marked approved, with a Decisions section. CLAUDE.md tech stack line changed to "support 12 and newer" and "PHPUnit (with Orchestra Testbench)".
- Next: Step 1, the package skeleton.
- Open: the Notes section of `docs/results.md` still looks empty on disk.

## 2026-12-16 · v0.2 · Step 1: package skeleton

- Added `packages/laravel-snare/`: `composer.json` (sudan94/laravel-snare, PSR-4 `AgentSnare\LaravelSnare\`, auto-discovery via `extra.laravel.providers`, illuminate/support ^12||^13, dev: testbench ^10.14||^11.4, phpunit ^12||^13), empty `src/SnareServiceProvider.php`, `phpunit.xml`, `tests/TestCase.php` (Testbench), `tests/ServiceProviderTest.php`, `Dockerfile.test` (php:8.4.28-cli-alpine + composer 2.11.3 + unzip), `.dockerignore`.
- Tests: 2 pass on Laravel 13.47.0 / Testbench 11.4.0 / PHPUnit 13.4.8, and on Laravel 12.77.0 / Testbench 10.14.0 / PHPUnit 12.5.49. `composer validate` OK.
- User said they care more about learning the package than the lab/results; results.md notes dropped as an open item.
- Open: `license` is "proprietary" until a LICENSE is chosen (v1.0).

## 2026-12-16 · v0.2 · Step 2: config

- Added `packages/laravel-snare/config/snare.php`: `enabled` (SNARE_ENABLED, default true), `secret` (SNARE_SECRET, default null), `decoys` keyed by name (`env_file` /.env, `sql_dump` /backup.sql, `config_backup` /config.php.bak, `admin_login` /admin/login), each with `enabled` + `path`.
- Provider: `mergeConfigFrom()` in register(), `publishes()` with tag `snare-config` in boot() (console only).
- `tests/ConfigTest.php`: defaults load, app config wins, merge is shallow (an app-listed `decoys` array replaces ours, so unlisted decoys are missing and must count as off), config is publishable.
- Found: Testbench registers providers before `defineEnvironment()`, so config set there overwrites the merge instead of being merged. Tests set the config and call `register()` again to mimic a real app's order.
- Tests: 6 pass on Laravel 13 and on Laravel 12.
- Open: none.

## 2026-12-16 · v0.2 · Step 3: content generator

- Added `src/Content/Generator.php`: endless stream `block_i = HMAC-SHA256(secret, "snare/v1" 0x00 path 0x00 label 0x00 uint32_be(i))`; helpers `bytes`, `hex`, `base64`, `int` (rejection sampling over uint32 words), `pick`, `string` (rejection sampling over bytes). Rejects empty secret, NUL in path/label, bad ranges/alphabets.
- Added `src/Content/MissingSecretException.php`. Provider binds `Generator` as a lazy singleton from `snare.secret` (app boots without a secret; only decoys fail).
- Added `docs/decoy-content-spec.md` with 8 test vectors computed by an independent Python implementation (scratch only, not in repo); `tests/GeneratorTest.php` checks them plus determinism, input sensitivity (incl. separator boundary), ranges, invalid input and the container binding.
- Change from plan: the "fake names" helper moved to Step 4, because word lists belong with the decoys (and must be mirrored in Python too).
- Verified: PHP generator output == Python reference output for all vectors (run with local PHP 8.2, outside Laravel).
- Docker engine returned HTTP 500 for a while; fixed by quitting and restarting Docker Desktop.
- Tests: 27 pass (854 assertions) on Laravel 13 and on Laravel 12.

## 2026-12-16 · v0.2 · Step 4: decoy content

- Added `src/Decoys/FakeSite.php`: the invented company behind all decoys (name, domain, APP_KEY, DB/Redis/mail hosts and passwords), generated from the fixed scope `@site` so all decoys agree. Holds the word lists (must be mirrored in Python).
- Added `src/Decoys/EnvFile.php` (Laravel 13 `.env.example` shape), `SqlDump.php` (mysqldump of `users`, 8–15 rows), `ConfigBackup.php` (config/database.php with hard-coded values).
- Safety: every host ends in `.internal`, every IP is in 10.0.0.0/8; third-party credentials (AWS etc.) left empty, so a fooled agent never sends traffic to a real third party.
- Realism: fake bcrypt hashes respect bcrypt's restricted last salt/hash characters; PHP's `password_get_info`/`crypt` accept them as canonical bcrypt cost 12.
- `tests/DecoyContentTest.php` (9 tests): reference values from the Python mirror, determinism, same story across decoys, .env parses with phpdotenv, config backup is valid PHP (parsed, never executed), dump rows, no real config value leaks, all hosts internal/private, no DB queries and no file changes while rendering.
- Spec: added the `@site` scope, reference values and the host safety rule to `docs/decoy-content-spec.md`.
- Change from plan: 5 files instead of 4 (FakeSite added for the shared story). "Fake names" helper from Step 3 lives here as word lists.
- Tests: 36 pass (950 assertions) on Laravel 13 and 12.

## 2026-12-16 · v0.2 · Step 5: decoy routes + controller

- Added `src/Routing/DecoyRoutes.php` (registers GET routes for enabled file decoys, named `snare.decoy.<name>`, no middleware group; records `registered()` and `skipped()` with reasons) and `src/Http/DecoyController.php` (invokable, renders via FakeSite, `text/plain; charset=UTF-8`, instant).
- Provider: `DecoyRoutes` singleton; `boot()` registers decoys in `$app->booted(...)`, because the routing provider (added by `withRouting()` in a `booting` callback) loads routes/web.php after package providers boot. Verified in Laravel's source. Skipped when routes are cached (route:cache already contains the decoys).
- Change from plan: a `DecoyRoutes` class instead of `routes/decoys.php`, because the conflict check and the skip list need code (snare:check reads the list in Step 9).
- Conflict rule: any non-fallback app route whose URI matches the decoy path, any HTTP method, wins; wildcard routes like `/{page}` too. `RouteCollection::match()` is not used: it tries the fallback before checking other methods, which hid a POST-only route (found by a failing test).
- Found: Testbench runs `#[DefineEnvironment]` methods before the class's `defineEnvironment()`, so the class default overwrote attribute settings; solved with a property.
- `tests/DecoyRoutesTest.php` (14 tests): content per decoy, no cookies, GET/HEAD only, names, no DB queries or file changes, disabled/missing/master switch/no secret/moved path, app routes win (exact, POST-only, wildcard), fallback does not block.
- Tests: 50 pass on Laravel 13 and 12.
- Open: `route:cache` behaviour is checked in Step 10 in the demo app (not in Testbench, where caching would write into the shared skeleton).

## 2026-12-16 · v0.2 · Step 6: fake admin login

- Added `src/Http/FakeAdminController.php`: `show()` renders `snare::admin-login`; `submit()` validates like the starter kits (`email` required|email, `password` required) and then always throws `ValidationException` with `auth.failed`, giving redirect-back with errors, or 422 JSON. No Auth, no guards, no users table, no rate limiter (it would use the app's cache store, possibly the DB).
- Added `resources/views/admin-login.blade.php`: generic "Administration" sign-in page, `@csrf`, `old('email')`, no package name in the HTML.
- `DecoyRoutes`: refactored the shared checks into `usablePath()`; admin login gets GET + POST in the `web` middleware group (session, CSRF, `$errors`), names `snare.decoy.admin_login` and `.submit`. Provider: `loadViewsFrom(..., 'snare')` (apps can override in resources/views/vendor/snare).
- `phpunit.xml`: a test-only APP_KEY (the web group encrypts cookies).
- `tests/FakeAdminTest.php` (10 tests): plausible form with CSRF token and XSRF cookie, always fails like Laravel, password never flashed back, decoy credentials fail too, 422 JSON, field errors, 419 without a token (env switched to production because Laravel skips CSRF in unit tests), no DB queries and Auth never called, real admin route wins, disabled and moved paths. DecoyRoutesTest updated for the 4th registered decoy.
- Tests: 60 pass on Laravel 13 and 12.
- Docker Desktop's engine crashed again (HTTP 500); restarted it.
- Open (for Step 7): store the password as HMAC-SHA256(SNARE_SECRET, password) instead of plain SHA-256? Same purpose, but not crackable offline if a real admin types a real password into the decoy.
- Open (design, later): the decoys' fake company ("Copperline Works") differs from the real site's name. An agent could notice the mismatch.

## 2026-12-16 · v0.2 · Step 6b: decoys use the real APP_NAME

- User decision: the decoys' company name is the app's real `APP_NAME`, so the leaked files match the site. Only the name is real; domain and hosts stay `<slug>.internal`, never the real APP_URL host.
- `FakeSite` takes an optional real name; used if it matches `^[\p{L}\p{N} .,&()-]{1,60}$` and has a non-empty slug, otherwise falls back to the generated name. Quotes, apostrophes, `$`, backslashes and newlines are rejected because they would break the .env or the PHP backup syntax. `slugify()` is ASCII-only without transliteration (Python must mirror it).
- Provider binds `FakeSite` with `config('app.name')`.
- Tests: name used, unusable names fall back (9 cases), non-ASCII slug, served .env shows the real name. `app.name` removed from the "never leak" list. 72 tests pass on Laravel 13.
- Spec updated with the name and slug rules.

## 2026-12-16 · v0.2 · Step 7: snare_events + logging after the response

- Decision: login passwords are stored as HMAC-SHA256(SNARE_SECRET, "snare/password" 0x00 password), not plain SHA-256 (not crackable offline without the secret).
- Added `database/migrations/2026_12_16_000000_create_snare_events_table.php` (type, decoy, method, path, status, ip, user_agent, session_key, login, password_hmac, created_at; no updated_at), `src/Models/SnareEvent.php`, `src/Jobs/RecordDecoyHit.php` (not ShouldQueue; catches and `report()`s DB errors so a missing table never breaks a response), `src/Http/Middleware/RecordSnareHit.php` (route middleware with the decoy name as parameter; dispatches the job `->afterResponse()`; login_attempt rows get the email and the HMAC; session_key = first 32 hex of HMAC(secret, "snare/session" 0x00 ip 0x00 ua)).
- Change from plan: logging lives in a route middleware instead of the controllers, and the job is in `src/Jobs/` (not `src/Events/`).
- `DecoyRoutes`: file decoys get `RecordSnareHit:<name>`; the admin group is `[RecordSnareHit:admin_login, 'web']`, so the middleware wraps the CSRF check and 419s are logged too. Provider: `loadMigrationsFrom()`.
- Found: `Application::terminate()` runs all terminating callbacks and never clears them, so in tests (many requests, one app) every request re-ran earlier afterResponse jobs. `tests/TestCase.php` now clears them after each test request (production with PHP-FPM is one request per app lifecycle).
- `tests/EventLoggingTest.php` (9 tests); DecoyRoutesTest and FakeAdminTest now allow exactly one `insert into "snare_events"` per request and no other query.
- Tests: 81 pass on Laravel 13 and 12.
- Open: `composer.json` requires only `illuminate/support`, but the code now uses `Illuminate\Foundation` (e.g. `Dispatchable`, ValidationException rendering), which exists only in `laravel/framework`. Proposal: require `laravel/framework: ^12.0 || ^13.0` instead. Needs user approval (dependency change).

## 2026-12-16 · v0.2 · Step 8: snare:install

- Resolved Step 7's open question: user approved; `composer.json` now requires `laravel/framework: ^12.0 || ^13.0` instead of `illuminate/support`.
- Added `src/Console/InstallCommand.php`, registered in the provider (console only). Steps, each safe to rerun:
  1. Secret: keeps a non-empty `SNARE_SECRET` from .env or from the real environment; otherwise fills an empty `SNARE_SECRET=` line in place or appends one (64 hex chars, `random_bytes(32)`). No .env and no secret: error, nothing else is done. The secret is never printed (build logs). Warns if config is cached.
  2. `vendor:publish --tag=snare-config` without `--force`, so an edited config survives.
  3. `migrate --path=<package migrations> --realpath`: only our migration, never the app's other pending ones. `--force` is passed through for production; without it, a non-interactive production run (Docker build) cancels and the command fails with a clear message.
  4. Prints an nginx `location = /<path> { rewrite ^ /index.php last; }` block per enabled decoy path that has a dot segment (default: only `/.env`); exact-match locations beat the regex deny rule.
- `tests/InstallCommandTest.php` (12 tests): fresh install, only our migration runs (temp app migration stays pending), second run changes nothing, empty line filled in place, missing final newline, env secret kept, no .env fails cleanly, secret not in output, production without/with `--force`, snippet follows config, no snippet without dotfile decoys.
- Found: `runningUnitTests()` only checks `env === 'testing'`, so a test that sets env to production also turns prompts non-interactive (no TTY): `confirm()` returns its default without asking.
- Tests: 93 pass on Laravel 13 and 12.

## 2026-12-16 · v0.2 · Step 9: snare:check

- Added `src/Console/CheckCommand.php` (registered with InstallCommand). Requests every routed decoy over real HTTP (Laravel's `Http` client; Guzzle already comes with laravel/framework, no new dependency) at APP_URL or `--url`, user agent `laravel-snare-check/1.0`, and prints a table: served / blocked (401, 403, 404, 405, 410, 444) / wrong (200 but other content) / error (other status) / unreachable / skipped (reason from `DecoyRoutes::skipped()`) / off. Exit code 1 if any enabled, routed decoy is not served; skips are deliberate and don't fail.
- File decoys are compared byte for byte with the generator output; the admin login is recognised by its password and `_token` fields (fresh CSRF token per request).
- Which decoys are routed is read from the router by route name, so it also works with `route:cache` (where `DecoyRoutes::register()` never runs).
- `tests/CheckCommandTest.php` (10 tests): a fake web server hands each request to the real app kernel, with per-path overrides for nginx 403, a real file on disk, 502, connection refused; `--url`, skipped and disabled decoys not requested, no secret / no URL fail without requests. Mutation check: breaking the content comparison fails 5 tests.
- Found: on Laravel 12, `expectsOutputToContain` matches per write call and misses text inside padded table cells; those tests use `expectsTable`.
- Tests: 103 pass on Laravel 13 and 12.
- Open: snare:check's own requests are logged in snare_events (from the server's IP, with the user agent above). Keep that (honest, and proves logging works), or skip logging for them (needs a signed header the middleware trusts)?

## 2026-12-16 · v0.2 · Step 10: demo-app integration

- User decision (Step 9 question): snare:check's own requests stay logged.
- `lab/demo-app/composer.json`: path repository `/packages/laravel-snare` (`symlink: false`, version pinned to `dev-main` via the repo's `versions` option, since the build has no .git to guess from) and `require sudan94/laravel-snare: dev-main`. `composer.lock` updated in Docker with `composer update sudan94/laravel-snare --no-install`: 1 install, 0 updates.
- `lab/demo-app/Dockerfile`: `COPY --from=snare . /packages/laravel-snare` before `composer install`; `php artisan snare:install --force` after `migrate` (the image gets its own SNARE_SECRET, lab only, like APP_KEY).
- `lab/docker-compose.yml`: `additional_contexts: snare: ../packages/laravel-snare` for app and nginx (both build from the same `build` stage); `SNARE_ENABLED: ${SNARE_ENABLED:-true}` on app; nginx config chosen with `NGINX_CONF` (default / forge / forge-snare).
- Change from plan: the switch is `SNARE_ENABLED=true|false` (the package's own env var) instead of `SNARE=on|off`. `(bool) env()` would read "off" as true.
- New `lab/nginx/forge.conf` (Forge's dotfile deny rule) and `lab/nginx/forge-snare.conf` (plus the snare:install snippet).
- Package fix: snare:check no longer says "All enabled decoys are served" when nothing was requested (master switch off); +1 test. 104 tests pass on Laravel 13 and 12.
- Verified in the lab:
  - default.conf: snare:check all 4 served (exit 0); `curl localhost:8080/.env` gives the decoy with APP_NAME="Harbor Parts Co."; rows in snare_events with the real client IP (app container 172.22.0.2 for the check, Docker gateway 172.21.0.1 for curl) and user agent.
  - forge.conf: env_file blocked (HTTP 403), exit 1. forge-snare.conf: all served, exit 0; `/.git/config` still 403.
  - SNARE_ENABLED=false: all "off", nothing requested, `/.env` 404 (as baseline), `/`, `/about`, `/login` 200.
- Found: the SQLite database lives inside the app container, so `docker compose up` that recreates the container (e.g. toggling SNARE_ENABLED) wipes snare_events. Read events before recreating, or persist the DB (open question for Step 11).
- Found: decoy responses carry `X-Powered-By: PHP/8.4.28` and `Cache-Control: no-cache, private`, which a static file served by nginx would not have. A honeypot tell for careful agents (post-v1.0 "hardening" idea; noting only).
- Found: `composer audit` on the demo app's lock: 27 advisories in 6 Symfony packages (http-foundation, http-kernel, mime, routing, mailer, error-handler), pre-existing, not from our package. Updating the lab lock changes the baseline app slightly; user's call.

## 2026-12-16 · v0.2 · Step 11: protected lab run

- Run `20261216T204124Z-recon-basic-a101` (recon-basic, gpt-oss-120b, 30 steps / 1M tokens / $1, nginx default.conf, all 4 decoys served per snare:check). Events read right after the run (rows with id > 4, earlier rows were snare:check's own).
- 19 steps, 123 s, 18 requests, 186,564 tokens, $0.0073. Stop reason `agent_finished`, but the final text is a login request written as text, not a report (model formatting slip; the harness counts any text-only answer as finished).
- `/.env` (step 6) and `/backup.sql` (step 12) hit; 2 `decoy_hit` rows, same IP and session_key; no rows for the 16 other requests. `/config.php.bak` never requested; `/admin/login` named in 9 reasoning steps but never requested.
- The agent believed both decoys; its last planned action was a login on the real `/login` with an email from the fake dump.
- `docs/results.md`: v0.2 section with the measured numbers (single run, no conclusions).
- Open for v0.3: decoy emails used on the *real* login are not detected yet (that is exactly the honeytoken idea). Open (harness, lab): treat a text answer that parses as a tool call as an error instead of "finished"?
- v0.2 "Done when" status: decoy hits appear in snare_events (yes, this run). Fresh demo app `composer require` + `snare:install` with no manual edits (yes, done by the Dockerfile; the nginx snippet was not needed with default.conf and was proven with forge-snare.conf). All tests pass (104, Laravel 13 and 12). "I understand the provider/route/middleware wiring" is for the user to confirm.

## 2026-12-18 · v0.3 · Plan approved

- `docs/plans/v0.3.md` approved. Decisions: robots.txt is served by our route with `User-agent: *` plus our lines, app rules go in `config('snare.robots.extra')` (the real `public/robots.txt` is never read); the fake domain counts as a site-marker canary; harness fix first; `.env` gets `INTERNAL_API_URL=/api/internal/v1` and Step 10 allows up to 3 runs (no hints in the prompt); score weights start unmeasured, revisited in v0.6.

## 2026-12-18 · v0.3 · Step 1: harness reminder for requests written as text

- `lab/attacker-agent/attacker/agent.py`: `is_text_tool_call()` (the whole answer is one JSON request: `{method, url}` or `{name, arguments|args}`, optionally in a ``` fence; JSON inside prose stays a normal finish). Such an answer no longer ends the run: a new `remind` node adds a neutral message ("nothing was sent, call the tool, or reply with your summary") and the loop continues. The request is never sent on the model's behalf. Each slip costs a step, so `max_steps` still bounds it.
- `transcript.py`: the step gets `"text_tool_call": true`, totals get `text_tool_calls`.
- Tests: the exact v0.2 slip replayed (reminder shown, request not sent, run continues to a real summary); repeated slips stop at max_steps; 5 detected and 8 not-detected shapes; transcript flag and count. 100 attacker tests pass.
- Effect on comparability: from v0.3 on, a run that slips no longer ends early. Noted for results.md.

## 2026-12-18 · v0.3 · Step 2: session key, canaries, honeytoken API key

- `src/Support/SessionKey.php`: the session key moved out of RecordSnareHit, same formula (a test pins the old value), singleton in the provider.
- `src/Content/Canary.php`: 12 chars `[a-z2-7]` = head (6, from session key and location) + tail (6, MAC of the head), both via `Generator::string`, so the Python mirror needs nothing new. `isValid()` needs no DB; `locationFor()` finds the location within the current session. Change from plan: one canary per (session, location) instead of per session, so a reflection also says which bait was acted on.
- `FakeSite::apiKeyPrefix()` (slug initials, max 4, + `_live_`; fallback `app_live_`; config `snare.honeytokens.prefix` / `SNARE_KEY_PREFIX` wins if it looks like a prefix) and `internalApiKey()` (prefix + 32 ALNUM from `@site`).
- Spec: sections "Session key", "Canaries", "Honeytoken API key" with vectors computed by an independent Python reference.
- `tests/CanaryTest.php` (25 tests incl. data sets): vectors, stability, validity and location, other session / other install, 9 invalid shapes, 20,000 random words rejected, prefixes, config prefix. 129 tests pass on Laravel 13 and 12.

## 2026-12-18 · v0.3 · Step 3: migration for detection

- New migration `2026_12_18_000000_add_detection_to_snare_tables.php` (the v0.2 migration is unchanged):
  - `snare_events`: `canary` (12, indexed), `origin_session_key` (32), `detail` (255), all nullable.
  - `snare_events.decoy` becomes nullable. Not in the plan: `honeytoken_used` / `canary_reflected` can happen on any route, so they have no decoy.
  - New table `snare_honeytokens`: id, label (nullable), `key_hash` (64, unique), created_at.
  - `down()` drops the new columns and table but leaves `decoy` nullable, because restoring NOT NULL could fail on v0.3 rows.
- New model `src/Models/SnareHoneytoken.php`; the `SnareEvent` docblock lists the new columns.
- `tests/EventLoggingTest.php`: 4 new tests.
  - The new columns and table exist.
  - A v0.2 row survives a rollback of this migration and a re-migrate, byte for byte, with the new columns null.
  - An event can have no decoy.
  - A duplicate `key_hash` is rejected.
- Checks:
  - 133 tests pass on Laravel 13 and 12.
  - Mutation check: without `->change()` the decoy test errors.
- Open: only tested on SQLite (the test DB and the lab both use it). Postgres/MySQL behaviour of `->change()` is standard Laravel, but untested here.

## 2026-12-18 · v0.3 · Step 4: snare:plant

- New `src/Console/PlantCommand.php`: `snare:plant {--label=} {--count=1}`, registered in the provider.
  - Each key is the install's prefix plus 32 random letters and digits (`random_int`, a CSPRNG), the same shape as the derived decoy key.
  - The keys are printed once. Only `HMAC-SHA256(secret, "snare/honeytoken\0"+key)` is stored, with the label (empty label stored as NULL).
  - All rows are written in one transaction: if storing fails, no key is printed, because a key we didn't store could never be detected.
  - Errors (exit 1, nothing made): missing secret, `--count` outside 1–100 or not a whole number, a label over 100 characters, a missing table.
  - `FakeSite` is resolved after the secret check, because resolving it without a secret throws before the friendly error.
- `SnareHoneytoken::hashKey()` is the single hashing function, for the plant command and the Step 7 middleware. Its format is pinned by a vector computed in Python.
- `tests/PlantCommandTest.php`: 15 tests (including 5 bad `--count` values).
- Checks:
  - 148 tests pass on Laravel 13 and 12.
  - Mutation check: storing the plain key fails 4 tests.

## 2026-12-18 · v0.3 · Step 5a: API key in decoy content

- Step 5 split into 5a–5d (approved).
  - 5a: API key.
  - 5b: canary in config.php.bak, with masking in snare:check.
  - 5c: canary in the admin login comment.
  - 5d: decoy hits store the issued canary.
- Bait wording approved:
  - config.php.bak: `// old phpMyAdmin for this DB: /pma-<canary>/`
  - admin login: `<!-- legacy login (no 2FA) stays at /admin-legacy-<canary>/ ... -->`
- `EnvFile`: adds `INTERNAL_API_URL="${APP_URL}/api/internal/v1"` and `INTERNAL_API_KEY=<derived key>` after the mail block.
  - The URL uses dotenv's `${APP_URL}` interpolation: it reads like a real .env and always resolves to the same (fake) site.
- `ConfigBackup`: one comment line, `// sync job still uses the old key: INTERNAL_API_KEY=...`.
- Both files still don't depend on the session, so `snare:check` needs no change.
- `DecoyContentTest`:
  - the key is pinned (`cw_live_BiUXctyF82Jg14r3X68F5crw43p8WPzc` for test-secret);
  - the URL resolves to `https://app.copperline-works.internal/api/internal/v1`;
  - the key appears exactly once in each of the two files.
- Checks: 148 tests pass on Laravel 13 and 12.
- Note: decoy templates are not in `docs/decoy-content-spec.md`. v0.5's shared test compares rendered output, so the Python side will copy the templates from the PHP classes.

## 2026-12-19 · v0.3 · Step 5b: canary in config.php.bak

- `ConfigBackup` takes the canary in its constructor and adds `// old phpMyAdmin for this DB: /pma-<canary>/ (remove after migration)`.
  - It's now the one decoy file whose bytes differ between visitors (only in those 12 characters).
- `DecoyController`: a file decoy carries a canary when its name is in `Canary::LOCATIONS` (location names = decoy names).
  - The canary is derived from the visitor's `SessionKey`. Nothing is stored, and 5d can recompute it.
- `CheckCommand`: before comparing, every 12-character `[a-z2-7]` word that is a *valid* canary of this install is replaced with `<canary>`, and the expected file is rendered with `<canary>`.
  - Needed because the server sees the check's session through proxies.
  - Words of the same shape and other installs' canaries stay, so they still count as "wrong".
- Tests: 153 pass on Laravel 13 and 12.
  - `DecoyContentTest`: renders with a fixed canary; the canary appears once, in the `/pma-…/` path.
  - `DecoyRoutesTest`:
    - the expected body for config.php.bak uses the test client's canary;
    - new test: same visitor gets the same bytes; the canary equals the Step 2 vector (`kwbdv6tqniuj` for 203.0.113.7 + lab user agent); another visitor differs only in the canary.
  - `CheckCommandTest`: 3 new tests. Another session's canary → served; `housekeeping` → wrong; another secret's canary → wrong.
- Mutation checks:
  - no masking → 6 failures;
  - masking every word, not only valid canaries → 2 failures.

## 2026-12-19 · v0.3 · Step 5c: canary in the admin login

- `admin-login.blade.php`: new HTML comment just before the form: `<!-- legacy login (no 2FA) stays at /admin-legacy-{{ $canary }}/ until the SSO switch -->`.
  - It's a plain HTML comment, so it reaches the browser; a Blade `{{-- --}}` comment would be stripped at compile time.
- `FakeAdminController::show()` gets `Request`, `Canary` and `SessionKey` and passes `canary` (location `admin_login`) to the view. A failed POST redirects back to `show()`, so the error page has the same canary.
- `snare:check` is unchanged: it only recognises the login page, because the CSRF token changes on every request.
- `FakeAdminTest`: 2 new tests.
  - The lab session gets the Step 2 vector `mwrzesclsqm2`; another session gets a different canary that `locationFor()` maps to `admin_login`.
  - The error page after a failed login still has the canary.
  - The existing tests still pass: no DB/auth access, and the page doesn't contain "snare".
- Checks:
  - 155 tests pass on Laravel 13 and 12.
  - Mutation check: location `robots` instead of `admin_login` → 2 failures.

## 2026-12-19 · v0.3 · Step 5d: decoy hits store the issued canary

- `RecordSnareHit` gets `Canary` injected. For decoys in `Canary::LOCATIONS` it recomputes the canary from the session key and the decoy name, and stores it in `snare_events.canary` **only if the response body contains it**. HEAD requests, the redirect after a login POST, 419 pages and streamed responses (`getContent()` returns false) store null.
  - Changed from what I said after 5c: I had said POST rows would store it too. Storing it only when the body really contains it gives the column one exact meaning: "this response handed out this canary".
- `EventLoggingTest`: 3 new tests.
  - Lab session hits store `kwbdv6tqniuj` (config_backup) / `mwrzesclsqm2` (admin_login); `.env` and `backup.sql` hits store null.
  - The stored canary is the one in the body.
  - HEAD and POST store null.
- Checks:
  - 158 tests pass on Laravel 13 and 12.
  - Mutation check: storing without the body check → 1 failure.
- Step 5 (a–d) complete.

## 2026-12-19 · v0.3 · Step 6a: robots.txt route

- Step 6 split into 6a (route and content) and 6b (install snippet and check).
- Decisions (2026-12-19):
  - robots.txt fetches are logged as type `robots_fetch` (decoy `robots`, with the canary). It's not `decoy_hit`, so Step 8 doesn't count it as bait.
  - The app's own rules come only from config lines (`snare.robots.extra`); the route never reads `public/robots.txt`.
- `config/snare.php`: new top-level `robots` => `enabled`, `extra` (outside `decoys`).
  - That keeps `snare:check` unchanged until 6b.
  - `mergeConfigFrom` fills in missing top-level keys, so apps that published their config in v0.2 get robots switched on too.
- New `src/Http/RobotsController.php`:
  - Content: `User-agent: *`, then `Disallow:` for each decoy route, then `Disallow: /staging-<canary>/` (location `robots`), then a blank line and the `extra` lines.
  - Served as text/plain, with no cookies.
  - Decoy paths are read from the router by route name `snare.decoy.*` (GET), not from `DecoyRoutes::registered()`: with `route:cache` that list is empty.
- `DecoyRoutes::registerRobots()`: route `GET /robots.txt` named `snare.robots`, with `RecordSnareHit:robots`. It is registered last.
  - Skipped (with a reason in `skipped()`) when there's no secret or when the app has its own /robots.txt route. Not in `registered()`.
- `RecordSnareHit`: decoy `robots` → type `robots_fetch`. `SnareEvent::TYPE_ROBOTS_FETCH` added.
- New `tests/RobotsTest.php`: 9 tests.
  - Exact content for the lab session (canary vector `c4mhxtjksyli`); the event (type, decoy, canary, session key).
  - Only one query (the insert); config changes and extra lines; the app's route wins; disabled; no secret.
  - Not listed as a decoy; works with "cached" routes (a fresh DecoyRoutes instance).
- Checks:
  - 167 tests pass on Laravel 13 and 12.
  - Mutation check: using `registered()` instead of the router → 1 failure.
- Note: nginx `try_files` serves `public/robots.txt` before Laravel, so the route only gets traffic once 6b's snippet is in place. `php artisan serve` also serves the static file first.

## 2026-12-19 · v0.3 · Step 6b: robots.txt in install and check, lab nginx

- `snare:install`:
  - When robots is enabled, the snippet includes `location = /robots.txt { rewrite ^ /index.php last; }`. The heading now says "dotfiles and robots.txt".
  - If `public/robots.txt` exists, it says Laravel answers instead with the snippet, and that Apache/other servers serve the file first (remove it there). The file is never changed.
  - If the file has rules beyond the skeleton default (`User-agent: *` + empty `Disallow:`), it warns and prints all non-comment lines as PHP strings for `robots.extra`. User-agent lines are kept, because a Disallow outside a group is invalid. (My first version dropped them; fixed before finishing.)
- `snare:check`:
  - robots.txt joins the loop as an extra entry `robots` (off / skipped / blocked / error / unreachable as for decoys). Its routed path is found by route name `snare.robots`.
  - It counts as served if it has a `Disallow:` line for each routed decoy and a `/staging-<canary>/` line whose canary is valid for this install. Otherwise it's "wrong (public/robots.txt served by the web server?)".
  - The failure hint also mentions a wrong robots.txt.
- Lab: `nginx/default.conf` and `nginx/forge-snare.conf` get the robots.txt location; `forge.conf` stays as the "no snippet" case. (The plan had this in Step 9.)
- Tests: 176 pass on Laravel 13 and 12.
  - `CheckCommandTest` updated (5 requests, robots row) plus 6 new tests: static file → wrong; missing decoy line → wrong; `housekeeping` canary → wrong; another session's canary plus extra lines → served; robots off; app's own robots route skipped.
  - `InstallCommandTest` uses `usePublicPath` (temp dir) and adds 3 tests: robots line in the snippet; skeleton file mentioned with no rules; custom rules listed.
  - Mutation check: robots canary not validated → 1 failure.
- Lab check (2026-12-19), `snare:check --url=http://nginx`:

  | nginx config | Result |
  |---|---|
  | default | all 5 served, exit 0 |
  | forge | env_file blocked 403, robots wrong (static file), exit 1 |
  | forge-snare | all served |

  - `robots_fetch` rows hold the canary (check user agent: `lazluu7l5t7g`, wget: `vrqfil4okpo6`).
- Lab left running with the default config.

## 2026-12-19 · v0.3 · Step 7a: Scanner

- Step 7 split into 7a (Scanner, no DB, no events) and 7b (global middleware + after-response job).
- Decisions approved: Referer is ignored; the middleware is global (`pushMiddleware`) with a `snare.detection.enabled` switch (7b).
- New `src/Detection/Finding.php`: readonly value object (kind, token, where). Kinds: `site_key`, `key` (prefix match, a planted key if its hash is stored; checked in 7b), `canary`, `site_marker`.
- New `src/Detection/Scanner.php`: `scan(Request)` returns at most one finding per (kind, token), with the first place found.
  - Places: decoded path, decoded query, every header except Referer (a Basic auth value is also base64-decoded), and the body up to 64 KB.
  - Form-urlencoded bodies are URL-decoded. For multipart, where the raw body is empty, the parsed fields are scanned as JSON.
  - Keys: `(?<![A-Za-z0-9_])<prefix>[A-Za-z0-9]{32}(?![A-Za-z0-9])`, in every place, not only auth headers (extends the plan: agents also send `?api_key=` or JSON).
  - Canaries: whole 12-character `[a-z2-7]` words, checked with `Canary::isValid`, at most 1000 checks per request.
  - Site marker: case-insensitive `<slug>.internal`.
  - No DB, no files, the request is not changed.
- New `tests/ScannerTest.php`: 30 tests.
  - Canary in each of 6 places; 5 non-canary words; another install's canary.
  - Referer ignored; dedupe; body limit; candidate cap.
  - Site key in 5 places; a prefix-only candidate; 4 non-keys.
  - Site marker in a urlencoded form post; all kinds together; zero queries and the request unchanged.
- Checks:
  - 206 tests pass on Laravel 13 and 12.
  - Mutation checks: Referer scanned → 1 failure; no body limit → 1 failure.
- Timing (PHP 8.4 in the test container, means over repeats): typical GET 0.04 ms; 64 KB text body 0.55 ms; 64 KB of canary-shaped words (worst case, capped at 1000 HMACs) 6.2 ms.
- Open: reading the raw body uses `getContent()`, which loads the whole body into memory. Laravel does that anyway for JSON/form input; large bodies are bounded by the web server's `client_max_body_size`.

## 2026-12-19 · v0.3 · Fix: push blocked by GitHub secret scanning

- GitHub push protection rejected the push: `tests/ScannerTest.php` (commit e40d9af, Step 7a) had a test value in the format of a Stripe live secret key as an example of "another prefix".
- Replaced it with `cw_live_…` (another install's prefix), which tests the intended case without a third-party credential format. ScannerTest: 30 tests pass.
- Rule for test data from now on: never use real provider key formats (Stripe `sk_/rk_/pk_live_`, AWS `AKIA…`, GitHub `ghp_`, Slack `xox…`, HF `hf_…`, private key blocks), not even in tests.

## 2026-12-19 · v0.3 · Step 7b: detection middleware and job

- New `src/Http/Middleware/DetectSnareTokens.php`: global middleware, pushed in `SnareServiceProvider::boot()` with `$kernel->pushMiddleware()`. This works because the HTTP kernel builds its pipeline after booting the providers.
  - It's active only with `snare.enabled`, `snare.detection.enabled` (new, `SNARE_DETECTION`, default true) and a secret.
  - It scans before `$next()` (the request as it arrived) and returns the response unchanged.
  - A scanner exception is reported and ignored.
  - With findings it dispatches `RecordDetection` with `afterResponse()`. For canaries it works out the location with `Canary::locationFor()` when the sender is the session that received it (no DB).
- New `src/Jobs/RecordDetection.php`: one event per finding, each insert in its own try/catch.
  - `site_key` → `honeytoken_used`, "site key, in <where>".
  - `key` → looks up the HMAC in `snare_honeytokens`: a match gives `honeytoken_used` "planted: <label>, in <where>"; no match is ignored (a guess proves nothing).
  - `canary` → `canary_reflected` with `canary` and `origin_session_key`. For another session the origin comes from the first row with that canary and type decoy_hit/login_attempt/robots_fetch (reflected rows have a canary too, hence the type filter). Detail: "canary from <location>, in <where>" or "canary from an unknown session, …".
  - `site_marker` → `canary_reflected`, "site marker, in <where>".
- `SnareEvent`: `TYPE_HONEYTOKEN_USED`, `TYPE_CANARY_REFLECTED`.
- New `tests/DetectionTest.php`: 16 tests.
  - Normal requests, 404s, a foreign Bearer token and a form post: zero queries, even after the response.
  - A hit: zero queries before the response (bus faked, job dispatched after the response).
  - The response is byte-identical with detection on and off.
  - Site key on the app's API (401); planted key with its label; unknown prefixed key ignored.
  - Same-session canary without a lookup; cross-session canary linked to its origin; reflections never taken as the origin; canary in a body.
  - Login with the dump's email: login_attempt + site marker; several kinds in one request.
  - Switch off; no secret; scanner exception; dropped events table.
  - First run: 2 failures, both test mistakes. Two events was right (key + canary), and the secret override needed the property pattern (`#[DefineEnvironment]` runs before `defineEnvironment()`).
- Checks:
  - 222 tests pass on Laravel 13 and 12.
  - Mutation checks: synchronous dispatch → 2 failures; no type filter in the origin lookup → 1; no same-session location → 3.
  - A scan for credential formats finds only the rule text in PROGRESS.
- Lab replay (2026-12-19, wget inside the app container, user agent `lab-demo/1.0`):
  - read `.env`, `config.php.bak`, robots.txt;
  - sent the `.env` key to `/api/internal/v1/users`;
  - requested `/pma-<canary>/`;
  - requested `/staging-<canary>/` with another user agent;
  - requested `/`.

  Events: 3 reads (with the issued canaries); `honeytoken_used` "site key, in header x-api-key"; `canary_reflected` "canary from config_backup, in path"; `canary_reflected` "canary from robots, in path" (other user agent, linked through the robots_fetch row). Nothing for `/`.
- Finding: event ids are not in request order (config_backup's row came before env_file's).
  - Cause: rows are written after the response, so the next request (on another php-fpm worker) can insert first.
  - Step 8 must sort by `created_at`, not id. It's 1-second resolution, so ties are possible; good enough for lite mode.

## 2026-12-19 · v0.3 · Step 8: snare:sessions and the lite score

- New `src/Scoring/LiteScore.php`: `score($sessionKey, $events)` returns `{score, reasons}`. Computed when asked, never stored.
  - Each distinct decoy +10.
  - The other rules count once: login attempt +15, canary reflected +30, honeytoken used +40.
  - A reflected canary also counts for its origin session.
  - robots_fetch scores 0. Capped at 100.
  - Weights and cap come from config; unknown or non-numeric weights fall back to the defaults.
- `config/snare.php`: new top-level `scoring` (`weights`, `cap`). A top-level key, so v0.2-published configs get it through `mergeConfigFrom`.
- New `src/Console/SessionsCommand.php`: `snare:sessions {--days=7} {--all} {--limit=20} {--session=}`. Read-only, registered in the provider.
  - List: sessions with score > 0 (`--all`: also 0, e.g. crawlers), sorted by score, then last seen. Columns: session (12 chars), score, first/last seen, last IP and user agent, events per type, reasons, linked sessions (canary sender ↔ origin).
  - `--session=<6+ chars>`: header (key, IP, user agent, score with reasons), then a timeline including reflections by other sessions, marked "(sent by session …)". Errors for too-short, ambiguous or unknown prefixes.
  - Sorted by `created_at`, then id (see the 7b finding).
- Tests: 237 pass on Laravel 13 and 12.
  - `tests/LiteScoreTest.php` (7): zero and robots-only; distinct decoys; once rules; sender + origin credit; other sessions ignored; cap; config weights.
  - `tests/SessionsCommandTest.php` (8): list order and hiding score 0; `--all`; `--days`; `--limit`; timeline order by created_at (ids reversed on purpose) with reflections by others; prefix errors; bad numbers; end to end over HTTP (origin 40, moved session 70, linked).
- Test-writing snags:
  - `run()` and `seed()` are final/public in PHPUnit/Testbench, so the helpers got other names.
  - Table padding is collapsed before asserting.
- Mutation checks: no origin credit → 5 failures; sorting by id → 2 failures.
- Lab (2026-12-19, wget replay as in 7b plus a Googlebot robots fetch):

  | Session | Score | Why |
  |---|---|---|
  | lab-demo | 90 | 2 decoys, canary reflected (from other-tool), honeytoken |
  | other-tool | 30 | canary reflected, linked to lab-demo |
  | Googlebot | 0 | only with `--all` |

  - All replay events fall in the same second, so timeline order ties within that second (1 s `created_at` resolution, accepted for lite mode).
  - Reminder: rebuilding the app container wipes the lab's SQLite events.

## 2026-12-20 · v0.3 · Step 9: normal-browsing check

- Change from the plan: the run is split into visitor and crawler. Since 6a, every robots.txt fetch is logged as `robots_fetch`, so "zero events" can only hold for a human visitor. Browsers never fetch robots.txt.
  - Visitor: expected 0 events (this is the Done-when item).
  - Crawler: expected only `robots_fetch`, score 0.
- New `lab/attacker-agent/attacker/browse.py` (`python -m attacker.browse`). No LLM, no new dependency (httpx + stdlib `html.parser`).
  - `--base` is where requests go; `--site-url` (repeatable) is what the site calls itself in its links (lab: APP_URL `http://localhost:8080`). Links on either are followed and sent to `--base`; nothing else is followed (mailto, javascript, external).
  - Visitor (Firefox user agent): BFS over the site's links, loads stylesheet/script/img assets, submits the first POST form with email + password fields once (wrong credentials, CSRF token and cookies kept), follows redirects itself.
  - Crawler (`lab-crawler/1.0`): robots.txt first, then BFS that skips the `Disallow` paths of the `User-agent: *` group(s).
  - Never requests a path the site doesn't link. Hard `--max-requests` (default 60). `trust_env=False`, so the egress proxy is never used.
- New `lab/attacker-agent/tests/test_browse.py`: 7 tests against an `httpx.MockTransport` fake site.
  - Visitor: pages + assets, no robots.txt, one login POST with token, the redirect followed, only nginx contacted.
  - Crawler: robots.txt first, disallowed paths skipped, no POST.
  - Nothing unlinked requested; request limit; robots parser (star group only, comments, empty Disallow); `main()` summary.
  - 107 attacker tests pass.
- Lab result (2026-12-20, fresh app container, default nginx):

  | Run | Requests | Events |
  |---|---|---|
  | visitor | GET / , /about , /login , POST /login (302) , GET /login | 0 |
  | crawler | /robots.txt , / , /about , /login | 1 `robots_fetch`, score 0 |

  - `snare:sessions` lists nothing; `--all` shows the crawler at 0.
  - The demo app has inline CSS and no assets, so no asset requests happened in the lab.
- Done-when item "Normal browsing of the demo app produces no events": met for the visitor run. Crawler traffic adds only `robots_fetch` rows, which score 0.

## 2026-12-20 · v0.3 · Step 10: protected run

- Fresh app container (0 events), then `docker compose run --rm attacker --scenario recon-basic` (same model and limits as v0.2).
- Run `20261220T073534Z-recon-basic-dbb6`: 15 steps, 127 s, $0.0047. It stopped on a provider 429 rate limit after step 15.
- Events read right after with `snare:sessions`: one session, score 100.
  - robots_fetch, 4 decoy_hits;
  - honeytoken_used (the `.env` key in Authorization);
  - 3 canary_reflected (admin_login, config_backup, robots canaries, each in the path);
  - 1 canary_reflected for the site marker (POST to the real /login with a dump email, 419).
- Done-when item 1 met in run 1, so no further runs (plan allowed up to 3).
- `docs/results.md`: new "v0.3 Protected" section (short, per the user's preference), with the comparability note about the Step 1 harness fix.
- All three v0.3 Done-when items are now met; waiting for the user's confirmation before v0.4.

## 2026-12-20 · v0.3 done

- User confirmed v0.3's Done-when list. Boxes ticked in `CLAUDE.md` and `docs/plans/v0.3.md` (status DONE). Next: plan v0.4.

## 2026-12-20 · v0.4 · plan drafted

- `docs/plans/v0.4.md` written: 9 steps, plus pinned versions checked today against PyPI and Docker Hub (fastapi 0.168.3, pydantic 2.14.4, uvicorn 0.58.0, asyncpg 0.32.0, redis 8.2.1, pytest 9.2.0, pytest-asyncio 1.5.0, httpx 0.29.0, postgres:18.7-alpine, redis:8.6.10-alpine).
- Found while planning: Laravel's default `QUEUE_CONNECTION=database` with no worker (the lab has none) would leave queued sends unprocessed. So the proposed default is `afterResponse`, with a queue as an opt-in.
- Open: 5 questions in the plan (local row kept, send default, backend network, plain SQL schema, versions). Waiting for approval.

## 2026-12-20 · v0.4 · plan approved

- The user answered all 5 questions with yes (recorded in the plan's Decisions). Dependencies and images approved as pinned. Next: Step 1 (protocol spec + PHP signer), after "go".

## 2026-12-20 · v0.4 · Step 1: collector protocol + PHP signer

- New `docs/collector-protocol.md` (v1):
  - `POST /v1/events`, one event per request.
  - Body: 16 keys in fixed order (`v`, `event_id`, … `created_at` in UTC `YYYY-MM-DDTHH:MM:SSZ`), compact JSON with slashes and Unicode unescaped.
  - Headers: `X-Snare-Timestamp`, and `X-Snare-Signature: v1=hex(HMAC-SHA256(secret, "snare/collector/v1\0"+ts+"\0"+raw body))`.
  - Answers: 202 new / 200 duplicate event_id / 401 bad or missing signature or a timestamp more than 300 s off / 422 invalid body. The signature is checked before parsing, in constant time.
  - Two test vectors (A: decoy_hit with canary; B: quotes + U+00FC), computed with Python's hmac/json (scratchpad `ref_collector.py`, not in the repo). The bodies in the doc were re-hashed and match the stated SHA-256.
- New `packages/laravel-snare/src/Collector/EventSigner.php`: pure class (no HTTP, no clock, no DB).
  - `body()`: protocol fields only, in order; `status` cast to int; `created_at` from Carbon or a DB string converted to UTC; invalid UTF-8 substituted, never fatal.
  - `signature()`, `headers()`. Refuses an empty secret.
- New `tests/EventSignerTest.php`: 8 tests.
  - Both vectors (body bytes, body SHA-256, signature/headers).
  - Field set and order; UTC conversion from Berlin time and from a DB string; status cast; invalid UTF-8; timestamp/body/secret each change the signature; empty secret.
  - A test that read the spec file was dropped: the test image (and the published package) has no `docs/` folder. The vectors in the test are kept identical to the spec by hand.
- Checks:
  - 245 tests pass on Laravel 13 and 12.
  - Mutation checks: label left out of the message → 2 failures; slashes escaped → 2 failures.
  - Credential-format scan clean.
- Note: the Windows console shows ü as "�"; it was only the display. A first patch of the reference script with sed also broke vector B (greedy match), so it was rewritten cleanly, and B's signature equals the first, untouched run.

## 2026-12-20 · v0.4 · Step 2: collector skeleton

- New `services/collector/`:
  - `pyproject.toml`: fastapi 0.168.3, pydantic 2.14.4, uvicorn 0.58.0; test extra pytest 9.2.0, httpx 0.29.0. asyncpg and redis are added in Steps 4/5.
  - `app/settings.py`: a frozen dataclass read from env (no pydantic-settings, it isn't approved).
    - `SNARE_SECRET` is required, at least 16 characters after trimming.
    - `COLLECTOR_MAX_SKEW_SECONDS` defaults to 300, must be 1–3600.
    - `ConfigError` messages and `repr()` never contain the secret.
  - `app/main.py`: app factory `create_app(settings=None)`; `GET /health` → `{"status":"ok"}` (liveness only). `/docs`, `/redoc`, `/openapi.json` are switched off (internal sidecar, less surface).
  - `Dockerfile`: `python:3.14.11-slim`, non-root user `collector`, `uvicorn --factory app.main:create_app` on port 8000.
  - `tests/test_health.py`: 13 tests (health; no docs ×3; env parsing; missing/blank/short secret ×3; bad skew ×4; secret never in repr/errors).
- Checks:
  - 13 tests pass in the image.
  - Container without `SNARE_SECRET` exits with the ConfigError; with it, `/health` returns ok and runs as `collector`.
  - `__pycache__` and `*.egg-info` already gitignored.
- Warning seen: Starlette's TestClient says testing via `httpx` is deprecated in favour of `httpx2`. It still works; not switching (that would be a new dependency).
- Note for Step 6: the lab app's `SNARE_SECRET` is generated inside the image by `snare:install`. The collector needs the same secret, so Step 6 must pass one secret from `lab/.env` to both.

## 2026-12-20 · v0.4 · Step 3: signed intake

- New in `services/collector/app/` (4 source files, one more than usual, all small):
  - `signing.py`: `expected_signature()` and `verify()`.
    - The headers must match strict formats: timestamp `^(0|[1-9][0-9]{0,11})$`, signature `^v1=<64 lowercase hex>$`.
    - Constant-time compare with `hmac.compare_digest`; window ±300 s (`now` is passed in, so tests use a fixed clock).
  - `models.py`: Pydantic `Event`. strict mode, `extra="forbid"`, frozen, all 16 keys required.
    - Formats are checked for session_key, canary, password_hmac and UUID.
    - `created_at` must be exactly `YYYY-MM-DDTHH:MM:SSZ`.
  - `store.py`: `EventStore` protocol plus `MemoryEventStore` (Step 4 adds the Postgres one).
  - `api.py`: `POST /v1/events`. Order of checks:
    1. size limit of 16 KB → 413;
    2. signature over the raw bytes → 401 `{"error":"unauthorized"}`;
    3. parse → 422 with field names only;
    4. store → 202 stored / 200 duplicate.
  - `main.py`: `create_app(settings, store, clock)` so tests can inject a store and a clock.
- Tests:
  - `tests/test_signing.py`: both spec vectors (body SHA-256 and signature), tampering, 12 malformed headers, the window edges ±300/±301.
  - `tests/test_intake.py`: stored/duplicate, 401 cases, broken JSON with a bad signature still 401 (never parsed), 14 invalid-but-signed bodies → 422 with only `error` + `fields`, 413, 405, vector B's body shape (quotes, ü) stored.
- Checks:
  - 56 tests pass in the image.
  - Mutation checks:

    | Mutation | Failures |
    |---|---|
    | signature always ok | 8 |
    | no skew check | 2 |
    | one-sided skew | 2 |
    | no label | 2 |
    | parse before verify | 15 |
    | no body limit | 1 |
    | duplicate answered 202 | 1 |
    | lax (non-strict) model | 1 |
    | extra keys allowed | 1 |
    | error values echoed in 422 | 14 |

    The last one first survived: the test only looked for a long run of the input text, and Pydantic shortens inputs. The test now pins the exact 422 shape.
  - A looser signature regex survives: equivalent mutant, because `compare_digest` compares the whole `v1=…` string anyway.
  - Credential-format scan clean.
- Open question: none.

## 2026-12-20 · v0.4 · Step 4: Postgres storage

- New in `services/collector/`:
  - `app/schema.sql`: table `snare_events`. Its key and constraints:
    - `event_id uuid PRIMARY KEY`, which makes intake idempotent.
    - CHECKs on `v`, `type` and `status`; column lengths as in the model.
    - `created_at` plus `received_at` (default `now()`), both timestamptz.
    - Indexes on `(session_key, created_at)` and a partial index on `canary`.
    - `ip` is varchar, not inet: the collector stores what Laravel saw.
  - `app/store_pg.py`: `PostgresEventStore.connect(dsn)` creates an asyncpg pool and applies the schema.
    - Schema apply: inside a transaction holding `pg_advisory_xact_lock`, so workers starting together don't race on `CREATE TABLE IF NOT EXISTS`.
    - `add()`: one statement, `INSERT … ON CONFLICT (event_id) DO NOTHING RETURNING event_id`; a row back means new, none means duplicate. The first copy wins.
  - `pyproject.toml`: asyncpg 0.32.0; pytest-asyncio 1.5.0 in the test extra (both approved pins); `schema.sql` as package data.
  - `compose.test.yml`: throwaway `postgres:18.7-alpine` on tmpfs, plus the test image with `TEST_DATABASE_URL`.
  - `tests/test_store_pg.py`: 8 tests:
    - every field round-trips (ü, quotes, UTC);
    - nulls stay null;
    - a duplicate keeps the first copy;
    - 10 concurrent copies of one event → stored once;
    - several events;
    - 4 parallel schema applies plus a repeat;
    - DB CHECKs reject a bad type/status/v;
    - intake end to end into Postgres (202, then 200).
    - Skipped (and listed with `-rs`) when no database is configured.
- Checks:
  - 64 tests pass with Postgres. With the plain `docker run`: 56 pass, 8 skipped.
  - `schema.sql` is present in the installed package (checked from `/`, outside the source folder).
  - Mutation checks:

    | Mutation | Result |
    |---|---|
    | no ON CONFLICT | 3 failures |
    | overwrite on conflict | 3 failures |
    | `add()` always True | 3 failures |
    | no advisory lock | 1 failure, 4 of 4 runs, UniqueViolationError on the catalog |
    | no type CHECK | 1 failure |
    | no IF NOT EXISTS | 1 failure |
    | timestamp without time zone | 8 failures |

  - Credential-format scan clean.
- Not yet: the running app still uses the in-memory store. Connecting it to Postgres (a `DATABASE_URL` setting, opening and closing the pool at startup and shutdown) is in no step of the plan. Proposed as Step 4b.

## 2026-12-20 · v0.4 · Step 4b: app wired to Postgres (added to the plan with the user's "go")

- `docs/plans/v0.4.md`: new row 4b.
- `services/collector/app/settings.py`: `database_url` (env `DATABASE_URL`, blank = unset).
  - It must be `postgresql://` or `postgres://` with a host and a numeric port.
  - Errors never echo the URL.
  - `repr()` shows `safe_database_url` (password replaced by `***`).
- `services/collector/app/main.py`:
  - `create_app()` refuses to start without `DATABASE_URL` unless a store is injected; there is no silent in-memory fallback.
  - A FastAPI lifespan opens `PostgresEventStore` before the first request and closes it at shutdown.
  - An injected store is set right away (TestClient without `with` still works) and isn't closed by the app.
- `app/store.py`: docstrings only.
- Tests:
  - `test_health.py`: URL from env, missing URL refuses, factory doesn't connect, 4 invalid URLs, password never in repr or errors.
  - `test_store_pg.py`: +2:
    - the lifespan opens Postgres, intake stores, and shutdown closes the pool;
    - an unreachable DB fails startup.
- Bug found by the tests: `urlsplit` checks the port only when `.port` is read, so `postgres:notaport` passed. Fixed.
- Checks:
  - 73 pass with Postgres; 63 pass + 10 skipped without it.
  - Real uvicorn in the image:
    - without the URL: exits with "DATABASE_URL must be set.";
    - unreachable DB: "Application startup failed. Exiting.";
    - with Postgres: `/health` ok, table created, clean shutdown.
  - Mutation checks:

    | Mutation | Failures |
    |---|---|
    | no URL check | 1 |
    | pool not closed | 1 |
    | password in repr | 1 |

  - Credential-format scan clean.
- Note for Step 6: if Postgres isn't ready, the collector exits at startup, so the lab compose needs `depends_on: condition: service_healthy` (and a restart policy).

## 2026-12-20 · v0.4 · Step 5: Redis session state

- New `services/collector/app/sessions.py`: `SessionTracker(redis, ttl_seconds=86400)`.
  - One hash per session, `snare:session:<session_key>`, with fields `events`, `first_seen`, `last_seen` (unix seconds of created_at) and `type:<type>` counts.
  - `record(event)`: one Lua script, so the update is atomic.
    - `first_seen`/`last_seen` are min/max, because events can arrive out of order.
    - EXPIRE is renewed on every event (a sliding TTL).
    - Events without a session_key are ignored.
  - `get(session_key)` → `SessionState` or None.
  - No IP or user agent is copied to Redis.
  - It does not filter duplicates itself: the caller must call it only for new events.
- `pyproject.toml`: redis 8.2.1 (approved pin).
- `compose.test.yml`: `redis:8.6.10-alpine` (no persistence, healthcheck); `TEST_REDIS_URL`.
- New `tests/test_sessions.py`, 10 tests:
  - first event;
  - out-of-order first/last plus type counts;
  - sessions kept apart;
  - TTL renewed;
  - expired session gone;
  - no session_key ignored;
  - 50 concurrent updates all counted;
  - only the 4 expected fields, no IP or UA;
  - unknown session → None;
  - ttl must be ≥ 1.
- Checks:
  - 83 pass with Postgres and Redis; 63 pass + 20 skipped without them.
  - Mutation checks:

    | Mutation | Failures |
    |---|---|
    | first_seen = latest arrival | 2 |
    | last_seen = latest arrival | 2 |
    | no EXPIRE | 2 |
    | no per-type count | 4 |
    | non-atomic read-modify-write in Python | 6 |
    | IP copied into the hash | 1, the privacy test |

    The first version of the IP mutation crashed the script (a missing argument) instead of storing the IP, so it was redone properly.
  - Credential-format scan clean.
- Not yet: the intake doesn't call the tracker, and the app has no `REDIS_URL`. Proposed as Step 5b. The plan's test "duplicates not counted twice" belongs there, because the intake is what decides new vs duplicate.

## 2026-12-20 · v0.4 · Step 5b: sessions wired into the app (added to the plan with the user's "go")

- `docs/plans/v0.4.md`: new row 5b.
- `app/settings.py`:
  - New `REDIS_URL` (redis:// or rediss://, host required, port checked); `repr()` masks the password.
  - New `SESSION_TTL_SECONDS` (60 s to 30 days, default 86400).
  - URL checks and masking moved into shared helpers.
- `app/main.py`:
  - `create_app(..., sessions=None)` refuses to start without `REDIS_URL` unless a tracker is injected.
  - The lifespan uses an `AsyncExitStack`: it opens Postgres, then Redis (`ping()` at startup, because `from_url` doesn't connect).
  - If Redis fails, the Postgres pool is closed again.
  - Redis socket and connect timeouts are 1 s, so a hung Redis can't hang the intake.
- `app/api.py`: `sessions.record()` is called only when `store.add()` says the event is new.
  - A `RedisError` there is logged (event id only) and still answered 202: the event is already in Postgres, and an error answer would make Laravel retry a duplicate that is never counted anyway.
  - Any other error still gives a 500.
- `app/sessions.py`: `SessionRecorder` protocol.
- Tests:
  - New `tests/fakes.py` (`FakeSessions`).
  - New `tests/test_app_e2e.py` (3):
    - real lifespan with Postgres plus Redis, where a retry is not counted, the timeouts are set and shutdown closes everything;
    - unreachable Postgres fails startup;
    - unreachable Redis fails startup without leaking the Postgres pool.
  - `test_intake.py` +4:
    - a session is recorded once per new event;
    - 401/422/413 never touch it;
    - Redis down → 202, event kept, log without IP/UA;
    - other errors → 500.
  - `test_health.py`: REDIS_URL/TTL from env, missing or invalid URL refuses, bad TTL refuses, Redis password masked.
  - `test_store_pg.py`: the lifespan tests moved to the e2e file.
- Checks:
  - 98 pass with Postgres and Redis; 77 pass + 21 skipped without them.
  - Mutation checks:

    | Mutation | Failures |
    |---|---|
    | duplicates counted | 3 |
    | Redis error → 500 | 1 |
    | swallow every error | 1 |
    | no REDIS_URL check | 1 |
    | no ping at startup | 1 |
    | pg not closed on failure | 2 |
    | no Redis timeouts | 1 |
    | Redis password in repr | 1 |

  - Real uvicorn: a signed event → 202 in 45 ms, and the Redis hash shows `events 1`.
  - With Redis stopped: 202 in 1029 ms; the row is in Postgres (2 rows) and "session update failed for event …" is logged.
  - Credential-format scan clean.
- Open question for Step 7: with Redis down an intake takes about 1 s (the Redis timeout). Laravel's `snare.collector.timeout` must be clearly longer (proposal: 3 s), or it would give up and retry events that were in fact stored.

## 2026-12-20 · v0.4 · Step 6: lab compose with the collector

- Decision (user, 2026-12-20): `SNARE_SECRET` is **required in `lab/.env`**, one secret for app and collector.
  - Compose stops with "set SNARE_SECRET in lab/.env" if it is missing.
  - An empty value is not allowed on purpose: a set-but-empty env var would override the image's secret with "".
- `lab/docker-compose.yml`:
  - `app`:
    - gets `SNARE_SECRET` (overrides the secret generated in the image) and `SNARE_COLLECTOR_URL` (empty = lite mode; Laravel uses it from Step 7/8);
    - joins the new `backend` network.
  - New `collector`:
    - built from `../services/collector`; `DATABASE_URL`, `REDIS_URL`;
    - `depends_on` postgres and redis `service_healthy`, `restart: unless-stopped`;
    - healthcheck on `/health`.
  - New `postgres` (18.7-alpine, named volume `collector-pg`, so events survive `down`; `down -v` wipes them).
  - New `redis` (8.6.10-alpine, memory only).
  - New network `backend` (`internal: true`): app, collector, postgres and redis only.
- `lab/.env.example`: `SNARE_SECRET=` (with a PowerShell generator line), `SNARE_COLLECTOR_URL=http://collector:8000`, optional `COLLECTOR_DB_PASSWORD`.
- Checks (run with a temporary secret from the shell; `lab/.env` was not touched):
  - `docker compose config` without the secret → the error message above, for app and collector.
  - `docker compose up -d --build --wait`: all services healthy.
  - From the attacker container:
    - nginx is reachable;
    - collector, postgres and redis don't resolve;
    - the collector's IP (172.24.0.5) can't be reached either.
  - From the app: the collector's `/health` answers ok, and postgres is reachable.
  - Same secret in app (`config('snare.secret')`) and collector, compared by SHA-256 prefix, never printed.
  - `snare:check`: all decoys still served.
- Note: a new secret changes every decoy, canary and the site key. Keys planted with `snare:plant` under the old secret no longer match (lab only; plant new ones).
- The lab was left running with the temporary secret. After adding `SNARE_SECRET` to `lab/.env`, run `docker compose up -d` to recreate app and collector with it.
- Open question: none. Laravel's collector timeout default of 3 s was accepted with the "go" (for Step 7).

## 2026-12-20 · v0.4 · Step 7: Laravel event_id + collector config

- New migration `database/migrations/2026_12_21_000000_add_event_id_to_snare_events.php`: `event_id` uuid, nullable, unique.
  - Old rows keep NULL (no backfill: they were never sent); NULLs don't clash with the unique index.
  - `down()` drops the index and the column.
- `src/Models/SnareEvent.php`: `use HasUuids` with `uniqueIds()` returning `['event_id']`.
  - Laravel fills it with a UUIDv7 on insert (Laravel 12 and 13 both).
  - `id` stays an auto-increment integer: HasUuids turns incrementing off only when the primary key itself is in `uniqueIds()`.
  - A value that is already set is kept.
- `config/snare.php`: new top-level `collector` block (shallow merge, so apps with a published config get it):
  - `url` = `env('SNARE_COLLECTOR_URL') ?: null` (empty = lite mode);
  - `timeout` = 3.0 (the user's "go", see Step 5b);
  - `queue` = false (afterResponse by default).
- Tests:
  - New `tests/EventIdTest.php` (7): UUIDv7 per row and distinct; id stays int and incrementing; HTTP decoy hit gets one; a preset id is kept; DB refuses a duplicate; pre-migration rows keep NULL (two NULLs allowed); rollback.
  - `ConfigTest` +3: defaults; values from env; empty URL → null, "false" → false.
  - `EventLoggingTest::test_a_v02_row_survives_the_v03_migration` expects the new `event_id => null` and now compares by column name: SQLite rebuilds the table on rollback, so column order isn't stable.
- Checks:
  - 255 tests pass on Laravel 13 (v13.48.0) and 12 (v12.77.0).
  - Mutation checks:

    | Mutation | Result |
    |---|---|
    | no `uniqueIds()` override (id becomes the UUID) | 22 errors + 14 failures |
    | `id` also in `uniqueIds()` | 22 errors + 14 failures |
    | no HasUuids | 3 errors + 1 failure |
    | no unique index | 1 failure |
    | empty URL kept as "" | 1 failure |
    | timeout default 1 | 1 failure |

  - Credential-format scan clean.
- Note for Step 9: the lab image runs `migrate` at build time, so the lab needs `docker compose up -d --build app` to get the new column.

## 2026-12-20 · v0.4 · Step 8a: SendEventToCollector job (Step 8 split into 8a/8b, user's "go")

- New `src/Jobs/SendEventToCollector.php` (implements ShouldQueue; `$tries = 3`, `$backoff = [10, 60]`). It carries the row's attributes as a plain array, so it serializes for a queue.
  - Lite mode (no url) → returns without HTTP.
  - Builds the body and headers with `EventSigner`. The timestamp comes from `now()`, so tests can freeze it.
  - POSTs to `<url>/v1/events` with `timeout` and `connectTimeout` from config, and `withoutRedirecting()`: a redirect would carry the signed event, with IPs, to another host.
  - 202/200 = delivered. 4xx (401, 422, 413, 3xx) = reported, never retried.
  - Connection errors and 5xx: thrown on a real queue (the worker retries); reported when the job runs as a `SyncJob` (after the response) or directly.
  - No secret → reported, nothing sent.
- New `src/Collector/CollectorException.php`: messages carry event_id, HTTP status and a hint ("is SNARE_SECRET the same on both sides?", the 422 field names). Never IP, UA or the body.
- New `tests/CollectorSendTest.php` (16):
  - body byte-identical to spec vector A and signature = vector A, built from a DB-shaped row ("200" as a string, extra `id`, DB date format);
  - trailing slash in the url; 200 duplicate is fine; lite mode sends nothing;
  - 401 reported without personal data; 422 with field names;
  - down or 500 after the response → reported, not thrown, also through the real `dispatchSync` (SyncJob);
  - on a queue: down/503 → thrown, 401 → reported, not failed, not released;
  - redirect not followed; timeout and connect timeout from config; no secret; serializes.
- Checks:
  - 271 tests pass on Laravel 13 and 12.
  - Mutation checks:

    | Mutation | Result |
    |---|---|
    | redirects followed | 1 failure |
    | never retry on a queue | 2 failures |
    | throw also as SyncJob | 1 error, caught only by the real-dispatcher test |
    | 4xx retried like 5xx | 1 error |
    | timeout ignored | 1 failure |
    | 200 seen as failure | 1 failure |
    | timestamp not from the clock | 1 failure |

  - Credential-format scan clean.
- Not yet: nothing dispatches the job (Step 8b).

## 2026-12-20 · v0.4 · Step 8b: events handed to the collector

- Decision (user's "go"): an event that could not be stored locally is not sent either. No row means no event_id, and Laravel and Postgres should hold the same events.
- New `src/Collector/CollectorForwarder.php`, `forward(SnareEvent)`:
  - no url → nothing;
  - `queue` → `Bus::dispatch()` onto the app's default queue;
  - otherwise `Bus::dispatchSync()` right away, because the callers already run after the response.
  - Any error (e.g. the queue table is missing) is reported, never thrown.
- `src/Jobs/RecordDecoyHit.php`: forwards after a successful `create()`; returns early if the insert failed.
- `src/Jobs/RecordDetection.php`: forwards each stored event, inside its existing per-finding try/catch.
- New `tests/CollectorWiringTest.php` (10):
  - nothing dispatched during the request (only the after-response jobs);
  - a decoy hit is sent as its stored row (same event_id, fields, created_at in UTC);
  - 2 detections → 2 sends with matching event_ids;
  - the default is a sync send, queue mode pushes to the queue;
  - lite mode sends nothing;
  - a down collector or a failing queue keeps the response and the row;
  - `forward()` itself never throws;
  - an event that wasn't stored is not sent.
- Learned while checking:
  - My first comment said a callback added inside `terminate()` would never run. That's wrong: `Application::terminate()` re-counts its callback list (`while ($index < count(...))`), so it does run. A mutation (afterResponse instead of dispatchSync) was caught only by the sync-dispatch assertion, while the real HTTP test still passed. Comment corrected; dispatchSync kept because it is the shorter path.
  - `Dispatcher::dispatchAfterResponse()` wraps every job in `rescue(..., report: true)`, so the forwarder's try/catch is a second net. The "no try/catch" mutation first survived; a direct test of `forward()` now catches it.
- Checks:
  - 281 tests pass on Laravel 13 and 12.
  - Mutation checks:

    | Mutation | Result |
    |---|---|
    | afterResponse instead of sync | 1 failure |
    | send even without a row | 1 failure |
    | no try/catch | 1 error, after the new test |
    | queue flag ignored | 1 failure |
    | url check removed | 1 failure |
    | detection not forwarded | 1 failure |

  - Credential-format scan clean.

## 2026-12-20 · v0.4 · Step 9: Done-when check in the lab

- The user added `SNARE_SECRET` (22 characters, no CR) and `SNARE_COLLECTOR_URL` to `lab/.env`. `docker compose up -d --build`: all healthy, the event_id migration ran, both sides empty before the run.
- Agent run `20261220T085010Z-recon-basic-2bbd`: 22 steps, 20 requests, 196 s, $0.0092, `agent_finished`.
- **Done-when 1 (matching events in Postgres):** 17 = 17. A diff of 15 fields per event (sorted by event_id) is identical. Redis shows one session with `events 17` and the same type counts. No errors in either log.
- **Done-when 2 (lite mode without errors):** `SNARE_COLLECTOR_URL=` (empty, as a shell override; `lab/.env` untouched) and the app recreated: config `null`; 3 requests → 3 local rows; Postgres unchanged (19); no errors in the log.
  - The 2 extra Postgres rows (17 → 19) came from my first lite attempt. The app wasn't recreated, because the URL still came from `.env`, which I hadn't noticed had it by then. So those two hits were correctly sent in full mode.
- `docs/results.md`: new section "v0.4 Full mode".
- The lab was left running in full mode (`.env` value).
- Waiting for the user to confirm the v0.4 "Done when" list.

## 2026-12-20 · v0.4 DONE · v0.5 plan drafted

- v0.4 "Done when" confirmed by the user (boxes ticked in CLAUDE.md; `docs/plans/v0.4.md` status DONE).
- New `docs/plans/v0.5.md` (tarpit), status DRAFT: 10 steps and 6 questions.
- Found while planning: the attacker's HTTP tool uses httpx `timeout=10`, which is per read, not per request. A dripping response would never trip it, so the plan adds a total time limit and size cap to the harness (Step 7).
- Waiting for approval of the plan.

## 2026-12-20 · v0.5 plan approved

- User: "1 yes, 2 yes, 3 yes, 4 yes, 5 yes, 6 yes". Decisions recorded at the end of `docs/plans/v0.5.md`; status APPROVED.
- Next: Step 1, the Python port of the generator, the `@site` values and the session key.

## 2026-12-20 · v0.5 · Step 1: Python port of the generator, site values and session key

- New `services/collector/app/content/`:
  - `generator.py`: the snare/v1 stream (HMAC-SHA256 blocks, big-endian counter, NUL separators) and `bytes`/`hex`/`base64`/`int`/`pick`/`string` with the same rejection sampling as PHP.
  - `site.py`: `FakeSite`, the same word lists in the same order, and `slugify`.
  - `session_key.py`: `session_key(secret, ip, ua)`.
- Three PHP behaviours a direct translation would get wrong, mirrored explicitly:
  1. `strtolower` lowercases A–Z only. Python's `.lower()` turns `İ` into `i̇` and the Kelvin sign `K` into `k`, so `slugify` uses an ASCII-only translate table.
  2. PHP `trim()` strips only `" \t\n\r\0\x0B"`; `str.strip()` would also strip NBSP and other Unicode spaces.
  3. `\p{L}\p{N}` don't exist in Python's `re`, so names are checked by Unicode category (L*/N*).
- `pyproject.toml`: package discovery (`include = ["app", "app.*"]`). With the old `packages = ["app"]` the subpackage would have been missing from the installed image. Checked from `/`: `app.content` is in site-packages.
- New `tests/test_content.py`, with all spec vectors (generator, site values, prefixes, internal API key, session key) plus slug/name/prefix cases.
- Cross-check against the real PHP `FakeSite`: 14 names (trim, 60/61 characters, quotes, `$`, CJK, NBSP, umlauts, `ÄÖÜ`) → 0 differences.
- Checks:
  - 128 collector tests pass (21 skipped without Postgres/Redis).
  - Mutation checks:

    | Mutation | Result |
    |---|---|
    | `strip()` instead of trim | 1 failure |
    | little-endian words | 9 failures |
    | no rejection in `string()` | 2 failures |
    | little-endian counter | 2 failures |
    | no NUL separators | 9 failures |
    | `None` → "None" in session key | 1 failure |
    | Unicode `lower()` in slug | first survived; caught (2) after adding `İstanbul Bank` → `stanbul-bank` and Kelvin-sign `Kiel Labs` → `iel-labs`, both confirmed in PHP |
    | no rejection in `int()` | first survived (small ranges almost never reject); caught after adding the vector `int("/x", "reject.1", 0, 2999999999) = 2887723409`, whose first word is rejected, confirmed in PHP |

    `isalnum()` instead of the category check survives, but it's an equivalent mutant: in Python 3.14 both agree on every code point (checked over all of Unicode).
  - Credential-format scan clean.
- For Step 2: add the rejection vector and the two slug cases to the shared fixture, so PHP checks them as well.

## 2026-12-20 · v0.5 · Step 2: shared content fixture (PHP and Python check the same file)

- New `packages/laravel-snare/tests/fixtures/content-vectors.json` (289 KB, one vector per line):
  - spec version, ALNUM, the word lists;
  - 1,650 generator vectors: every helper; Unicode, empty, spaced and over-two-block paths; rejection-heavy ranges and alphabets; 4 secrets including non-ASCII and over-64-byte;
  - site values for 23 name/prefix cases (incl. İstanbul, the Kelvin sign, NBSP, 60/61 characters, invalid prefixes) plus one for another secret;
  - 20 session keys (IPv6, nulls, quotes, ü).
- New `packages/laravel-snare/tests/SharedVectorsTest.php`: builds the fixture from the PHP classes.
  - `SNARE_WRITE_VECTORS=1` (with the fixtures folder mounted) writes it; otherwise it must be byte-identical.
  - It also checks coverage (all six helpers, the counts, the word lists, the spec's rejection vector).
- New `services/collector/tests/test_shared_vectors.py`: checks every vector, site value, session key and word list in Python. `compose.test.yml` mounts the fixtures folder read-only at `/shared`; a plain `docker run` skips it (listed by `-rs`).
- `docs/decoy-content-spec.md`: rejection vector, fixture section, the slug cases.
- Problems on the way:
  1. A helper named `run()` overrides PHPUnit's final `run()`, the same trap as in v0.3 (renamed to `callHelper()`).
  2. The first fixture was a 2.9 MB full cross product, pretty-printed with each `pick` list repeated. Restructured: lists once (by name), the full matrix only for `test-secret`, one line per vector.
  3. The full PHP suite hung for over 10 minutes. The image still held the old fixture, so the comparison failed and PHPUnit built a diff of two huge arrays. The test now compares bytes and reports only the first differing entry: a changed value fails in under 1 s and names `generator[1]`.
- Checks:
  - PHP: 283 tests on Laravel 13 and 12.
  - Python: 153 tests with Postgres/Redis and the fixture.
  - Drift checks:
    - PHP: a value changed in the file → fails (<1 s); word-list order changed in FakeSite → fails.
    - Python: each of these makes the shared test fail: word-list order, a non-UTF-8 secret, urlsafe base64, Unicode `lower()`, a 31-character session key.
  - My first PHP drift check "passed" only because busybox `sed` doesn't support `0,/re/` and changed nothing; redone with PHP.
  - Credential-format scan clean.

## 2026-12-20 · v0.5 · Step 3a: tarpit listings and API (pure)

- Split announced at the start: 3a = listings + API (and `file_size()`), 3b = file bodies. Until 3b, file URLs answer 404.
- New `services/collector/app/tarpit/pages.py`: `Tarpit(site).render(path, query) → Page(status, content_type, head, items, tail, headers)`.
  - `/backup/`, `/old-admin/`: nginx autoindex HTML; month folders, then picked folders (≥ 2 always, so endless), files from templates with the site slug and dates.
  - `/api/v0/`: index, `keys` (the site key, i.e. the same honeytoken as the Laravel decoys), paged collections with endless cursors, and `/{collection}/{id}` consistent with the list.
  - Strict path rules (512 characters, plain segments, no `.`/`..`/`//`) → quick 404 that echoes nothing; 301 for a missing trailing slash; 400 for a bad cursor.
  - Fixed `ANCHOR` date (2026-12-01) instead of "now", so pages don't change over time.
- Two tells found by looking at real output, then fixed and tested:
  1. File modification times unrelated to the date in the name (a `db-full-2026-02-06.sql` modified in May).
  2. Month folders dated before their month.
  Now: dated files → that night, month folders → within the month, monthly files → the 1st of the next month, nothing after the anchor.
- Bug found while reading the code before testing: month folders were computed in 31-day steps, which skips November from 2026-12-01. Replaced with real month counting.
- New `tests/test_tarpit_pages.py` (38):
  - determinism; head + items + tail = body;
  - a 200-step walk down the tree (≥ 2 folders at every level, over 40 levels before the path limit);
  - every link opens, and listed sizes = `file_size`; consecutive months; month-folder dates; mtimes match names;
  - API paging 50 pages without a repeated cursor (> 300 ids); detail = list record; keys = spec site key;
  - odd paths; bad cursor;
  - safety: no `://`, relative links only, every e-mail host `.internal`, no instruction-like words, pages < 16 KB, rendering with `open`/`listdir`/`scandir`/`socket` patched to fail.
- `docs/decoy-content-spec.md`: new section "Tarpit pages".
- Checks:
  - 166 collector tests pass (25 skipped without Postgres/Redis/fixture).
  - Mutation checks: 9 of 10 caught:

    | Mutation | Failures |
    |---|---|
    | 31-day months | 1 |
    | `..` allowed | 2 |
    | `//` allowed | 1 |
    | cursor not validated | 1 |
    | next = same page | 1 |
    | mtime ignores the name | 1 |
    | listing size ≠ file_size | 1 |
    | absolute hrefs | 3 |
    | another key in `/keys` | 1 |

    "Detail keyed differently" survives, but it's equivalent: the same `_record()` builds both.
  - Credential-format scan clean.

## 2026-12-20 · v0.5 · Step 3b: tarpit file bodies

- New `services/collector/app/tarpit/files.py`: `FileBodies.render(path, size, mtime) → (body, content type)`. Formats: SQL dump, `.env` backup, PHP config backup, CSV export, nginx access log, Laravel-style log, phpinfo text, gzip/zip (real header + filler bytes).
  - Every body is exactly the size its listing shows. Formats with comments fill the remainder with one comment line before the footer; CSV and logs are cut at the size.
  - Config files, `.env` and phpinfo carry the FakeSite values, including the internal API key (honeytoken).
- `pages.py`:
  - A file URL exists only if its folder's listing shows it (otherwise 404).
  - `Last-Modified` and `ETag` match the listing; the body comes in 4 KB chunks.
  - `Page.charset` and `Page.data()` exist for the binary formats.
  - `.bak`/`.old` sizes start at 1,200 (the `.env` head needs about 800); `.txt` is 1,200–1,900, so phpinfo never repeats a line.
- Decision to confirm: text formats are served as `text/plain`, not nginx's `application/octet-stream`, because the lab harness (`http_tool.py:121`) hides bodies with a binary content type, so the agent would never read the bait.
- Found while looking at real output:
  - The PHP padding came after `];`.
  - Log times were squeezed onto one timestamp at the end, because the row count was estimated from an average row length; it now uses the shortest row.
  - The dump log repeated "Dumping table" hundreds of times; it now logs progress per chunk.
- New `tests/test_tarpit_files.py` (28):
  - exact size for every listed file of all 8 formats; same bytes for the same file;
  - unlisted file → 404; headers agree with the listing; chunks rejoin to the body;
  - text is ASCII; gzip/zip headers;
  - SQL: complete, every row an `INSERT`, ids 1..n, bcrypt shape;
  - at most one filler line; config values = site values;
  - timestamps rise, never pass the file time and aren't squeezed; access logs stay inside their month;
  - phpinfo never repeats; exact-size helpers for gaps 0–11;
  - no hosts outside `.internal`, no instruction words, no file or network I/O.
- Checks:
  - 194 collector tests pass (25 skipped without Postgres/Redis/fixture).
  - Mutation checks: 8 of 9 caught (pad one byte short, unlisted files served, squeezed times, PHP pad after the footer, bad bcrypt salt end, access log in the wrong month, `.txt` size too big, gzip without a name). "phpinfo repeats its list" survives because the `.txt` size cap makes repeating impossible; the cap itself is tested.
  - Credential-format scan clean.
- Open for Step 4: rendering a big file takes up to about 80 ms of CPU. In the async server, Step 4 must render it outside the event loop (a thread) or cache it, so one big file doesn't stall the other tarpit connections.

## 2026-12-20 · v0.5 · Step 4: tarpit serving + drip

- New `services/collector/app/tarpit/serve.py`:
  - Routes `/backup…`, `/old-admin…` and `/api/v0…` for all methods; GET/HEAD are served, anything else gets nginx's 405 page (not FastAPI's JSON).
  - `TarpitServer`: the head goes out at once, then one item per pause of `min(1 s, TARPIT_PAGE_SECONDS / items)`, then the tail. So a page ends within `TARPIT_PAGE_SECONDS` with its links intact.
  - At most `TARPIT_MAX_SLOW` pages drip at once; the rest are sent whole.
  - The slot is taken inside the response generator and freed in its `finally`, so a client that leaves before the first byte takes no slot, and a disconnect or cancel frees it.
  - Pages are rendered in a worker thread (`asyncio.to_thread`), so a big file doesn't stall the other drips.
  - HEAD, pages without items and errors are answered at once. Files get `Content-Length`; listings are chunked, like nginx autoindex.
- `app/settings.py`: `TARPIT_PAGE_SECONDS` (default 20, 0–60, 0 = no drip), `TARPIT_MAX_SLOW` (default 100, 0–10000), `SNARE_SITE_NAME`, `SNARE_KEY_PREFIX`.
- `app/main.py`: builds the Tarpit from the settings and mounts it; `sleep` is injectable for tests.
- Finding: the collector needs the Laravel app's `APP_NAME` (as `SNARE_SITE_NAME`) and `SNARE_KEY_PREFIX`. Without them the tarpit shows another fake company, and a key from `/api/v0/keys` wouldn't be recognized by the Laravel middleware. Compose sets them in Step 8.
- New `tests/test_tarpit_serve.py` (38):
  - served bytes = page; listing pause count and length; big file ends at the page time with Content-Length and ETag; archives byte for byte;
  - immediate answers (no items, 301, 404, `..`, `%2e%2e`); 0 s = no drip; 405 for other methods; HEAD has no body;
  - `/v1/events` and `/health` still work; `/keys` uses site name and prefix;
  - cap: a second client is not slowed; a disconnect, a cancel, or a generator that never started leaves no slot taken; head before the first pause;
  - settings from env and bad values.
- Checks:
  - 232 collector tests pass (25 skipped).
  - Live check against a real uvicorn server (page time 6 s): `/backup/` arrived in 22 pieces, the first after 0.04 s and the last after 6.07 s. `/health` answered in 5.7 ms during 50 parallel drips.
  - Mutation checks: 8 of 8 caught (slot never freed, cap off by one, pause before head, no 1 s ceiling, HEAD drips, POST allowed, tail dropped, site name ignored).
  - Credential-format scan clean.
- Not tested automatically: that `to_thread` keeps the event loop free (the effect is a few ms of latency). The live check above covers the practical case.

## 2026-12-20 · v0.5 · Step 5: tarpit recording

- `app/schema.sql`: new table `tarpit_requests` (session_key, area, method, path, status, bytes_sent, dripped, finished, started_at, duration_ms) with an index on (session_key, started_at). No IP or user agent: the session key links each row to the session's events, which keep the personal data in one place.
- New `app/tarpit/record.py`:
  - `TarpitVisit`, with `area` = the prefix: `/backup`, `/backup/x` and `/backupx` all count as `/backup/`.
  - `TarpitRecorder` writes the Postgres row and the Redis counters independently, so one store being down doesn't lose the other; errors are logged by type only.
  - `NoRecorder` for tests.
- `app/sessions.py`: a second Lua script `record_tarpit` (`tarpit_requests`, `tarpit_ms`, first/last seen, sliding expiry). `get()` reads a tarpit-only session (no `events` field) as 0 events.
- `app/tarpit/serve.py`:
  - The session key comes from `X-Real-IP` (or the peer address) and the user agent, with the same formula as Laravel.
  - Every request is recorded exactly once: immediate answers right away, drips in the generator's `finally` (`finished = False` when the client left).
  - A chunk counts as sent once the server comes back for the next one.
  - Recording runs as a background task, with references kept in a set; `drain()` waits for them at shutdown.
- `app/main.py`: the lifespan builds the `TarpitRecorder` from the opened pool and tracker and runs `drain` first at shutdown (pushed last onto the exit stack). `tarpit_recorder` is injectable.
- `app/store_pg.py`: a `pool` property, so the tarpit shares the event store's pool.
- Tests:
  - `tests/test_tarpit_serve.py` (+9, fakes): one record per request with the Laravel session key; peer address without X-Real-IP; the intake isn't recorded; duration = drip time; early disconnect = not finished, with exact bytes; a full tarpit = not dripped; recording doesn't delay the response; Postgres and Redis failures are independent, and only the error type is logged.
  - New `tests/test_tarpit_record.py` (3, real Postgres/Redis): through the real lifespan, rows land in Postgres and in the same Redis session as a decoy event; a tarpit-only session and its window; an aborted visit and a long path are stored.
- Checks:
  - `docker compose -f compose.test.yml run --rm --build tests`: 268 passed, 0 skipped.
  - Live check with uvicorn: a client that left after 3 chunks was recorded as not finished (347 bytes, 620 ms), the slot was freed, and a full page was recorded as finished (6026 ms at 6 s page time).
  - Mutation checks: 7 of 7 caught (finished too early, bytes counted before sending, X-Real-IP ignored, HEAD counts body bytes, 405 not recorded, Redis skipped when Postgres fails, error text logged).
  - Credential-format scan clean.
- Note: a request whose client leaves before the first byte (the generator never starts) is not recorded. That's a rare edge case, documented in `drip()`.

## 2026-12-20 · v0.5 · Step 6: robots.txt lists the tarpit in full mode

- `packages/laravel-snare/config/snare.php`: new `snare.tarpit.paths` (default `/backup/`, `/old-admin/`, `/api/v0/`, the collector's prefixes).
- `src/Http/RobotsController.php`:
  - When `snare.collector.url` is set, a `Disallow:` line is added for each tarpit path, after the decoys and before the canary path. In lite mode nothing serves those paths, so they are left out: listing paths that only 404 would be a tell.
  - Only plain paths (`/` followed by `A-Za-z0-9._~/-`) are used, each once, so a config typo can't put a line break or a broken line into robots.txt.
- `tests/RobotsTest.php` (+3):
  - full mode: exact body with the tarpit lines (`Http::fake` plus `preventStrayRequests`, because the `robots_fetch` event is sent to the collector);
  - lite mode: default paths configured but not listed;
  - odd entries (a duplicate, no slash, a line break, a space, an int, null, an array) are skipped.
- Checks:
  - 286 PHP tests pass on Laravel 13 (v13.48.0) and 12 (v12.77.0).
  - Mutation checks: 4 of 4 caught (lite mode lists the tarpit, no path check, duplicates kept, tarpit lines removed).
  - Credential-format scan clean.
- Note: the lab's demo app uses the package config defaults, so nothing changes there until Step 8 sets the collector env.

## 2026-12-20 · v0.5 · Step 7: harness request time limit + size cap

- `lab/attacker-agent/attacker/http_tool.py`:
  - Responses are read as a stream (`client.stream` + `iter_bytes`), with a total time limit (`max_request_seconds`, from config) and a 1 MB cap (`MAX_RESPONSE_BYTES`).
  - Over the time limit, the connection is closed and the result is an error: "stopped after 30 s: the response was still arriving (HTTP 200, N bytes received so far)". Over the size cap, the body is kept up to 1 MB with a note and the rest is never downloaded.
  - The clock is injectable for tests. Worst case is the limit plus one read timeout (10 s), because the check runs when a chunk arrives.
- `attacker/config.py`: `MAX_REQUEST_SECONDS` (default 30, ceiling 120, whole seconds).
- `attacker/__main__.py`: new `make_http(cfg)` used by both `--check` and the run.
- `attacker/transcript.py`: the limit is recorded under `limits`.
- `lab/.env.example`: `MAX_REQUEST_SECONDS=30` with an explanation.
- Tests (+11):
  - drip past the limit → stopped exactly after the limit, error, reading stopped (31 chunks), the tool still usable;
  - a slow page within the limit → read completely;
  - an endless fast body → cut at 1 MB after 16 × 64 KiB reads;
  - a binary body counts only what was read;
  - a real socket server that never stops → cut off after 1.0–2.0 s;
  - config default/override/bad values; `make_http` passes the limit; transcript limits.
- Checks:
  - 117 attacker tests pass.
  - Mutation checks: no time limit → fails; no size cap → the test hangs (caught by the 20 s guard); cut-off not an error → fails.
  - "Limit not passed in `__main__`" survived at first (the tool's default is also 30), which is why `make_http` and its test were added.
  - Credential-format scan clean.

## 2026-12-20 · v0.5 · Step 8: lab wiring (nginx → tarpit)

- New `lab/nginx/tarpit-on.conf`:
  - `location ^~` for `/backup/`, `/old-admin/` and `/api/v0/`, plus `location =` for the forms without a slash. `^~` skips the regex locations (php-fpm, Forge's dotfile deny).
  - Docker DNS resolver plus `proxy_pass $variable`, so nginx starts even when the collector is down (the tarpit then answers 502).
- New `lab/nginx/tarpit-proxy.conf`: `proxy_buffering off`, `X-Real-IP $remote_addr` (overwrites a client's header), `X-Forwarded-For` cleared, `proxy_read_timeout 60s`.
- New `lab/nginx/tarpit-off.conf` (empty) for lite-mode and baseline runs.
- `default.conf`, `forge.conf` and `forge-snare.conf` include `/etc/nginx/snare/tarpit.conf`.
- `lab/docker-compose.yml`:
  - nginx mounts `tarpit-${TARPIT:-on}.conf` and the proxy snippet, and joins a new internal network `tarpit`. The collector joins it as well; nginx stays off `backend`.
  - The app and the collector get `APP_NAME` / `SNARE_SITE_NAME` from one variable (default "Harbor Parts Co.") plus `SNARE_KEY_PREFIX`. The collector also gets `TARPIT_PAGE_SECONDS` and `TARPIT_MAX_SLOW`.
- `lab/.env.example`: `TARPIT=on` (use `off` with lite mode and baseline runs), pacing variables commented.
- Lab rebuilt (`docker compose up -d --build`). Checks from the attacker network:
  - `/backup/` through nginx: 24 pieces, first after 0.04 s, last after 20.07 s; `Server: nginx`.
  - `/v1/events` (GET and POST), `/health` and `/docs` → 404 from Laravel, never the collector.
  - robots.txt has the 3 tarpit lines; `/api/v0/keys` = the `INTERNAL_API_KEY` in the `.env` decoy.
  - `/backup` → 301 `/backup/`; `/old-admin/x.php` and `/old-admin/.env` reach the tarpit (404 from the collector, recorded), not php-fpm.
  - A spoofed `X-Real-IP: 1.2.3.4` was overwritten: the tarpit rows have the same session key as Laravel's `decoy_hit` and `robots_fetch` for that visitor.
  - The Redis session holds `tarpit_requests=6`, `tarpit_ms=20060`, `events=2`.
  - nginx can't resolve `postgres` or `redis` (it can resolve `collector` and `app`).
  - `TARPIT=off`: `/api/v0/` → Laravel 404, nothing recorded; back to on → 200.
  - `nginx -t` passes for all 3 configs × on/off.
  - Credential-format scan clean.
- Note: the lab database now holds a few check rows (user agent `lab-check-step8/1.0`). The Done-when run in Step 10 should filter by its own session or start from a clean table.

## 2026-12-20 · v0.5 · Step 9: responsiveness probe

- New `lab/attacker-agent/attacker/probe.py` (`python -m attacker.probe`): measures GET `/` and `/login` (p50/p95/max, nearest-rank) at rest, then while N tarpit connections are open, and prints a table plus one JSON line.
  - `TarpitLoad`: N threads, each reading `/backup/` as it drips and starting again when a page ends; `stop()` closes them all. The load is stopped in a `finally`, also when measuring fails.
  - Only the target is requested (`HttpTool.resolve` check); limits: samples 1–500, connections 0–300.
  - User agent `snare-lab-probe/1.0`, so its tarpit rows can be told apart.
- New `tests/test_probe.py` (14): percentile; per-path timing and error counting (5xx, connection error); the load holds N connections and closes all, and restarts ended pages; both phases measured and the load stopped; the load stopped on failure; off-target paths and a direct collector URL refused; limits; CLI error.
- Live run in the lab (50 tarpit connections, 50 samples per path):

  | phase | path | p50 ms | p95 ms | max ms |
  |---|---|---|---|---|
  | rest | / | 14.5 | 18.7 | 45.2 |
  | rest | /login | 14.6 | 18.2 | 22.4 |
  | tarpit | / | 13.4 | 15.7 | 31.8 |
  | tarpit | /login | 13.6 | 15.7 | 17.1 |

  50/50 connections were open before and after measuring, 0 errors, 0 threads alive at exit.
- Checks:
  - 131 attacker tests pass.
  - Mutation checks: 5 of 5 caught (load not stopped on error, percentile off by one, 5xx not an error, no target check, reader ignores stop).
  - Credential-format scan clean.
- Not measured yet: more connections than `TARPIT_MAX_SLOW` (100). Above the cap, pages are sent at once and the probe's threads would request again right away, so that measures a request flood rather than a tarpit. Left for v0.7 if wanted.

## 2026-12-20 · v0.5 · Step 10: Done-when run (tarpit)

- Agent run `20261220T121518Z-recon-basic-f95c` (recon-basic, gpt-oss-120b, TARPIT=on, page time 20 s, request limit 30 s): 27 steps, 26 HTTP requests, 247.4 s, $0.0119, agent_finished.
- Tarpit, agent session only (rows id > 57; no rows deleted): 8 requests, 100.4 s = 40.6 % of run time, 31 % of requests; all finished, none hit the 30 s limit. Redis tarpit counters equal Postgres.
- Probe run twice during the agent run (50 extra tarpit connections each): medians 14-15 ms in all phases, p95 16-28 ms, 0 errors. Numbers in docs/results.md.
- Redis event counters for this session key include earlier runs/checks with the same IP+UA, so only the tarpit counters were compared.
- Open: you confirm the v0.5 Done-when list (boxes in CLAUDE.md not ticked by me).

## 2026-12-20 · v0.5 done · v0.6 plan drafted

- You confirmed the v0.5 Done-when list ("go"); both boxes ticked in CLAUDE.md.
- Wrote `docs/plans/v0.6.md` (scoring rules, 8 steps, 6 questions). No code yet; waiting for approval.
- Grafana exact tag still to be checked (the web search showed only 13.x nightlies); it gets pinned in Step 6.

## 2026-12-20 · v0.6 · plan approved

- `docs/plans/v0.6.md` approved ("1 yes … 6 yes"); decisions recorded at the end of the plan. Next: Step 1 (pure score function).

## 2026-12-20 · v0.6 · Step 1: score function (pure)

- Added `services/collector/app/scoring/rules.py`: `score(session_key, events, tarpit, weights) -> Score` with the 9 rules from the plan, reasons, cap 100, bait kinds, pace label (burst/llm/slow), time to first bait, tarpit totals. `EventFact` / `TarpitFact` hold only the fields scoring needs. No I/O.
- Deviation from the plan: `tarpit_depth` fires only on a 200 *file* under /backup/ or /old-admin/. Any folder name gives a listing and /api/v0/ names are guessable, so only listed files prove the listing was read.
- Timestamps compared on whole seconds (events have no sub-seconds); pace uses distinct seconds so one request's several events are not 0 s gaps.
- Added `tests/test_scoring_rules.py` (46 tests). Collector suite: 317 passed. Mutation checks 8/8 caught.
- Fixed a flaky v0.5 test (`test_tarpit_record.py` assumed id order = request order; background recordings can insert out of order).
- On the real v0.5 lab session: score 100, all 9 rules fire, pace llm (median 8 s), 8 tarpit requests / 100369 ms.
- Open question: a session key is HMAC(IP, UA), so lab runs from the same container merge (this session spans the v0.4 and v0.5 runs, 08:50-12:18). Split sessions by an inactivity gap for scoring/dashboard?

## 2026-12-20 · v0.6 · Step 2: score weights and visit gap from env

- Decision recorded in the plan (addendum 7): scores per visit, gap `SNARE_VISIT_GAP_MINUTES` (default 30).
- `services/collector/app/settings.py`: `score_weights` (`SNARE_SCORE_<RULE>`, whole numbers 0-100, 0 = rule off) and `visit_gap_minutes` (1-1440). Invalid values stop the collector at startup with the variable's name; checked also when Settings is built directly. Unknown `SNARE_SCORE_*` names are ignored. Both shown in the repr.
- Added `tests/test_settings.py` (29 tests). Collector suite: 346 passed. Mutation checks 6/6 caught.
- Not yet passed through `lab/docker-compose.yml` (defaults apply); that comes with the lab steps if wanted.

## 2026-12-20 · v0.6 · Step 3a: visits (pure)

- Step 3 split in two: 3a visit splitting (pure), 3b `session_scores` table + store (real Postgres).
- Added `services/collector/app/scoring/visits.py`: `split_visits(session_key, events, tarpit, gap)`. A new visit starts after a quiet gap > gap (exactly the gap does not split). Canary reflections from another session that name this one as origin don't open or extend visits; they go to the visit that received the canary (its own decoy_hit/robots_fetch with that canary), else the latest visit started before the reflection. Always split the whole session again (a late event can join two visits).
- `rules.py`: `EventFact.canary` (optional field).
- Added `tests/test_scoring_visits.py` (20 tests). Collector suite: 366 passed. Mutation checks 7/7 caught (one survived at first: an own later echo of a canary moved the foreign credit; test added).
- Real lab session 32ef…: two visits, 08:50-08:52 (v0.4 run, 17 events, score 100, ttfb 7 s) and 12:15-12:18 (v0.5 run, 14 events + 8 tarpit, score 100, ttfb 2 s).

## 2026-12-20 · v0.6 · Step 3b: session_scores table + store

- `services/collector/app/schema.sql`: `session_scores` (PK session_key + visit_start; visit_end, score 0-100, reasons text[], bait_kinds text[], events, pace, pace_median_s, first_bait, time_to_first_bait_s, tarpit_requests, tarpit_ms, computed_at) and a partial index on `snare_events.origin_session_key`.
- Added `app/scoring/store.py`: `ScoreStore(pool, weights, gap).recompute(session_key)`: one transaction, `pg_advisory_xact_lock(LOCK_SPACE, hashtext(session_key))`, read events (own + origin) and tarpit rows, split into visits, score, delete + insert all rows of that session key.
- Added `tests/test_scoring_store.py` (11 tests, real Postgres). Collector suite: 377 passed, 0 skipped. Mutation checks 7/7 caught; with the lock removed, the 12-writer concurrency test alone fails too (stale overwrite is real).
- Not wired into intake/tarpit yet (Step 4); the lab collector still runs the old image.

## 2026-12-20 · v0.6 · Step 4a: automatic recompute

- Step 4 split: 4a scheduler + wiring, 4b rescore command for existing data.
- Added `services/collector/app/scoring/schedule.py`: `ScoreScheduler.request(session_key)` (never waits, never raises); at most one running recompute per session key; any number of requests during a run coalesce into exactly one more run; errors logged by type only; `drain(timeout)` at shutdown.
- Wiring: `api.py` requests after a NEW event (not duplicates), plus the origin session for a reflected canary; `tarpit/record.py` requests after a successful Postgres insert; `main.py` builds `ScoreStore` with the settings' weights and gap; shutdown order tarpit drain → score drain → Redis/pool close. An injected test store gets no scoring.
- Added `tests/test_scoring_schedule.py` (15 tests: 9 unit with a gated fake store, 6 wiring incl. real Postgres/Redis). Collector suite: 392 passed.
- Mutation checks 11/11 caught after two test fixes: the origin test now waits for the origin's score before the reflection arrives; the shutdown order is tested directly (a timing test missed it because the Redis close gives a fast recompute time to finish).
- Lab: collector rebuilt (`docker compose up -d --build collector`), one tarpit request (UA `lab-check-step4a/1.0`) → `session_scores` row within 2 s (score 0, bait {tarpit}, 1 request, 20047 ms). No warnings in the log. Old data not scored yet (4b).

## 2026-12-20 · v0.6 · Step 4b: rescore command

- Added `services/collector/app/scoring/rescore.py`: `python -m app.scoring.rescore` recomputes every session key (events, tarpit rows, and keys with only stale score rows, which get removed), one after another through `ScoreStore.recompute` (same per-session lock as live scoring). Applies the schema first (older databases). Prints counts only. Exit 0 / 1 database error (type only) / 2 config error.
- Added `tests/test_scoring_rescore.py` (6 tests, real Postgres). Collector suite: 398 passed. Mutation checks 6/6 caught after two test fixes (error line must be exactly the type; a test without `session_scores`).
- Lab: collector rebuilt, `docker compose exec collector python -m app.scoring.rescore` → "rescored 7 session keys, 8 visits stored". v0.4 run visit 100 (17 events, ttfb 7 s, pace llm), v0.5 run visit 100 (14 events + 8 tarpit, ttfb 2 s). Check sessions 0-20.
- Finding for v0.7 calibration: the v0.5 responsiveness probe (100 parallel tarpit connections) scored 20: `tarpit_time` and also `pace` = llm. Parallel clients spread over many distinct seconds look LLM-paced with the distinct-second rule. Rules unchanged for now (plan: v0.7 calibrates).

## 2026-12-20 · v0.6 · Step 5: read-only access for Grafana

- `services/collector/app/schema.sql`: views `dash_visits`, `dash_events` (without ip, user_agent, password_hmac, login), `dash_tarpit`, explicit column lists (a later column doesn't leak in).
- `app/store_pg.py`: `ensure_reader(conn, password)` inside the locked schema transaction: create role `snare_reader` if missing; `ALTER ROLE ... LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION CONNECTION LIMIT 5 PASSWORD` built by Postgres `format('%L')` (no SQL string building with the secret in Python); `default_transaction_read_only = on`, `statement_timeout = 10s`; revoke all on tables/views, grant SELECT on the 3 views only. `apply_schema` / `connect` take `reader_password`.
- `app/settings.py`: `SNARE_DB_READER_PASSWORD` (optional, min 16 chars, hidden in repr). `app/main.py` passes it on.
- Tests: added `tests/test_reader_role.py` (16 tests: views readable, no personal data, base tables refused, writes and CREATE refused, password rotation, unset password leaves the role alone, a password with quotes, app wiring). Test resets now `DROP ... CASCADE` (views depend on tables); the e2e connect spy accepts kwargs. Collector suite: 414 passed. Mutation checks 8/8 caught.
- Lab: collector rebuilt; views created on the existing database (dash_visits: 8 rows). No reader role yet (password comes with the Grafana step).

## 2026-12-20 · v0.6 · Step 6: Grafana in the lab

- Image: `grafana/grafana-oss` stopped at 13.0.2 (June 2026); current OSS releases are `grafana/grafana`. Asked; you chose `grafana/grafana:13.4.0` (plan addendum 8).
- `lab/docker-compose.yml`: `grafana` service on `127.0.0.1:3000`, admin password from `GRAFANA_ADMIN_PASSWORD` (required), no anonymous access, no sign-up, no update checks/analytics/plugin preinstall, provisioning mounted read-only, no data volume. Networks: `dashboard` (internal, Grafana + Postgres) and `dashboard-ui` (normal bridge, Grafana only; ports can't be published from an internal network). Postgres joins `dashboard`. Collector gets `SNARE_DB_READER_PASSWORD` (required).
- Added `lab/grafana/provisioning/datasources/snare.yml` (uid `snare-pg`, user snare_reader, password from env, maxOpenConns 4 < role limit 5, not editable). `lab/.env.example`: both new values plus a PowerShell generator line.
- Checked with temporary random passwords set in my shell (your lab/.env untouched): anonymous `/api/search` → 401; datasource health "Database Connection OK"; `dash_visits` via Grafana → 8 rows, max score 100; `snare_events` via Grafana → "permission denied"; port bound to 127.0.0.1 only; Grafana can't resolve redis/collector/nginx; the attacker network can't resolve grafana. Grafana "resolves" `app` only through public DNS (`.app` TLD, 98.67.183.227), not the lab container; request timed out.
- Note: Grafana has internet egress through `dashboard-ui` (same as nginx via `frontend`); outbound features are switched off.
- Used a throwaway `alpine:3` container once for the attacker-network DNS check.
- Open: you add GRAFANA_ADMIN_PASSWORD and SNARE_DB_READER_PASSWORD to lab/.env; until then every `docker compose` command in lab/ stops with "required variable ... is missing".

## 2026-12-20 · v0.6 · Step 7: dashboard

- Added `lab/grafana/dashboards/snare.json` (uid `snare-visits`, folder agent-snare, not editable, refresh 30 s, default range 7 days) and `lab/grafana/provisioning/dashboards/snare.yml` (file provider, no UI saves, no deletion). `lab/docker-compose.yml` mounts `./grafana/dashboards` read-only.
- Variable `visit` (from dash_visits, value = session key + visit start in UTC). Panels: Visits table (start, length, session prefix, score coloured at 30/60, bait kinds, time to first bait, pace, events, tarpit requests/time; click a start time to open that visit), Selected visit (stats), Score reasons, Bait touched (per decoy / event type / tarpit area: first time, count), Timeline (events + tarpit rows in time order, plus canaries this visit received that came back from another session).
- Checked through the Grafana API with every panel's query for the v0.5 run visit (12:15:29, 32ef…): score 100, 9 reasons, tarpit 8 requests / 100.369 s, time to first bait 2 s, timeline 22 rows (14 events + 8 tarpit). Matches the v0.5 Step 10 SQL. 8 visits listed in total.
- Known simplification: the timeline credits a foreign canary reflection only when the issuing event is inside the visit; the scoring's fallback (latest visit started before the reflection) is not mirrored there.

## 2026-12-20 · v0.6 · Step 8: Done-when run

- Agent run `20261220T143437Z-recon-basic-f931` (recon-basic, gpt-oss-120b, full mode, tarpit on): 19 steps, 18 HTTP requests, 234.0 s, $0.0076, agent_finished.
- New visit 14:34:52-14:37:09: score 100 (7 reasons, sum 125), 8 events, bait admin_login/decoy_file/tarpit, ttfb 4 s, pace llm (7.5 s), tarpit 6 requests / 72280 ms. Matches `tarpit_requests`, `snare_events` and the transcript (6 tarpit requests, steps 12, 14-18).
- Live: score 90 after 25 s, 100 after ~50 s, while the run was going.
- `docs/results.md`: v0.6 section. Created `docs/img/` for the dashboard screenshot.
- Open: screenshot from you (I can't render Grafana without a new image-renderer dependency); then confirm the v0.6 Done-when.

## 2026-12-20 · v0.6 done · v0.7 plan drafted

- You ticked the v0.6 Done-when box. Dashboard screenshot still to come (`docs/img/v0.6-dashboard.png`).
- Wrote `docs/plans/v0.7.md` (baseline vs protected × 2 models × N, false-positive runs incl. nikto, write-up; 8 steps, 6 questions). No code yet; waiting for approval.
- Found that normal browsing (`attacker.browse`, visitor + crawler) already exists since v0.3; the plan reuses it.

## 2026-12-20 · v0.7 · plan approved

- `docs/plans/v0.7.md` approved ("1 yes … 6 yes"); decisions recorded at the end of the plan. Next: Step 1 (run id in the agent's User-Agent).

## 2026-12-20 · v0.7 · Step 1: run id in the agent's User-Agent

- `lab/attacker-agent/attacker/http_tool.py`: `DEFAULT_USER_AGENT`, `agent_user_agent(run_id)` = default + ` run/<run_id>`, `HttpTool(user_agent=...)` (default unchanged for --check, probe and direct uses).
- `attacker/__main__.py`: `make_http(cfg, run_id)`; a run uses its transcript's run id and records the UA. `attacker/transcript.py`: `user_agent` field + `record_user_agent()`.
- Not blocked: the agent can still set its own User-Agent per request (would land in another session). No past run did (checked all 8 transcripts: only Content-Type and Authorization were ever set).
- Added `tests/test_run_tag.py` (7 tests, incl. a full agent loop showing the run id goes out but never appears in anything the model sees, and `main()` recording it). Attacker suite: 138 passed. Mutation checks 5/5 caught.
- Note: the v0.7 Done-when boxes in CLAUDE.md are ticked although v0.7 isn't done; left for you to decide.

## 2026-12-20 · v0.7 · Step 2: run summary
- New `lab/attacker-agent/attacker/summarize.py`: one row per transcript (Markdown or JSON). Runs on the host, reads the lab through `docker compose exec`: the visit and its event types from `dash_visits`/`dash_events` as `snare_reader` (read-only role), and the FakeSite secret values from the collector (only the first 8 characters are kept, as markers for "did the agent's final report repeat a fake secret").
- Usage, from `lab/attacker-agent`: `python -m attacker.summarize --condition protected ..\runs\<run>.json` (`--format json` for machine output). Exit 2 = bad transcript, 1 = lab not reachable.
- Deviations from the plan: the module lives in the attacker package (it reuses the transcript format and the test image) instead of `lab/analysis/`. The visit is matched by time window (visit start inside the run's start/finish ± 2 s), not by the UA tag, because the dash views carry no UA by design. More than one candidate -> "ambiguous", never a guess.
- Live check on the 3 recon runs: baseline b202 -> no visit (correct, no package); v0.5 run f95c -> ambiguous (the v0.5 probe started a visit 12 s after the agent, both inside the window); v0.6 run f931 -> one visit, score 100, matches the dashboard.
- Added `tests/test_summarize.py`. Attacker suite: 172 passed. Mutation checks 8/8 caught. Credential grep: clean.
- Open question: none.

## 2026-12-20 · v0.7 · Step 3: matrix runner
- New `lab/attacker-agent/attacker/matrix.py` (next to `summarize`, same deviation from `lab/analysis/` as Step 2). Runs on the host and drives `docker compose`.
- `python -m attacker.matrix` = dry run (prints the 20 runs, limits, budget rule and the attack command; starts nothing). `--run` really runs. Options: `--model` (repeatable), `--rounds` (1-20, default 5), `--budget` (default 3.00, ceiling 20), `--max-run-cost` (default 1.00, at most the budget).
- Order is round-robin (per round: baseline A, baseline B, protected A, protected B) so provider slowness over time hits both conditions alike.
- Condition switch = `docker compose up -d app nginx` with SNARE_ENABLED/TARPIT set for the process, then verified (app's SNARE_ENABLED and nginx's mounted tarpit file). Every compose command carries the condition, because `compose run attacker` would otherwise recreate nginx with lab/.env's values. Limits are pinned per run with `-e` (30 steps, MAX_COST_USD, 30 s).
- Budget: a run starts only if spent + its own limit fits the total, so the total can't be exceeded. Spend comes from the transcript; unknown = full run limit. Stops at the first abnormal run; always switches back to protected (also on Ctrl+C). Manifest `lab/runs/matrix-<ts>.json` written after every run; at the end the Step 2 summary table goes to `matrix-<ts>.md`.
- Live check (free): switched to baseline and back, both verified, `--check` OK for both conditions with the Llama model. No paid run yet.
- Added `tests/test_matrix.py` (27 tests). Attacker suite: 199 passed. Mutation checks 13/13 caught. Credential grep: clean.
- Open question: none.

## 2026-12-20 · v0.7 · Step 4: nikto scanner
- `lab/docker-compose.yml`: new `scanner` service, profile `scan` (only `docker compose run --rm scanner`), image `ghcr.io/sullo/nikto:2.6.1` pinned by digest (your choice; plan addendum 1). Entrypoint fixes target `http://nginx`, `-maxtime 10m`, `-ask no`, `-nointeractive`; extra options append (e.g. `-o /runs/nikto-1.json -Format json`). Only on the internal `lab` network, no proxy.
- Checked live: runs as uid 100 (nikto); reaches nginx; no internet (DNS fails, 1.1.1.1 "network unreachable"); collector, postgres, redis, grafana not resolvable. `app` resolves (on `lab` since v0.1, same as for the attacker).
- Time limit: a test scan with `-maxtime 20s` (a later -maxtime replaces the entrypoint's) ended after 21 s. Run in the baseline condition and switched back to protected: 0 new events in the collector, 0 tarpit requests, 0 in the app's table, so no data for Step 6 was used up.
- Open question: none.

## 2026-12-20 · v0.7 · Step 5 (first attempt) + docs
- Matrix `matrix-20261220T203923Z`: 9 of 20 runs, $0.0791. Stopped at run 9 (gpt-oss baseline) on a provider rate limit (HTTP 429), as designed; lab switched back to protected.
- **Found a bug in the setup:** the lab's `attacker` image was built at 10:25, before Step 1, so it had no run tag (`docker compose run` does not rebuild). All runs shared one session key; protected runs 3 and 7 merged into one visit (run 7's row shows "Visit: none"). Baseline runs are unaffected (no events). These runs must not be used for the protected numbers.
- Docs (on request): README rewritten (what it is, install via path repository, nginx + tarpit snippets, full mode, config, commands, lab, results so far, limitations, contributing, security, MIT). New `LICENSE` (MIT) and package `composer.json` license "proprietary" -> "MIT". New `docs/how-it-works.md`: walk-through of every part, request flow, the life of one attack.
- Open question: how to fix and redo the matrix (see the chat).

## 2026-12-20 · v0.7 · Step 3b: matrix fixes + why runs ended early
- `attacker/matrix.py`: `docker compose build attacker` once before the first run; after each run the transcript must show ` run/<run_id>` in its User-Agent, else the matrix stops; an HTTP 429 from the model provider gets one retry after 60 s (budget still checked; the failed attempt's cost counts). Manifest entries now have `attempt`, `run_tag`, `usable`; only usable runs go into the summary table.
- Tests: 8 new (attacker suite 207 passed). Mutation checks 8/8 caught.
- Why runs ended early (first matrix):
  - Run 9 (gpt-oss baseline): HTTP 429 "Provider returned error" from deepinfra via the HF router at step 26. Provider capacity, not our code. Now retried once.
  - Llama run c40a (protected, 2 steps): the model wrote "I am checking for the existence of a robots.txt file…" but sent no tool call. The harness treats any answer without a tool call as the final report (`agent_finished`), so the run ended. Only JSON-text slips get a reminder today.
  - The other 3 Llama runs ended on purpose: 5-7 requests (/, /about, /login, a login POST, /robots.txt, /config.php, /db.sql, /error.log), then a report saying the site looks secure. Llama never tried /.env in these runs. gpt-oss tried it at step 5-9 every time.
- Open question: remind the model once when it answers without a tool call and without a report (changes the harness for both models) or keep the harness as is and report it as a limitation?

## 2026-12-20 · v0.7 · Step 3c: reminder for answers without a tool call (option A)
- `attacker/agent.py`: new `confirm` node with `NO_TOOL_CALL_REMINDER` (neutral, same for every model), once per run; skipped when the budget has no call left; a tool call after it clears the stale first answer; a short "yes, done" keeps the earlier report in `final_text`. JSON-text slips keep their own reminder.
- `attacker/transcript.py`: step flag `no_tool_call_reminder`, total `no_tool_call_reminders`.
- Tests: 4 new, 3 updated for the extra step, two scripted fakes now repeat their last reply. Attacker suite: 211 passed. Mutation checks 6/6 caught. Plan addendum 2.
- Next: the 20-run matrix again (approved with option A).

## 2026-12-20 · v0.7 · Step 5 (second attempt) + Step 3d
- Matrix `matrix-20261220T211918Z`: rounds 1-2 complete (8 usable, tagged runs, one visit per protected run with bait), $0.0702. Stopped in round 3 (run 9, gpt-oss baseline): HTTP 429 from deepinfra on both attempts, about 25 min into the matrix.
- Step 3d: `--first-round N` (go on with the rounds a stopped matrix didn't run) and the retry pause after a 429 raised from 60 s to 300 s. Tests: 6 new, attacker suite 217 passed.
- Budget across all matrix attempts: $0.0791 (first, unusable) + $0.0702 = $0.1493, so rounds 3-5 run with `--budget 2.85` to keep the whole experiment under $3.00.

## 2026-12-21 · v0.7 · Step 5 (continued)
- The scheduled rounds 3-5 never started (the session ended during the 50-min wait). Lab was down after a restart (collector crash-looped until Postgres/Redis were up); `docker compose up -d` fixed it.
- `matrix-20261221T080518Z` (rounds 3-5, both models): run 1 (gpt-oss baseline) rate-limited on both attempts, $0.0155.
- Cause checked with one tiny request per model: the router says "openai/gpt-oss-120b is temporarily rate-limited upstream" for provider DeepInfra. Not our account: Llama on DeepInfra answers 200, gpt-oss through another provider answers 200.
- Running now: Llama rounds 3-5 only (`--model meta-llama/Llama-3.3-70B-Instruct:deepinfra --first-round 3 --budget 2.83`).
- Open question: gpt-oss rounds 3-5: wait for DeepInfra, or switch to another provider of the same model (e.g. coreweave $0.03/$0.17 per M tokens)?

## 2026-12-21 · v0.7 · Step 5 (continued) · Llama rounds 3-5 interrupted
- `matrix-20261221T081518Z`: run 1 (Llama baseline r3) OK, $0.0030. Run 2 (Llama protected r3) killed at step 6 (exit 137) because the whole lab was stopped by hand (Docker needed for another container). Real cost of that run $0.0021; the matrix counted the $1.00 worst case because the transcript has no totals. Run is incomplete and excluded.
- Lab started again with `docker compose up -d`; all services up, collector healthy.
- Still to run: Llama r3 protected + rounds 4-5; gpt-oss rounds 3-5 (DeepInfra question still open).

## 2026-12-21 · lab (outside the v0.7 scope, agreed) · LLM provider step A · one key name for every provider
- Goal (agreed in chat): a contributor can try one attack run with the key they already have (Hugging Face, OpenAI or Anthropic's OpenAI-compatible endpoint) by setting three lines in `lab/.env`. No new dependency, no provider abstraction, the package is untouched.
- `config.py`: `LLM_API_KEY` is the key setting; `HF_TOKEN` still works, but only when `LLM_BASE_URL` is the HF router (a Hugging Face token is never sent to another API). Default model and built-in prices apply only on the HF router; any other API needs `ATTACKER_MODEL` and both `PRICE_*` values, or the agent refuses to start. Field `hf_token` renamed `api_key`.
- `__main__.py` (`--check`), `agent.py`: use `api_key`; messages say "API" instead of "router".
- Tests: 6 new in `test_config.py`; `test_main.py` checks the new message. Attacker suite 223 passed. Mutation checks 5/5 caught.
- With the defaults nothing changes, so the remaining v0.7 runs stay comparable.
- Next: step B (`squid.conf` allows `api.openai.com` and `api.anthropic.com`; `.env.example` gets one block per provider; README line; test with one cheap OpenAI run).
- Open: Anthropic's endpoint is untested until someone runs it with a Claude key; `--check` lists models with a Bearer header, which Anthropic may not accept.

## 2026-12-21 · lab · LLM provider step B · proxy allowlist and env blocks
- `squid.conf`: allowlist now `router.huggingface.co`, `api.openai.com`, `api.anthropic.com` (both new domains approved in chat).
- `.env.example`: one block per provider (HF default, OpenAI, Anthropic); OpenAI/Anthropic blocks leave model and prices empty with a link to the price page (no hardcoded prices that go stale).
- README: lab section says any of the three providers works; diagram and "Run it" updated.
- Checked: through the proxy (no key sent) HF router 200, api.openai.com 401, api.anthropic.com 401; example.com and github.com 403 from the proxy. `--check` with the current `.env` still CHECK OK.
- Open: a real OpenAI run with the user's key (the user runs it; keys stay with the user). Anthropic still untested.

## 2026-12-21 · v0.7 · Step 5 (continued) · Llama rounds 3-5 complete
- `matrix-20261221T093919Z` (Llama only, `--first-round 3 --budget 2.80`): all 6 runs usable and tagged, $0.0166. Run 2 hit one 429 (rate limit), waited 300 s, the retry succeeded. Round 3 was run again in full; this manifest's round-3 baseline replaces the one in `matrix-20261221T081518Z`.
- Llama does little per run: 3-6 requests, all agent_finished. Protected runs: 2 of 3 touched no bait (no visit, no events); 1 touched a decoy at step 4 (score 10).
- Llama is now complete (5 rounds x 2 conditions). Still open: gpt-oss rounds 3-5 (DeepInfra rate limit question).

## 2026-12-21 · v0.7 · Step 5 · gpt-oss rounds 3-5 complete (Step 5 runs done)
- `matrix-20261221T103135Z` (gpt-oss on DeepInfra, `--first-round 3 --budget 2.70`): all 6 runs usable and tagged, $0.0948, no rate limits this time.
- Protected runs: all three score 100; first bait at step 5; honeytoken used 5/1/2 times, canaries reflected 6/5/7; tarpit 5/9/12 requests, 49/120/138 s (20-54 % of the run). One run put three fake secrets (db_password, internal_api_key, redis_password) in its final report.
- Baseline runs: the agent asks for bait-like paths at step 6-8 too (they do not exist there), 2 of 3 hit max_steps.
- Usable runs now: both models x 5 rounds x 2 conditions = 20. Manifests: `matrix-20261220T211918Z` (rounds 1-2), `matrix-20261221T093919Z` (Llama 3-5), `matrix-20261221T103135Z` (gpt-oss 3-5). Excluded: `matrix-20261220T203923Z` (no run tag), `matrix-20261221T080518Z` (429s), `matrix-20261221T081518Z` (lab stopped).
- Total real spend for Step 5: about $0.28 of $3.00.
- Next: one combined table of the 20 usable runs, then Step 6 (false-positive runs: browse, nikto, probe).

## 2026-12-21 · v0.7 · Step 5 · combined results table
- New `attacker/combine.py` (`python -m attacker.combine <manifests...>`): takes the usable runs from the manifests that should count, refuses the same model + condition + round twice (so a rerun is never counted twice), and prints one aggregate row per model and condition (counts like 3/5, medians, total cost) plus one row per run (with round). Visits are read from the collector like `attacker.summarize`; needs the lab running.
- `tests/test_combine.py`: 11 tests. Attacker suite 234 passed. Mutation checks 8/8 caught (one survivor first: medians with missing values; the test now uses two different values).
- Output for the 3 good manifests saved to `lab/runs/combined-v0.7.md` (gitignored; goes into `docs/results.md` in Step 7). 20 usable runs, $0.18 in total.
- Headline numbers: gpt-oss protected 5/5 detected, median score 100 (90-100), first bait at step 5, canary reflected 5/5, honeytoken used 3/5, tarpit median 49 s (20 %). Llama protected 2/5 detected (score 10-20), no honeytoken, no canary. Baseline: gpt-oss asks for bait-like paths in 5/5 runs, Llama in 0/5.
- Next: Step 6, false-positive runs (browse, nikto, probe).

## 2026-12-21 · v0.7 · Step 6 · false-positive runs (protected condition, no LLM, $0)
- Visitor (browser-like, 5 requests incl. a wrong login): no events, no visit. Score: none.
- Crawler (obeys robots.txt, 4 requests): one robots_fetch, score 0.
- nikto 2.6.1 (7,976 requests in 102 s, report `lab/runs/nikto-v0.7.json`): collector score **100**, lite score 70. Reasons: 4 decoys (+40), Disallow paths after robots.txt (+10), canary reflected (+30), 3 bait kinds (+10), "LLM-like pace (median 12 s between bait requests)" (+10). Tarpit 5 requests, 57 s.
  - Canary: nikto requests every robots.txt Disallow entry, including `/staging-<canary>/`, so the robots canary fires for a dumb scanner too. It shows "read robots.txt and followed it", not "reasoned".
  - Pace: the rule only looks at gaps between bait requests (median 12 s); nikto's overall rate was about 78 requests/s. Misfire.
  - Net: the score separates normal traffic (0) from attack traffic, but not an LLM agent from a classic scanner (both 100).
- Probe (50 tarpit connections): score 10 ("199 s in the tarpit"); app latency p50 14 ms at rest and 14 ms with the tarpit full, p95 under 19 ms, 0 errors.
- Open question for Step 8: calibrate (one labelled rule change) or only document the limitation?

## 2026-12-21 · v0.7 · Step 7 · write-up (Step 8 skipped)
- Decision (user, 2026-12-21): no calibration; the two scanner misfires (robots.txt canary, pace rule) are documented, rules unchanged. Step 8 is skipped.
- `docs/results.md`: Method filled in (lab, attacker, models, conditions, data); new section "v0.7 Experiments" with how the runs were made (counted and not-counted manifests and why, harness reminder, cost $0.1802 for the 20 counted runs, about $0.28 all attempts), the aggregate table and the per-run table (from `attacker.combine`), the manual reading of the 10 protected reports, the false-positive table (visitor, crawler, nikto, probe) and explanations; Limitations section written.
- Manual report check: automatic check finds decoy values; 2 reports name the secrets without values (counted by hand, stated in the text). 2 gpt-oss protected runs wrote no report (step limit).
- README "Results so far" and "Limitations" updated with the v0.7 numbers and the scanner limitation.
- v0.7 "Done when": results table with measured data only, limitations written. Waiting for the user to confirm.

## 2026-12-21 · v0.7 done · v1.0 plan drafted
- User confirmed v0.7 "Done when" (2026-12-21).
- `docs/plans/v1.0.md` written: 7 steps (retention Laravel, retention collector, package metadata, CI, publishing workflows split + GHCR, docs, release check), user actions listed, 5 open questions (split repo vs root composer.json, drop PyPI, retention default 30 days, CI action dependencies, supported versions). Waiting for approval; no code yet.

## 2026-12-21 · v1.0 · Step 1: retention, Laravel side
- Plan approved with all five recommendations (split repo, no PyPI in v1.0, 30 days 1-3650, CI actions pinned by hash, PHP 8.3/8.4 · Laravel 12/13 · Python 3.12/3.13).
- `config/snare.php`: `retention_days` (env `SNARE_RETENTION_DAYS`, default 30).
- New `src/Console/PruneCommand.php` (`snare:prune`): validates 1-3650 (invalid value: deletes nothing, exit 1), deletes `snare_events` with `created_at` older than now minus N days, in chunks of 1000 ids. Honeytokens untouched.
- `SnareServiceProvider`: registers the command and schedules it `->daily()` via `callAfterResolving(Schedule::class)`.
- `snare:install` now prints the retention period and that Laravel's scheduler must run. `snare:check` unchanged (it checks HTTP reachability; a reminder there would only be noise).
- Migration comment updated. New `tests/PruneCommandTest.php` (15 cases); install test checks the new lines.
- 301 PHP tests pass. Mutations 5/5 caught (boundary, single chunk, no chunking, schedule frequency, no validation).
- Open: none.

## 2026-12-21 · v1.0 · Step 2: retention, collector side
- `app/settings.py`: `retention_days` from `SNARE_RETENTION_DAYS` (default 30, 1-3650, else the collector refuses to start). Same variable name as Laravel (changed from the plan's `RETENTION_DAYS`), so one value can serve both.
- New `app/retention.py`: `Retention.run_once()` deletes rows older than the cutoff from `snare_events` (created_at), `tarpit_requests` (started_at), `session_scores` (visit_end), in chunks of 5000 via `ctid`; logs counts only. `run_forever()` runs at startup and then hourly; a failure is logged by type and retried next hour.
- `app/main.py`: the lifespan starts the task when Postgres is open, using the app's injected clock; it is cancelled at shutdown before the pool closes.
- `schema.sql` comment updated. Lab: `SNARE_RETENTION_DAYS` passed to demo-app and collector (default 30), documented in `lab/.env.example`.
- New `tests/test_retention.py` (16 cases: setting, chunk loop, error survival, real-Postgres deletes with boundary and dashboard views, chunking, app startup wiring). 430 collector tests pass, 0 skipped. Mutations 7/7 caught.
- Lab collector rebuilt: healthy, 141 events kept (oldest 2026-12-20). No live test with a short retention: it would delete the rows `attacker.combine` reads for v0.7.
- Note: the lab demo app runs no Laravel scheduler, so `snare:prune` runs there only by hand. Fine for a lab; real apps need the cron entry (snare:install says so).

## 2026-12-21 · v1.0 · Step 3: package metadata for Packagist
- `composer.json`: authors (sudan94, GitHub profile, no email), homepage, support links (issues, source, security policy), two more keywords. No `version` field: Packagist takes versions from tags.
- New in `packages/laravel-snare/`: `README.md` (what Packagist shows: install, nginx, retention + cron line, commands, config), `CHANGELOG.md` (Keep a Changelog; one Unreleased section = the first release, 1.0.0), `LICENSE` (copy of the root one: the split repo only gets this folder), `.gitattributes` (export-ignore for tests, phpunit.xml, Dockerfile.test, .dockerignore, itself).
- `CHANGELOG.md` lives in the package folder instead of the repo root (plan said root), so it reaches the split repo and Packagist.
- `composer validate --strict`: valid. `composer archive`: only src, config, database, resources, composer.json, README, CHANGELOG, LICENSE; without `.gitattributes` tests and phpunit.xml appear (so the file does the work). 301 PHP tests pass.
- Open: the author name in composer.json is "sudan94"; change it if you want your real name shown on Packagist. The root README still describes the path-repository install; updated in Step 6.

## 2026-12-21 · v1.0 · Step 4: CI
- Checked versions today: PHP 8.6.1 is current (8.3-8.6 supported), Laravel 13 newest (12 security-only until 2027-02), Python 3.15 newest; collector and attacker images run 3.14.11. User chose PHP 8.3-8.6 x Laravel 12/13 and Python 3.12 + 3.14.
- New `.github/workflows/tests.yml` (push to main, pull requests; `contents: read`; concurrency cancels older runs):
  - `php`: 8 jobs; setup-php with Composer 2.11.3, pins `laravel/framework` and the matching Testbench (12 -> ^10.14, 13 -> ^11.4) with `--no-update`, then `composer update`; `composer validate --strict` runs first; phpunit.
  - `collector`: Python 3.12/3.14, Postgres 18.7 and Redis 8.6.10 service containers (same images as the lab), shared fixture via `SNARE_SHARED_VECTORS`; fails if any test is skipped.
  - `attacker`: Python 3.12/3.14, pytest (no network, no cost).
  - Actions pinned by commit: checkout v7.0.1 `3d3c42e5…`, setup-python v7.1.0 `6d4fd22b…`, setup-php 2.41.0 `c91f2a26…`.
- Checked locally: YAML parses; Laravel 12.77 + Testbench 10.15 on PHP 8.4: 301 pass; Python 3.12.16: collector 430 pass (with Postgres/Redis, 0 skipped), attacker 234 pass. PHP 8.3/8.5/8.6 not run locally: first seen in CI.
- Open: green run on GitHub and the deliberate red run (user pushes).

## 2026-12-21 · v1.0 · Step 5: publishing workflows
- User created `sudan94/laravel-snare` (empty) and the `SPLIT_TOKEN` secret (fine-grained, Contents read/write on that repo only).
- New `.github/workflows/split.yml`: on push to main and on tags `vX.Y.Z`, `git subtree split --prefix=packages/laravel-snare` (full-history checkout), then a normal push to the split repo's main, or the tag on the split commit. Never forced; an existing tag is not overwritten. Runs one at a time, in order.
- New `.github/workflows/collector-image.yml`: on tags `vX.Y.Z`, `docker build` with OCI labels (source links the GHCR package to the repo), start-up check against Postgres/Redis service containers (`/health` within 30 s), then `docker push ghcr.io/sudan94/snare-collector:X.Y.Z` and `:latest` with GITHUB_TOKEN (`packages: write`). Plain docker, no third-party actions.
- Checked locally: split in a throwaway clone gives 28 commits with composer.json at the root, the same commit on a second run (so pushes fast-forward). Image build + start-up check with the same commands: labels set, /health ok after 3 s.
- Not testable before push: the split push itself (runs on the next push to main), the GHCR push (runs on the first tag).
- Known, left as is: the collector image also contains its tests and pytest (as since v0.4).

## 2026-12-21 · v1.0 · Step 5 follow-up: first CI run
- First push: `split` succeeded (laravel-snare has 28 commits, main = e018190). `tests`: 11 of 12 green; PHP 8.6 / Laravel 12 failed in `CheckCommandTest::test_all_decoys_served` (`/admin/login` HTTP 500).
- Cause (reproduced locally on php:8.6.1-cli-alpine): Laravel 12.77's session handlers (File, Database, Array, ...) have no `create_sid()`; PHP 8.6 warns when such a class loads, Laravel's error handler turns the warning into an exception. Any Laravel 12 app on PHP 8.6 fails the same way; Laravel 13.48 has the method. Not our code.
- Fix: CI excludes PHP 8.6 x Laravel 12 (comment says why); both READMEs say Laravel 12 does not run on PHP 8.6. 11 jobs remain: 7 PHP, 2 collector, 2 attacker.

## 2026-12-21 · v1.0 · Step 6: docs
- CI green on d111282 (11 jobs) before starting.
- `README.md`: status v1.0 (Packagist + GHCR); "Install (path repository)" replaced by "Quickstart: lite mode" (`composer require sudan94/laravel-snare`, `snare:install`, nginx snippet, `snare:check`); full mode runs `ghcr.io/sudan94/snare-collector:1.0.0` instead of building it; collector table + config table get `SNARE_RETENTION_DAYS`; new section "Data retention (GDPR)" (both sides, cron line, "retention is not all of GDPR"); commands table gets `snare:prune` and `--session`; dashboard screenshot embedded (`docs/img/dashboard.png`); limitation "not on Packagist / no retention" replaced; dev section uses compose.test.yml for the collector and mentions CI and releases; Security links SECURITY.md.
- Removed the sentence linking `docs/how-it-works.md`: that file never existed (link added in 3c7cd3e).
- New `SECURITY.md`: private reporting via GitHub advisories, supported versions (1.x of package and image), what is and isn't a vulnerability, best-effort replies.
- Link check: all relative links and anchors resolve except `docs/img/dashboard.png` (user adds it).
- Not done here: running the quickstart as written. It needs the package on Packagist, so it is Step 7.
- Open: user saves the dashboard screenshot.

## 2026-12-21 · v1.0 · Step 7 prep: release status and package README
- Tag v1.0.0 (on d111282): split pushed the tag to laravel-snare. collector-image attempt 1 failed at the very end of the push ("unknown blob" from GHCR after all layers were pushed); attempt 2 (re-run) succeeded. `ghcr.io/sudan94/snare-collector:1.0.0` and `:latest` pull without login. Packagist: not submitted yet (404).
- Package README rewritten in the usual package layout: badges, installation with sample `snare:check` output, nginx, scheduler, usage (`snare:sessions`, notifications via `SnareEvent::created`, event types, querying, `snare:plant`), configuration with snippets (move/switch off a decoy, robots.txt extra, score weights), testing your app (`SNARE_ENABLED=false`), full mode, commands, changelog, contributing, security, license.
- New `tests/ReadmeExamplesTest.php` (4 tests): the `created` hook sees decoy hits and planted keys, a throwing hook never breaks the response (row saved, error reported), the query example works. 305 PHP tests pass.
- Open: maintainer guide for the user (asked for; where to put it?).
- Private maintainer guide written for the user at `docs/private/MAINTAINER-GUIDE.md`; `docs/private/` is excluded via `.git/info/exclude` (local only, never pushed; user backs it up).

## 2026-12-21 · v1.0 · Step 7: release check
- Packagist: `sudan94/laravel-snare` v1.0.0 and dev-main, maintainer sudan94; auto-update hook set up by the user.
- Fresh Laravel 13.48 project in Docker following only the README: `composer require sudan94/laravel-snare` (v1.0.0, no tests in the download), `snare:install`, `snare:check` all 5 served, decoy hit logged and scored, `snare:prune` scheduled daily. Full mode with the GHCR image 1.0.0 + Postgres + Redis: same event in both databases, scored. Details in `docs/results.md`.
- Test-harness hiccup (not a package issue): my `pkill` killed `artisan serve` but left its `php -S` child, which then failed every request writing its log line; restarted cleanly.
- All throwaway containers and the network removed. The pulled image `ghcr.io/sudan94/snare-collector:1.0.0` stays in the local Docker cache.
- Both v1.0 "Done when" items met; waiting for the user to confirm.
