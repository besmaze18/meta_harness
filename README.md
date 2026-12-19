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

Build is real: the runner clones the project's repository, runs the assigned harness in a
sandbox (a container with no network, a read-only root and a non-root user), runs the
project's checks there, stores what it saw as evidence and pushes a branch. Projects are in
`factory/projects.yaml`. The `demo` project is a small fixture repository the runner creates,
and its harness is the stub, which applies scripted edits in place of a model. The other
stages are placeholders until the later tickets fill them in.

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
