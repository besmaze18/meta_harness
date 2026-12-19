"""Reading what happened: ledger events across runs, what each agent was asked
and answered, and the evidence the runner kept."""

import asyncio
from typing import Any
from uuid import UUID

from botocore.exceptions import ClientError
from fastapi import APIRouter, HTTPException, Request

from meta_harness_runner.artefacts import artefact_key

from .db import Pool
from .health import s3_client

router = APIRouter()

ARTEFACT_NAMES = ("evidence.json", "transcript.jsonl")
MAX_ARTEFACT_BYTES = 2_000_000


def _pool(request: Request) -> Pool:
    return request.app.state.pool


@router.get("/logs")
async def logs(
    request: Request,
    run_id: UUID | None = None,
    kind: str | None = None,
    stage: str | None = None,
    q: str | None = None,
    before: int | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """Ledger events, newest first. `kind` matches a prefix (for example
    "job."), `q` searches the payload text, `before` pages back by sequence."""
    limit = max(1, min(limit, 500))
    where, args = ["TRUE"], []

    def add(clause: str, value: Any) -> None:
        args.append(value)
        where.append(clause.format(n=len(args)))

    if run_id is not None:
        add("e.run_id = ${n}", run_id)
    if kind:
        add("e.kind LIKE ${n} || '%'", kind)
    if stage:
        add("e.payload->>'stage' = ${n}", stage)
    if q:
        add("e.payload::text ILIKE '%' || ${n} || '%'", q)
    if before is not None:
        add("e.seq < ${n}", before)
    args.append(limit + 1)
    rows = await _pool(request).fetch(
        "SELECT e.seq, e.chain_id, e.run_id, e.kind, e.payload, e.created_at, e.hash, "
        "r.tracker_key, r.title FROM ledger_event e LEFT JOIN run r ON r.id = e.run_id "
        f"WHERE {' AND '.join(where)} ORDER BY e.seq DESC LIMIT ${len(args)}",
        *args,
    )
    page = [dict(r) for r in rows[:limit]]
    return {"events": page, "next_before": page[-1]["seq"] if len(rows) > limit else None}


@router.get("/logs/kinds")
async def log_kinds(request: Request) -> list[str]:
    rows = await _pool(request).fetch("SELECT DISTINCT kind FROM ledger_event ORDER BY kind")
    return [r["kind"] for r in rows]


@router.get("/runs/{run_id}/outputs")
async def agent_outputs(run_id: UUID, request: Request) -> list[dict[str, Any]]:
    """What each agent attempt was asked and what it answered."""
    rows = await _pool(request).fetch(
        "SELECT * FROM agent_output WHERE run_id = $1 ORDER BY created_at", run_id
    )
    return [dict(r) for r in rows]


@router.get("/runs/{run_id}/artefacts/{stage}/{attempt}/{name}")
async def artefact(
    run_id: UUID, stage: str, attempt: int, name: str, request: Request
) -> dict[str, Any]:
    """The runner's evidence or transcript for one job, as text."""
    if name not in ARTEFACT_NAMES:
        raise HTTPException(status_code=404, detail="no such artefact")
    settings = request.app.state.settings
    key = artefact_key(str(run_id), stage, attempt, name)

    def read() -> bytes:
        body = s3_client(settings).get_object(Bucket=settings.s3_bucket, Key=key)["Body"]
        return body.read(MAX_ARTEFACT_BYTES)

    try:
        content = await asyncio.to_thread(read)
    except ClientError:
        raise HTTPException(status_code=404, detail="the artefact is not stored") from None
    return {"name": name, "content": content.decode(errors="replace")}
