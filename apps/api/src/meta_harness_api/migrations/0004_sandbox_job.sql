-- Sandbox work is a job, found by its idempotency key (ARCHITECTURE A10).
-- The table is also the queue: a runner claims a queued row and keeps a
-- heartbeat on it while it works.
CREATE TABLE sandbox_job (
    idempotency_key text PRIMARY KEY,
    run_id          uuid NOT NULL REFERENCES run (id),
    stage           text NOT NULL,
    attempt         integer NOT NULL CHECK (attempt >= 1),
    queue           text NOT NULL DEFAULT 'default',
    status          text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'passed', 'failed', 'budget_exhausted', 'error')),
    request         jsonb NOT NULL,
    response        jsonb,
    sandbox_ref     text,
    runner_id       text,
    heartbeat_at    timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    started_at      timestamptz,
    ended_at        timestamptz,
    UNIQUE (run_id, stage, attempt)
);
CREATE INDEX sandbox_job_queue ON sandbox_job (queue, created_at) WHERE status = 'queued';

-- Each write to an outside system is recorded here before it is sent
-- (invariant 11), so a repeated write is found and skipped.
CREATE TABLE side_effect (
    key          text PRIMARY KEY,
    run_id       uuid NOT NULL REFERENCES run (id),
    kind         text NOT NULL,
    target       text NOT NULL,
    status       text NOT NULL DEFAULT 'intended' CHECK (status IN ('intended', 'done')),
    detail       jsonb NOT NULL DEFAULT '{}',
    recorded_at  timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);
