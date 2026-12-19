"""The orchestrator's RunRecorder port, backed by the run table and the ledger."""

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from meta_harness_orchestrator import RunStatus

from . import ledger
from .db import Pool

# Called after an event is first recorded: (run id, kind, payload).
OnEvent = Callable[[str, str, dict[str, Any]], Awaitable[None]]


class LedgerRecorder:
    """Each call is one transaction and is idempotent on `key` (invariant 6)."""

    def __init__(self, pool: Pool, on_event: OnEvent | None = None) -> None:
        self._pool = pool
        self._on_event = on_event

    async def record(self, run_id: str, kind: str, payload: dict[str, Any], *, key: str) -> None:
        run = UUID(run_id)
        chain_id, dedupe_key = ledger.run_chain(run), f"event:{key}"
        async with self._pool.acquire() as conn, conn.transaction():
            await ledger.lock_chain(conn, chain_id)
            first_time = not await ledger.has_event(conn, chain_id, dedupe_key)
            await ledger.append(
                conn,
                chain_id=chain_id,
                run_id=run,
                kind=kind,
                payload=payload,
                dedupe_key=dedupe_key,
            )
        if first_time and self._on_event is not None:
            await self._on_event(run_id, kind, payload)

    async def set_status(
        self, run_id: str, status: RunStatus, *, stage: str | None, key: str, final: bool = False
    ) -> None:
        run = UUID(run_id)
        chain_id = ledger.run_chain(run)
        dedupe_key = f"status:{key}"
        async with self._pool.acquire() as conn, conn.transaction():
            # Taking the chain lock first makes "seen before?" and the update one step.
            await ledger.lock_chain(conn, chain_id)
            if await ledger.has_event(conn, chain_id, dedupe_key):
                return
            previous = await conn.fetchval("SELECT status FROM run WHERE id = $1 FOR UPDATE", run)
            await conn.execute(
                "UPDATE run SET status = $2, current_stage = COALESCE($3, current_stage) "
                "WHERE id = $1",
                run,
                str(status),
                stage,
            )
            await ledger.append(
                conn,
                chain_id=chain_id,
                run_id=run,
                kind="run.status_changed",
                payload={"from": previous, "to": str(status), "stage": stage},
                dedupe_key=dedupe_key,
            )
            if final:
                await ledger.anchor_run(conn, run)

    async def set_risk_class(self, run_id: str, risk_class: str, *, key: str) -> None:
        run = UUID(run_id)
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute("UPDATE run SET risk_class = $2 WHERE id = $1", run, risk_class)
            await ledger.append(
                conn,
                chain_id=ledger.run_chain(run),
                run_id=run,
                kind="run.risk_classified",
                payload={"risk_class": risk_class},
                dedupe_key=f"risk:{key}",
            )
