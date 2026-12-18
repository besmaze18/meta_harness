-- A retried POST /runs with the same key returns the first run (invariant 6).
ALTER TABLE run ADD COLUMN idempotency_key text UNIQUE;

-- The recorded head of each chain. An export compares a chain with its head,
-- so removing the newest rows is detected, not only changing older ones.
-- A sealed chain (an anchored run) accepts no further events.
CREATE TABLE ledger_chain_head (
    chain_id  text PRIMARY KEY,
    chain_seq integer NOT NULL,
    hash      text NOT NULL,
    sealed    boolean NOT NULL DEFAULT false
);

INSERT INTO ledger_chain_head (chain_id, chain_seq, hash)
SELECT DISTINCT ON (chain_id) chain_id, chain_seq, hash
FROM ledger_event
ORDER BY chain_id, chain_seq DESC;

CREATE INDEX ledger_event_anchor_idx ON ledger_event ((payload ->> 'run_id'))
    WHERE chain_id = 'global' AND kind = 'run.anchored';
