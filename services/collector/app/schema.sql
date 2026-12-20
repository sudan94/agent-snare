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
    -- Personal data (GDPR): retention and deletion arrive in v1.0.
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
