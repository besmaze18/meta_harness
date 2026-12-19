"""The job table as a queue, and the side-effect register.

`JobClient` is the orchestrator's side (the JobPort): start or attach, then
wait. `JobQueue` is the runner's side: claim, heartbeat, finish, and find jobs
whose runner has gone.
"""

import asyncio
import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from meta_harness_contract import ExecutorRequest, ExecutorResponse, JobStatus

Pool = Any  # asyncpg ships no type stubs

TERMINAL = ("passed", "failed", "budget_exhausted", "error")
RUNNER_LOST = "the runner stopped while the job was running"


def _json(value: Any) -> Any:
    """Rows come back as text unless the pool registered a jsonb codec."""
    return json.loads(value) if isinstance(value, str) else value


async def fail_stale(pool: Pool, stale_after_s: float) -> list[str]:
    """Fail running jobs whose runner has stopped sending heartbeats."""
    lost = ExecutorResponse(status=JobStatus.ERROR, reason=RUNNER_LOST)
    rows = await pool.fetch(
        "UPDATE sandbox_job SET status = 'error', response = $1::text::jsonb, ended_at = now() "
        "WHERE status = 'running' AND heartbeat_at < now() - make_interval(secs => $2) "
        "RETURNING idempotency_key",
        lost.model_dump_json(),
        float(stale_after_s),
    )
    return [r["idempotency_key"] for r in rows]


class JobClient:
    def __init__(
        self, pool: Pool, queue: str = "default", poll_s: float = 0.3, stale_after_s: float = 20.0
    ) -> None:
        self._pool = pool
        self._queue = queue
        self._poll_s = poll_s
        self._stale_after_s = stale_after_s

    async def run(self, request: ExecutorRequest) -> ExecutorResponse:
        # Inserting is how a job starts; a conflict means it exists, so attach.
        await self._pool.execute(
            "INSERT INTO sandbox_job (idempotency_key, run_id, stage, attempt, queue, request) "
            "VALUES ($1, $2, $3, $4, $5, $6::text::jsonb) ON CONFLICT (idempotency_key) DO NOTHING",
            request.idempotency_key,
            UUID(request.run_id),
            request.stage,
            request.attempt,
            self._queue,
            request.model_dump_json(),
        )
        while True:
            row = await self._pool.fetchrow(
                "SELECT status, response FROM sandbox_job WHERE idempotency_key = $1",
                request.idempotency_key,
            )
            if row["status"] in TERMINAL:
                return ExecutorResponse.model_validate(_json(row["response"]))
            await fail_stale(self._pool, self._stale_after_s)
            await asyncio.sleep(self._poll_s)


@dataclass(frozen=True)
class ClaimedJob:
    key: str
    request: ExecutorRequest


class JobQueue:
    def __init__(self, pool: Pool, runner_id: str, queue: str = "default") -> None:
        self._pool = pool
        self._runner_id = runner_id
        self._queue = queue

    async def claim(self) -> ClaimedJob | None:
        row = await self._pool.fetchrow(
            "UPDATE sandbox_job SET status = 'running', runner_id = $1, started_at = now(), "
            "heartbeat_at = now(), sandbox_ref = 'mh-' || left(idempotency_key, 24) "
            "WHERE idempotency_key = ("
            "  SELECT idempotency_key FROM sandbox_job WHERE status = 'queued' AND queue = $2 "
            "  ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED) "
            "RETURNING idempotency_key, request",
            self._runner_id,
            self._queue,
        )
        if row is None:
            return None
        request = ExecutorRequest.model_validate(_json(row["request"]))
        return ClaimedJob(row["idempotency_key"], request)

    async def heartbeat(self, key: str) -> bool:
        """False once the job is no longer this runner's to work on."""
        done = await self._pool.execute(
            "UPDATE sandbox_job SET heartbeat_at = now() "
            "WHERE idempotency_key = $1 AND runner_id = $2 AND status = 'running'",
            key,
            self._runner_id,
        )
        return done.endswith(" 1")

    async def finish(self, key: str, response: ExecutorResponse) -> bool:
        """Store the result. False if the job was taken away in the meantime."""
        done = await self._pool.execute(
            "UPDATE sandbox_job SET status = $3, response = $4::text::jsonb, ended_at = now() "
            "WHERE idempotency_key = $1 AND runner_id = $2 AND status = 'running'",
            key,
            self._runner_id,
            str(response.status),
            response.model_dump_json(),
        )
        return done.endswith(" 1")

    async def ended(self, keys: list[str]) -> set[str]:
        """Which of these jobs are over. A key the table does not know is not
        ours to judge and is left out."""
        rows = await self._pool.fetch(
            "SELECT idempotency_key FROM sandbox_job "
            "WHERE idempotency_key = ANY($1::text[]) AND status = ANY($2::text[])",
            keys,
            list(TERMINAL),
        )
        return {r["idempotency_key"] for r in rows}


class SideEffects:
    """Record, send, confirm. `begin` returns False when the write was already
    confirmed, and the caller then skips it."""

    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def begin(self, key: str, run_id: str, kind: str, target: str) -> bool:
        await self._pool.execute(
            "INSERT INTO side_effect (key, run_id, kind, target) VALUES ($1, $2, $3, $4) "
            "ON CONFLICT (key) DO NOTHING",
            key,
            UUID(run_id),
            kind,
            target,
        )
        status = await self._pool.fetchval("SELECT status FROM side_effect WHERE key = $1", key)
        return status != "done"

    async def done(self, key: str, detail: dict[str, Any]) -> None:
        await self._pool.execute(
            "UPDATE side_effect SET status = 'done', detail = $2::text::jsonb, "
            "completed_at = now() WHERE key = $1",
            key,
            json.dumps(detail),
        )
