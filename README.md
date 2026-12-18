# Meta Harness

A governed control plane above coding-agent harnesses: tracker ticket, gated workflow, deployed
change, with a full ledger. Read `docs/SPEC.md`, `docs/ARCHITECTURE.md` and `docs/TICKETS.md`;
the rules for contributors and coding agents are in `CLAUDE.md`.

## Run it locally

```sh
docker compose -f deploy/compose/compose.yaml up -d --build --wait
curl localhost:8000/health
```

The stack is `api`, `portal` (http://localhost:8080), Postgres and SeaweedFS (S3-compatible,
Apache-2.0). Start a run with:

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
`approve` need a `comment`. Stages are placeholders until the later tickets fill them in.

## Develop

```sh
uv sync
uv run ruff check . && uv run ruff format --check .
uv run pyright
uv run python tools/check_licences.py --npm-lock apps/portal/package-lock.json   # every dependency must be in LICENSES.md
uv run pytest                           # unit tests
# against the Compose stack
API_BASE_URL=http://localhost:8000 \
  DATABASE_URL=postgresql://harness_app:harness-app@localhost:5432/harness \
  MIGRATION_DATABASE_URL=postgresql://harness:harness@localhost:5432/harness \
  RUNTIME_DB_ROLE=harness_app uv run pytest
(cd apps/portal && npm ci && PORTAL_URL=http://localhost:8080 npx playwright test)
```

Adding a dependency means adding its row to `LICENSES.md`; CI fails otherwise.
