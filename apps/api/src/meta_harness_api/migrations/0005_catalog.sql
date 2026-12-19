-- The catalogue: models, skills, agents, workflows and connectors, all
-- editable at run time. Names are slugs and serve as keys.

CREATE TABLE model (
    name       text PRIMARY KEY,
    title      text NOT NULL,
    provider   text NOT NULL
        CHECK (provider IN ('stub', 'anthropic', 'openai_compatible', 'bedrock')),
    model_id   text NOT NULL,
    base_url   text,
    secret     text,              -- the provider key, encrypted; never returned by the api
    settings   jsonb NOT NULL DEFAULT '{}',
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE skill (
    name        text PRIMARY KEY,
    title       text NOT NULL,
    description text NOT NULL DEFAULT '',
    content     text NOT NULL DEFAULT '',
    updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE agent (
    name         text PRIMARY KEY,
    title        text NOT NULL,
    role         text NOT NULL DEFAULT '',
    instructions text NOT NULL DEFAULT '',
    executor     text NOT NULL DEFAULT 'model' CHECK (executor IN ('model', 'harness')),
    harness      text,
    model        text REFERENCES model (name) ON DELETE SET NULL,
    skills       jsonb NOT NULL DEFAULT '[]',
    updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE workflow (
    name       text PRIMARY KEY,
    definition jsonb NOT NULL,
    digest     text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- Every definition a run has started on, kept so the run can finish on it
-- after the workflow is edited.
CREATE TABLE workflow_version (
    digest     text PRIMARY KEY,
    name       text NOT NULL,
    definition jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE connector (
    name       text PRIMARY KEY,
    title      text NOT NULL,
    kind       text NOT NULL CHECK (kind IN ('github', 'jira', 'slack', 'azure_devops')),
    config     jsonb NOT NULL DEFAULT '{}',
    secret     text,              -- token, encrypted; never returned by the api
    last_test  jsonb,
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- What a model answered for one agent attempt. Keyed by run, stage and
-- attempt, so a resumed run reads the answer and calls no model (invariant 6).
CREATE TABLE agent_output (
    run_id         uuid NOT NULL REFERENCES run (id),
    stage          text NOT NULL,
    attempt        integer NOT NULL,
    agent          text NOT NULL,
    provider       text NOT NULL,
    assigned_model text NOT NULL,
    answered_model text NOT NULL,
    system_prompt  text NOT NULL,
    prompt         text NOT NULL,
    output         text NOT NULL,
    error          text,
    usage          jsonb NOT NULL DEFAULT '{}',
    latency_ms     integer NOT NULL DEFAULT 0,
    created_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, stage, attempt)
);

ALTER TABLE run ADD COLUMN workflow text;
ALTER TABLE run ADD COLUMN workflow_digest text;
