-- The role the api connects as. Its table rights are granted by the api's
-- migration step; it owns nothing, so it cannot alter the ledger's triggers.
CREATE ROLE harness_app LOGIN PASSWORD 'harness-app';
