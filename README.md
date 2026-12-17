# Meta Harness

A governed control plane above coding-agent harnesses: tracker ticket, gated workflow, deployed
change, with a full ledger. Read `docs/SPEC.md`, `docs/ARCHITECTURE.md` and `docs/TICKETS.md`;
the rules for contributors and coding agents are in `CLAUDE.md`.

## Run it locally

```sh
docker compose -f deploy/compose/compose.yaml up -d --build --wait
curl localhost:8000/health
```

The stack is `api`, Postgres and SeaweedFS (S3-compatible, Apache-2.0).

## Develop

```sh
uv sync
uv run ruff check . && uv run ruff format --check .
uv run pyright
uv run python tools/check_licences.py   # every dependency must be in LICENSES.md
uv run pytest                           # unit tests
API_BASE_URL=http://localhost:8000 uv run pytest -m stack   # against the Compose stack
```

Adding a dependency means adding its row to `LICENSES.md`; CI fails otherwise.
