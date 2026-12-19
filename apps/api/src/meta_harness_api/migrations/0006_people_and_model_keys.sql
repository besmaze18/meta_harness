-- People, and model keys held for one person, one group or one role.
-- A run records who started it; a model call for that run uses the narrowest
-- key that fits that person, and the model's shared key when none does.

CREATE TABLE person (
    name       text PRIMARY KEY,   -- how they sign decisions, usually an email
    title      text NOT NULL DEFAULT '',
    role       text NOT NULL DEFAULT '',
    groups     text[] NOT NULL DEFAULT '{}',
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE model_key (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    model      text NOT NULL REFERENCES model (name) ON DELETE CASCADE,
    scope      text NOT NULL CHECK (scope IN ('person', 'group', 'role')),
    subject    text NOT NULL,      -- the person's name, the group or the role
    label      text NOT NULL DEFAULT '',
    secret     text NOT NULL,      -- encrypted; never returned by the api
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (model, scope, subject)
);

ALTER TABLE run ADD COLUMN started_by text;
-- Which key a model call used: 'shared', or 'person:…', 'group:…', 'role:…'.
ALTER TABLE agent_output ADD COLUMN key_scope text NOT NULL DEFAULT 'shared';
