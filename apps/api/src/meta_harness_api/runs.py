"""Run records: create, list, read, and the audit export."""

from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from meta_harness_orchestrator import (
    Decision,
    DecisionKind,
    NoPendingApprovalError,
    Orchestrator,
    RunBusyError,
    RunStatus,
    StaleApprovalError,
)

from . import ledger
from .db import Conn, Pool, Record

router = APIRouter()

STATUS_CREATED = str(RunStatus.CREATED)


class RunCreate(BaseModel):
    tracker_key: str = Field(min_length=1, max_length=200)
    project: str = Field(min_length=1, max_length=200)
    title: str | None = Field(default=None, max_length=500)
    ticket: dict[str, Any] = Field(default_factory=dict)
    start: bool = True  # false creates the record only; POST /runs/{id}/start begins it


class DecisionBody(BaseModel):
    """One of the four decisions on the run's pending approval (FR-04)."""

    approval_id: str = Field(min_length=1, max_length=200)
    decision: DecisionKind
    actor: str = Field(min_length=1, max_length=200)
    comment: str = Field(default="", max_length=5000)


class Run(BaseModel):
    id: UUID
    tracker_key: str
    project: str
    title: str | None
    risk_class: str | None
    status: str
    current_stage: str | None
    created_at: datetime


def _pool(request: Request) -> Pool:
    return request.app.state.pool


def _orchestrator(request: Request) -> Orchestrator:
    return request.app.state.orchestrator


async def interrupted_run_ids(pool: Pool) -> list[str]:
    """Runs a stopped process left unfinished and not waiting on a person."""
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id FROM run WHERE status = ANY($1::text[]) ORDER BY created_at",
            [str(RunStatus.RUNNING), str(RunStatus.ERROR)],
        )
    return [str(r["id"]) for r in rows]


def _run(row: Record) -> Run:
    return Run(**{k: row[k] for k in Run.model_fields})


async def _fetch_run(conn: Conn, run_id: UUID) -> Record:
    row = await conn.fetchrow("SELECT * FROM run WHERE id = $1", run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="run not found")
    return row


@router.post("/runs", status_code=201)
async def create_run(
    body: RunCreate,
    request: Request,
    response: Response,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=200)] = None,
) -> Run:
    """Create a run. Repeating the request with the same Idempotency-Key header
    returns the first run with status 200 and writes nothing."""
    if body.project not in _orchestrator(request).projects:
        raise HTTPException(status_code=422, detail=f"unknown project: {body.project}")
    run_id = uuid4()
    async with _pool(request).acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            "INSERT INTO run "
            "(id, tracker_key, project, title, status, ticket, created_at, idempotency_key) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8) "
            "ON CONFLICT (idempotency_key) DO NOTHING RETURNING *",
            run_id,
            body.tracker_key,
            body.project,
            body.title,
            STATUS_CREATED,
            body.ticket,
            datetime.now(UTC),
            idempotency_key,
        )
        if row is None:
            response.status_code = 200
            existing = await conn.fetchrow(
                "SELECT * FROM run WHERE idempotency_key = $1", idempotency_key
            )
            return _run(existing)
        chain_id = ledger.run_chain(run_id)
        await ledger.append(
            conn,
            chain_id=chain_id,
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
            chain_id=chain_id,
            run_id=run_id,
            kind="run.status_changed",
            payload={"from": None, "to": STATUS_CREATED},
        )
    if body.start:
        await _orchestrator(request).start(
            str(run_id), body.ticket, project=body.project, tracker_key=body.tracker_key
        )
    return _run(row)


@router.post("/runs/{run_id}/start", status_code=202)
async def start_run(run_id: UUID, request: Request) -> Run:
    """Begin the workflow of a run that was created without starting."""
    async with _pool(request).acquire() as conn:
        row = await _fetch_run(conn, run_id)
    if row["status"] != STATUS_CREATED:
        raise HTTPException(status_code=409, detail=f"run is {row['status']}, not created")
    try:
        await _orchestrator(request).start(
            str(run_id), row["ticket"], project=row["project"], tracker_key=row["tracker_key"]
        )
    except RunBusyError:
        raise HTTPException(status_code=409, detail="run is already starting") from None
    return _run(row)


@router.get("/projects")
async def projects(request: Request) -> list[str]:
    """Names of the projects a run can be started for."""
    return sorted(_orchestrator(request).projects)


@router.get("/workflow")
async def workflow(request: Request) -> dict[str, Any]:
    """The lane runs follow: its stages in order, for the run view."""
    definition = _orchestrator(request).workflow
    return {
        "name": definition.name,
        "stages": [
            {
                "id": stage.id,
                "kind": str(stage.kind),
                "gate": stage.gate,
                "executor": stage.executor.harness if stage.executor else None,
                "approval": None
                if stage.approval is None
                else "always"
                if stage.approval == "always"
                else {"risk_classes": stage.approval.risk_classes},
            }
            for stage in definition.stages
        ],
    }


@router.get("/approvals")
async def approvals_inbox(request: Request) -> list[dict[str, Any]]:
    """Every run waiting on a person, oldest first, with its review packet."""
    async with _pool(request).acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM run WHERE status = $1 ORDER BY created_at LIMIT 200",
            str(RunStatus.AWAITING_APPROVAL),
        )
    inbox: list[dict[str, Any]] = []
    for row in rows:
        packet = await _orchestrator(request).pending_approval(str(row["id"]))
        if packet is not None:
            inbox.append({"run": _run(row).model_dump(mode="json"), "packet": packet})
    return inbox


@router.get("/runs/{run_id}/approval")
async def pending_approval(run_id: UUID, request: Request) -> dict[str, Any]:
    """The review packet the run is waiting on."""
    async with _pool(request).acquire() as conn:
        await _fetch_run(conn, run_id)
    packet = await _orchestrator(request).pending_approval(str(run_id))
    if packet is None:
        raise HTTPException(status_code=404, detail="run is not waiting for a decision")
    return packet


@router.post("/runs/{run_id}/approval", status_code=202)
async def decide(run_id: UUID, body: DecisionBody, request: Request) -> Run:
    """Record a decision and resume the run. The run carries on in the background."""
    try:
        decision = Decision.model_validate(body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    async with _pool(request).acquire() as conn:
        row = await _fetch_run(conn, run_id)
    try:
        await _orchestrator(request).decide(str(run_id), decision)
    except NoPendingApprovalError:
        raise HTTPException(status_code=409, detail="run is not waiting for a decision") from None
    except StaleApprovalError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except RunBusyError:
        raise HTTPException(status_code=409, detail="run is being worked on") from None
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
    """The run, its ledger events in order, and whether the hash chain is intact.

    The chain is checked link by link, against its recorded head, and against
    its anchor on the global chain once the run has ended.
    """
    async with _pool(request).acquire() as conn, conn.transaction(readonly=True):
        run = _run(await _fetch_run(conn, run_id))
        events, check = await ledger.verify_run(conn, run_id)
        anchor = await ledger.read_anchor(conn, run_id)
    return {
        "run": run.model_dump(mode="json"),
        "chain": check.to_json(),
        "anchor": anchor.to_json() if anchor else None,
        "events": [e.to_json() for e in events],
    }
