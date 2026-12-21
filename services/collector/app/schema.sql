-- agent-snare collector schema (protocol v1).
-- Applied at every startup; every statement must be safe to run again.
-- No migration tool yet (v0.4 decision 4): the first real schema change brings one.

CREATE TABLE IF NOT EXISTS snare_events (
    -- Laravel's UUID. The primary key is what makes intake idempotent:
    -- a retried event hits ON CONFLICT and is not stored twice.
    event_id           uuid PRIMARY KEY,
    v                  smallint      NOT NULL CHECK (v = 1),
    type               varchar(32)   NOT NULL CHECK (type IN
                           ('decoy_hit', 'login_attempt', 'robots_fetch', 'honeytoken_used', 'canary_reflected')),
    decoy              varchar(32),
    method             varchar(10)   NOT NULL,
    path               varchar(2048) NOT NULL,
    status             smallint      NOT NULL CHECK (status BETWEEN 100 AND 599),
    -- Text, not inet: the collector stores what Laravel saw, it doesn't re-judge it.
    -- Personal data (GDPR): deleted after SNARE_RETENTION_DAYS (app/retention.py).
    ip                 varchar(45),
    user_agent         varchar(1000),
    session_key        char(32),
    login              varchar(255),
    password_hmac      char(64),
    canary             char(12),
    origin_session_key char(32),
    detail             varchar(255),
    -- When it happened (Laravel's clock) and when it arrived (ours).
    created_at         timestamptz   NOT NULL,
    received_at        timestamptz   NOT NULL DEFAULT now()
);

-- Session timelines (Step 5, v0.6 dashboard) read by session, ordered by time.
CREATE INDEX IF NOT EXISTS snare_events_session_time ON snare_events (session_key, created_at);
-- "Which session did this canary come from?"
CREATE INDEX IF NOT EXISTS snare_events_canary ON snare_events (canary) WHERE canary IS NOT NULL;

-- One row per tarpit request (v0.5), written when the response ends, also after
-- a disconnect. No IP or user agent here: session_key links the row to the
-- session's events, and the personal data stays in snare_events only.
CREATE TABLE IF NOT EXISTS tarpit_requests (
    id           bigint        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_key  char(32)      NOT NULL,
    area         varchar(16)   NOT NULL CHECK (area IN ('/backup/', '/old-admin/', '/api/v0/')),
    method       varchar(10)   NOT NULL,
    path         varchar(2048) NOT NULL,
    status       smallint      NOT NULL CHECK (status BETWEEN 100 AND 599),
    bytes_sent   integer       NOT NULL CHECK (bytes_sent >= 0),
    -- dripped: sent slowly (false when the tarpit was full, or nothing to drip).
    -- finished: the whole page went out; false = the client left early.
    dripped      boolean       NOT NULL,
    finished     boolean       NOT NULL,
    started_at   timestamptz   NOT NULL,
    duration_ms  integer       NOT NULL CHECK (duration_ms >= 0)
);

CREATE INDEX IF NOT EXISTS tarpit_requests_session_time ON tarpit_requests (session_key, started_at);

-- Canary credit for the origin session (v0.6 scoring reads "events naming me as origin").
CREATE INDEX IF NOT EXISTS snare_events_origin ON snare_events (origin_session_key)
    WHERE origin_session_key IS NOT NULL;

-- One row per visit (v0.6): a session key's activity split at quiet gaps, scored
-- by app/scoring. Derived data only: recomputed from snare_events and
-- tarpit_requests, all rows of a session key replaced at once.
CREATE TABLE IF NOT EXISTS session_scores (
    session_key          char(32)     NOT NULL,
    visit_start          timestamptz  NOT NULL,   -- first own activity = first recorded contact
    visit_end            timestamptz  NOT NULL,
    score                smallint     NOT NULL CHECK (score BETWEEN 0 AND 100),
    reasons              text[]       NOT NULL,   -- e.g. {"canary reflected (+30)"}
    bait_kinds           text[]       NOT NULL,   -- decoy_file, admin_login, tarpit, api_key
    events               integer      NOT NULL CHECK (events >= 0),   -- own + credited reflections
    pace                 varchar(8)   CHECK (pace IN ('burst', 'llm', 'slow')),
    pace_median_s        real,
    first_bait           timestamptz,
    time_to_first_bait_s real,
    tarpit_requests      integer      NOT NULL CHECK (tarpit_requests >= 0),
    tarpit_ms            bigint       NOT NULL CHECK (tarpit_ms >= 0),
    computed_at          timestamptz  NOT NULL DEFAULT now(),
    PRIMARY KEY (session_key, visit_start)
);

-- Read-only views for the dashboard (v0.6). Grafana's role (snare_reader) may read
-- these and nothing else. A view reads with its owner's rights, so the reader needs
-- no access to the tables behind it. Left out on purpose (GDPR data minimisation):
-- ip, user_agent, password_hmac and login (what someone typed into the fake admin
-- login, possibly a real person's name). Paths stay: they show the bait.
CREATE OR REPLACE VIEW dash_visits AS
    SELECT session_key, visit_start, visit_end, score, reasons, bait_kinds, events, pace, pace_median_s,
           first_bait, time_to_first_bait_s, tarpit_requests, tarpit_ms, computed_at
    FROM session_scores;

CREATE OR REPLACE VIEW dash_events AS
    SELECT event_id, type, decoy, method, path, status, session_key, canary, origin_session_key, detail,
           created_at, received_at
    FROM snare_events;

CREATE OR REPLACE VIEW dash_tarpit AS
    SELECT id, session_key, area, method, path, status, bytes_sent, dripped, finished, started_at, duration_ms
    FROM tarpit_requests;
