CREATE TABLE run (
    id          uuid PRIMARY KEY,
    tracker_key text NOT NULL,
    project     text NOT NULL,
    title       text,
    risk_class  text,
    status      text NOT NULL,
    ticket      jsonb NOT NULL,
    created_at  timestamptz NOT NULL
);
CREATE INDEX run_created_at_idx ON run (created_at DESC);

-- Append-only and hash-chained. chain_id is 'run:<uuid>' for a run's own chain
-- and 'global' for the anchor chain (ARCHITECTURE section 8, A17).
CREATE TABLE ledger_event (
    seq        bigserial PRIMARY KEY,
    chain_id   text NOT NULL,
    chain_seq  integer NOT NULL CHECK (chain_seq >= 1),
    run_id     uuid REFERENCES run (id),
    kind       text NOT NULL,
    payload    jsonb NOT NULL,
    created_at timestamptz NOT NULL,
    prev_hash  text NOT NULL,
    hash       text NOT NULL,
    UNIQUE (chain_id, chain_seq)
);
CREATE INDEX ledger_event_run_idx ON ledger_event (run_id, chain_seq);

CREATE FUNCTION ledger_event_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'ledger_event is append-only: % is not allowed', TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$;

CREATE TRIGGER ledger_event_no_update_delete
    BEFORE UPDATE OR DELETE ON ledger_event
    FOR EACH ROW EXECUTE FUNCTION ledger_event_append_only();

CREATE TRIGGER ledger_event_no_truncate
    BEFORE TRUNCATE ON ledger_event
    FOR EACH STATEMENT EXECUTE FUNCTION ledger_event_append_only();
