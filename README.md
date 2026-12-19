# Meta Harness

A governed control plane above coding-agent harnesses: tracker ticket, gated workflow, deployed
change, with a full ledger. Read `docs/SPEC.md`, `docs/ARCHITECTURE.md` and `docs/TICKETS.md`;
the rules for contributors and coding agents are in `CLAUDE.md`.

## Run it locally

```sh
docker compose -f deploy/compose/compose.yaml up -d --build --wait
curl localhost:8000/health
```

The stack is `api`, `portal` (http://localhost:8080), `runner`, Postgres and SeaweedFS
(S3-compatible, Apache-2.0). Open the portal and press **Start a run**, or start one with:

```sh
curl -X POST localhost:8000/runs -H 'content-type: application/json' \
  -d '{"tracker_key": "DEMO-1", "project": "demo", "title": "First run", "ticket": {}}'
```

The run starts at once and pauses at its first approval. It appears in the portal, and
`GET /runs/{id}/audit-export` returns its ledger with a chain check. To decide the approval:

```sh
curl localhost:8000/runs/<run id>/approval          # the review packet, with its approval_id
curl -X POST localhost:8000/runs/<run id>/approval -H 'content-type: application/json' \
  -d '{"approval_id": "intent:1", "decision": "approve", "actor": "you@example.test"}'
```

The four decisions are `approve`, `request_changes`, `send_upstream` and `reject`; all but
`approve` need a `comment`.

## Set up your own orchestration

Everything a run uses is edited in the portal, under **Build**:

- **Models**: connect Anthropic, any OpenAI-compatible endpoint (a vendor, your gateway or a
  model you host) or Amazon Bedrock, then press **Save and test**. Keys are encrypted with
  `SECRETS_KEY` and never shown again. Set `SECRETS_KEY` in any real deployment; without it
  a development key is used.
  Self-hosted servers (Ollama, vLLM, LM Studio, llama.cpp) need no key, and **List models**
  asks the endpoint what it serves. A LiteLLM proxy takes its virtual keys. Under a model's
  **API keys** you can hold a key for a person, a group or a role; a run uses the key that
  fits whoever started it. Roles and groups are set under **People**.
- **Agents**: a role with instructions, skills and the model or harness it runs on. A
  business analyst, product owner, Java developer, Python developer, code reviewer and QA
  engineer are there to start from, all on the stub model until you connect a real one.
- **Workflows**: an ordered line of stages. Each stage has an agent, an optional gate and an
  optional approval. Saving adds a version; runs keep the version they started on.
- **Connectors**: GitHub, Jira and Azure DevOps supply tickets in the Start a run dialog;
  Slack hears when a run is waiting for approval.

**Logs** searches the whole ledger by run, kind, stage and text. A run's page shows what
each agent produced, and the evidence and transcript the runner captured for sandbox stages.

A stage whose agent runs on a harness is real work on code: the runner clones the project's
repository, runs the harness in a sandbox (a container with no network, a read-only root and
a non-root user), runs the project's checks there, stores what it saw as evidence and pushes
a branch. Projects are in `factory/projects.yaml`. The `demo` project is a small fixture
repository the runner creates. The only harness so far is the stub, which applies scripted
edits in place of a model. Rule and tool stages pass straight through for now, and there is
no sign-in yet.

## Develop

```sh
uv sync
uv run ruff check . && uv run ruff format --check .
uv run pyright
uv run python tools/check_licences.py --npm-lock apps/portal/package-lock.json   # every dependency must be in LICENSES.md
uv run pytest                           # unit tests (sandbox tests run when Docker is there)
# against the Compose stack
API_BASE_URL=http://localhost:8000 \
  DATABASE_URL=postgresql://harness_app:harness-app@localhost:5432/harness \
  MIGRATION_DATABASE_URL=postgresql://harness:harness@localhost:5432/harness \
  RUNTIME_DB_ROLE=harness_app uv run pytest
(cd apps/portal && npm ci && PORTAL_URL=http://localhost:8080 npx playwright test)
```

Adding a dependency means adding its row to `LICENSES.md`; CI fails otherwise.
