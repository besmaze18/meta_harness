-- Where a run is in its workflow.
ALTER TABLE run ADD COLUMN current_stage text;

-- A node that runs twice after a restart records its event once (invariant 6).
-- The key is operational and not part of the event's hash.
ALTER TABLE ledger_event ADD COLUMN dedupe_key text;
CREATE UNIQUE INDEX ledger_event_dedupe_idx ON ledger_event (chain_id, dedupe_key)
    WHERE dedupe_key IS NOT NULL;

-- Graph checkpoints, written by the orchestrator's own saver
-- (meta_harness_orchestrator.checkpoint_postgres). thread_id is the run id.
CREATE TABLE checkpoint (
    thread_id            text NOT NULL,
    checkpoint_ns        text NOT NULL DEFAULT '',
    checkpoint_id        text NOT NULL,
    parent_checkpoint_id text,
    type                 text NOT NULL,
    checkpoint           bytea NOT NULL,
    metadata_type        text NOT NULL,
    metadata             bytea NOT NULL,
    created_at           timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
);

CREATE TABLE checkpoint_write (
    thread_id     text NOT NULL,
    checkpoint_ns text NOT NULL DEFAULT '',
    checkpoint_id text NOT NULL,
    task_id       text NOT NULL,
    idx           integer NOT NULL,
    channel       text NOT NULL,
    type          text NOT NULL,
    value         bytea NOT NULL,
    task_path     text NOT NULL DEFAULT '',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);
