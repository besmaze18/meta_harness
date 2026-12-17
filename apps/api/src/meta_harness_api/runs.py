"""Run records: create, list, read, and the audit export."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from . import ledger
from .db import Conn, Pool, Record

router = APIRouter()


class RunCreate(BaseModel):
    tracker_key: str = Field(min_length=1, max_length=200)
    project: str = Field(min_length=1, max_length=200)
    title: str | None = Field(default=None, max_length=500)
    ticket: dict[str, Any] = Field(default_factory=dict)


class Run(BaseModel):
    id: UUID
    tracker_key: str
    project: str
    title: str | None
    risk_class: str | None
    status: str
    created_at: datetime


def _pool(request: Request) -> Pool:
    return request.app.state.pool


def _run(row: Record) -> Run:
    return Run(**{k: row[k] for k in Run.model_fields})


async def _fetch_run(conn: Conn, run_id: UUID) -> Record:
    row = await conn.fetchrow("SELECT * FROM run WHERE id = $1", run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="run not found")
    return row


@router.post("/runs", status_code=201)
async def create_run(body: RunCreate, request: Request) -> Run:
    run_id = uuid4()
    async with _pool(request).acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            "INSERT INTO run (id, tracker_key, project, title, status, ticket, created_at) "
            "VALUES ($1, $2, $3, $4, 'created', $5, $6) RETURNING *",
            run_id,
            body.tracker_key,
            body.project,
            body.title,
            body.ticket,
            datetime.now(UTC),
        )
        assert row is not None
        await ledger.append(
            conn,
            chain_id=ledger.run_chain(run_id),
            run_id=run_id,
            kind="run.created",
            payload={
                "tracker_key": body.tracker_key,
                "project": body.project,
                "title": body.title,
                "ticket": body.ticket,
            },
        )
        await ledger.append(
            conn,
            chain_id=ledger.run_chain(run_id),
            run_id=run_id,
            kind="run.status_changed",
            payload={"from": None, "to": "created"},
        )
    return _run(row)


@router.get("/runs")
async def list_runs(request: Request, limit: int = 100) -> list[Run]:
    limit = max(1, min(limit, 500))
    async with _pool(request).acquire() as conn:
        rows = await conn.fetch("SELECT * FROM run ORDER BY created_at DESC LIMIT $1", limit)
    return [_run(r) for r in rows]


@router.get("/runs/{run_id}")
async def get_run(run_id: UUID, request: Request) -> Run:
    async with _pool(request).acquire() as conn:
        return _run(await _fetch_run(conn, run_id))


@router.get("/runs/{run_id}/audit-export")
async def audit_export(run_id: UUID, request: Request) -> dict[str, Any]:
    """The run, its ledger events in order, and whether the hash chain is intact."""
    async with _pool(request).acquire() as conn:
        run = _run(await _fetch_run(conn, run_id))
        events = await ledger.read_chain(conn, ledger.run_chain(run_id))
    return {
        "run": run.model_dump(mode="json"),
        "chain": ledger.verify(events).to_json(),
        "events": [e.to_json() for e in events],
    }
