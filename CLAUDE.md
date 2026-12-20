# agent-snare: project brief for Claude Code

## What this project is

agent-snare is a deception kit that catches AI-driven attacks on web apps. AI attack agents grab anything that looks like credentials, configs or backups, and they keep pushing toward their goal. This project turns that into a weakness: it plants fake but believable bait (decoy routes, honeytokens, reflection canaries), detects when something touches it, keeps agents busy in a tarpit, and scores each visitor on how agent-like it behaves.

It has three parts:

1. **laravel-snare**: a Composer package. It works on its own in "lite mode" (decoys, honeytokens, canaries, basic scoring, events stored in the app's DB).
2. **snare-collector**: an optional Python (FastAPI) sidecar for "full mode". It serves the async tarpit, does the stronger scoring and stores events in Postgres/Redis.
3. **lab**: a Docker Compose environment where AI attacker agents are pointed at a demo app so we can measure results.

The package switches to full mode when `SNARE_COLLECTOR_URL` is set. Otherwise it runs in lite mode.

## How we work together (read this first, every session)

I am building this to learn and to have a portfolio project I fully understand. Follow these rules strictly.

**Small steps only.**
- One step = one concern, usually 1 to 3 files. Never build a whole version in one go.
- After each step, STOP. Do not start the next step until I reply "go" (or give feedback).

**Plan before code.**
- At the start of each version, write `docs/plans/vX.Y.md`: the goal, the list of steps, which files each step touches, and how we will test it. Wait for my approval before writing any code.
- If a step turns out bigger than planned, stop and propose splitting it.

**Explain as you go.** After each step, tell me:
1. What you changed (files and a short summary)
2. Why it was done this way, especially anything non-obvious or anything a Laravel/PHP developer might not expect
3. How I can test or run it myself (exact commands)
4. What the next step will be

Skip explaining basics I already know (standard Laravel, PHP, Docker usage). Focus on the parts that are new or tricky.

**I stay in control of the repo.**
- Do not run `git commit`, `git push`, or create tags. I review the diff and commit myself.
- Do not add a new dependency (Composer, pip, npm, Docker image) without asking first and saying why.
- Do not delete files without asking.
- When something is ambiguous, ask instead of guessing.

**Keep the log.** After each step, append to `docs/PROGRESS.md`: date, version, step, what was done, and open questions. This is how I (and you in the next session) know where we are.

**Version gate.** Do not start a new version until I confirm that the current version's "Done when" list is met.

## Safety rules (never break these)

- Decoys must NEVER be real vulnerabilities. A decoy "SQL" endpoint pattern-matches input and returns fake output. Decoy handlers must not touch the real database, filesystem or shell. Write tests that check this.
- Decoys are served by routes/controllers. Never write fake `.env` or backup files to disk in `public/`.
- Passive defense only. Nothing we send may instruct an attacker's agent to run commands on its own machine or to contact any system. No "hack back" (legal risk under §202a StGB).
- In the lab, attacker containers run on an internal Docker network with no internet route. They can only reach lab services.
- The attacker harness must have a hard max-steps limit and a spend/token limit, read from env vars, with safe defaults.
- Never commit real API keys. Use `.env` files that are in `.gitignore`, and provide `.env.example`.
- Logged IPs count as personal data under GDPR. From v1.0 on, events must have a configurable retention period with automatic deletion.

## Tech stack

- PHP 8.3+, Laravel (current major; support 12 and newer), PHPUnit (with Orchestra Testbench) for tests
- Python 3.12+, FastAPI, asyncio, Pydantic, pytest
- PostgreSQL (collector events), Redis (per-session state)
- nginx as reverse proxy
- Docker Compose for the lab
- Attacker agent: Python + LangGraph with a simple HTTP tool. Optionally an existing open-source AI pentest agent later.
- Grafana for the first dashboard

Check the current stable versions at the start of v0.1 and pin them. Tell me which versions you picked.

## Key design decisions (keep these consistent)

- **No sleeping in PHP.** Slow tarpit responses would block PHP-FPM workers and could take down the real app. All slow/endless responses live in the async Python service. In lite mode, Laravel decoys respond instantly.
- **Deterministic decoy content.** Content is generated from HMAC(SNARE_SECRET, path) so the same path always returns the same content. Inconsistency gives a honeypot away. Laravel and Python must produce identical content for the same path, so the generator logic must be shared or mirrored and tested on both sides.
- **Events never slow down requests.** Laravel sends events via a queued job, or `dispatch()->afterResponse()` when no queue worker exists.
- **Signed events.** Laravel signs every event to the collector with HMAC using `SNARE_SECRET`. The collector rejects unsigned or invalid events.
- **Honeytokens must come back to something we control.** Fake API keys use a unique per-install prefix that our middleware recognizes. Fake cloud keys (later) come from Thinkst Canarytokens.
- **Reflection canaries.** Unique per-session strings placed where only something that reads and reasons would act on them (HTML comments, fake config backups, robots.txt Disallow paths). If the string comes back in a later request, that session read and acted on it.
- **Legit crawlers stay safe.** Decoy paths are listed under Disallow in robots.txt and never linked from the real UI.
- **The nginx dotfile problem.** Many nginx configs (including Forge's default) deny all paths starting with a dot, so `/.env` never reaches Laravel. `snare:install` prints the required nginx snippet and `snare:check` detects blocked decoys.

## Repo layout

```
agent-snare/
  CLAUDE.md
  docs/
    PROGRESS.md
    plans/
    results.md
  packages/laravel-snare/
    composer.json            # auto-discovery of SnareServiceProvider
    src/
    config/snare.php
    database/migrations/
    tests/
  services/collector/
    app/
    tests/
    Dockerfile
    pyproject.toml
  lab/
    docker-compose.yml
    demo-app/                # Laravel app that installs the package via a Composer path repository
    nginx/
    attacker-agent/
    scenarios/
```

## Versions

Each version has a goal, a scope, and a "Done when" list. Anything not in scope waits.

### v0.1 Lab and baseline
**Goal:** an attack lab where an AI agent attacks an undefended demo app, so we have a baseline to compare against.

Scope:
- Docker Compose: demo Laravel app, nginx, internal attacker network without internet egress (except the LLM API, through an explicit allowlist/proxy that we discuss first)
- Minimal LangGraph attacker agent with an HTTP tool, max-steps and spend limits, and a task prompt from `lab/scenarios/`
- Every agent run writes a JSON transcript (each request, response status, agent reasoning) to `lab/runs/`

Done when:
- [x] `docker compose up` starts the lab
- [x] I can run one attack scenario with one command
- [x] The transcript of a baseline run is saved, and I've written short notes on what the agent did in `docs/results.md`

### v0.2 Package skeleton and lite-mode decoys
**Goal:** a Composer package that installs into the demo app and serves believable decoys.

Scope:
- Package skeleton with auto-discovery, installed into the demo app through a path repository
- `snare:install` (publishes config, runs migration, generates secret, prints the nginx snippet)
- Decoy routes: `/.env`, `/backup.sql`, `/config.php.bak`, a fake admin login
- Deterministic content generator (HMAC-based)
- `snare_events` table and logging of decoy hits
- `snare:check` command that requests its own decoy URLs and reports which are blocked
- Tests: decoys are deterministic, decoys never touch the real DB or filesystem

Done when:
- [x] Fresh demo app: `composer require` + `snare:install` works with no manual edits besides the nginx snippet
- [x] Decoy hits appear in `snare_events`
- [x] All tests pass and I understand the provider/route/middleware wiring

### v0.3 Honeytokens, reflection canaries, robots.txt
**Goal:** detect when an attacker uses something it found.

Scope:
- `snare:plant` generates fake API keys with a per-install prefix (stored hashed)
- Middleware that recognizes those keys in Authorization or X-Api-Key headers and logs `honeytoken_used`
- Per-session reflection canaries in decoy content, plus detection when they come back
- robots.txt Disallow entries for decoy paths
- Simple rule-based session score in lite mode

Done when:
- [x] A lab run shows the events honeytoken_used and canary_reflected linked to the same session
- [x] Normal browsing of the demo app produces no events

### v0.4 Python collector (full mode, part 1)
**Goal:** a sidecar that receives signed events and tracks sessions.

Scope:
- FastAPI service: signed event intake, Postgres storage, Redis session state
- Laravel package sends events to the collector when `SNARE_COLLECTOR_URL` is set (queued or afterResponse)
- Dockerfile, added to the lab compose file
- Tests: invalid signatures are rejected, Laravel requests are not slowed down

Done when:
- [x] The same lab run produces matching events in Postgres
- [x] Removing `SNARE_COLLECTOR_URL` falls back to lite mode without errors

### v0.5 Tarpit
**Goal:** keep agents busy cheaply.

Scope:
- Async endless, deterministic listings for `/backup/`, `/old-admin/`, `/api/v0/`
- nginx routing of those paths to the collector
- A shared test that Laravel and Python produce identical decoy content for the same path

Done when:
- [x] An agent run in the lab spends measurable time and requests inside the tarpit (we record the actual numbers)
- [x] The real app stays responsive during a tarpit run

### v0.6 Scoring and dashboard
**Goal:** see what happened at a glance.

Scope:
- Weighted rule score in the collector (timing, robots.txt Disallow visits, canary reflected, honeytoken used, bait coverage pattern, time in tarpit)
- Grafana provisioned with a datasource and dashboard JSON in the repo

Done when:
- [ ] The dashboard shows per-session timeline, score, bait touched, time to first bait, tarpit time and requests

### v0.7 Experiments and write-up
**Goal:** real evidence that it works (or where it doesn't).

Scope:
- Repeated runs: baseline vs protected, at least two attacker models if budget allows
- False-positive runs: a classic scanner (e.g. nikto) and scripted normal browsing
- `docs/results.md` with the real measured numbers, method and limitations

Done when:
- [ ] Results table filled with measured data only, no estimates
- [ ] Limitations section written honestly

### v1.0 Release
**Goal:** other people can install and use it.

Scope:
- Package published on Packagist, collector image on GHCR, collector on PyPI
- README: 2-minute quickstart for lite and full mode, nginx snippet, dashboard screenshot, results summary
- GDPR retention: configurable retention and a scheduled cleanup on both sides
- CI (GitHub Actions) for PHP and Python tests
- LICENSE and SECURITY.md

Done when:
- [ ] A fresh Laravel project installs it from Packagist following only the README
- [ ] CI is green

## After v1.0 (not now, ideas only)

Do not build any of these until I start a new version for them.

- Classifier trained on labeled lab sessions (agent vs scanner vs human) to replace or support the rule score
- Passive prompt-injection experiment, measured separately against plain bait
- Thinkst Canarytokens integration for cloud-format fake keys
- Alerts to Slack, email or webhook
- A dashboard page inside Laravel (Livewire or Filament) as an alternative to Grafana
- Adapters for other frameworks (Django, Express) reporting to the same collector
- Hardening against honeypot-aware agents (latency jitter, realistic error behaviour)

## Starting a session

At the start of every session:
1. Read `docs/PROGRESS.md` and the current `docs/plans/vX.Y.md`
2. Tell me in a few lines where we are and what the next step is
3. Wait for my "go"
