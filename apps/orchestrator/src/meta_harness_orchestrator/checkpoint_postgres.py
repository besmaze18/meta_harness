"""A LangGraph checkpoint saver on asyncpg.

Our own, because the upstream Postgres saver depends on an LGPL driver
(invariant 9). Implements the async half of `BaseCheckpointSaver`, which is
all the orchestrator calls. Each checkpoint is stored whole, in the
serialiser's own typed format; pending writes are stored one row each.

Verified against langgraph-checkpoint 4.4.1 (18 Dec 2026), by running the same
scenarios on this saver and on the library's in-memory saver. Transcript and
delta channels are not supported; the run state uses neither.

The tables are created by the api's migrations.
"""

from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
    get_checkpoint_metadata,
)

Pool = Any  # asyncpg.Pool; asyncpg ships no type stubs


def _config(thread_id: str, checkpoint_ns: str, checkpoint_id: str) -> RunnableConfig:
    return {
        "configurable": {
            "thread_id": thread_id,
            "checkpoint_ns": checkpoint_ns,
            "checkpoint_id": checkpoint_id,
        }
    }


def _configurable(config: RunnableConfig) -> dict[str, Any]:
    return config.get("configurable", {})


class AsyncpgSaver(BaseCheckpointSaver[int]):
    def __init__(self, pool: Pool) -> None:
        super().__init__()
        self._pool = pool

    async def _tuple(self, conn: Any, row: Any) -> CheckpointTuple:
        thread_id, checkpoint_ns, checkpoint_id = (
            row["thread_id"],
            row["checkpoint_ns"],
            row["checkpoint_id"],
        )
        writes = await conn.fetch(
            "SELECT task_id, channel, type, value FROM checkpoint_write "
            "WHERE thread_id = $1 AND checkpoint_ns = $2 AND checkpoint_id = $3 "
            "ORDER BY task_path, task_id, idx",
            thread_id,
            checkpoint_ns,
            checkpoint_id,
        )
        return CheckpointTuple(
            config=_config(thread_id, checkpoint_ns, checkpoint_id),
            checkpoint=self.serde.loads_typed((row["type"], row["checkpoint"])),
            metadata=self.serde.loads_typed((row["metadata_type"], row["metadata"])),
            parent_config=(
                _config(thread_id, checkpoint_ns, row["parent_checkpoint_id"])
                if row["parent_checkpoint_id"]
                else None
            ),
            pending_writes=[
                (w["task_id"], w["channel"], self.serde.loads_typed((w["type"], w["value"])))
                for w in writes
            ],
        )

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        """One checkpoint by id, or the thread's latest when the config names none."""
        thread_id: str = _configurable(config)["thread_id"]
        checkpoint_ns: str = _configurable(config).get("checkpoint_ns", "")
        checkpoint_id = get_checkpoint_id(config)
        async with self._pool.acquire() as conn:
            if checkpoint_id:
                row = await conn.fetchrow(
                    "SELECT * FROM checkpoint "
                    "WHERE thread_id = $1 AND checkpoint_ns = $2 AND checkpoint_id = $3",
                    thread_id,
                    checkpoint_ns,
                    checkpoint_id,
                )
            else:
                # Checkpoint ids sort from first to last.
                row = await conn.fetchrow(
                    "SELECT * FROM checkpoint WHERE thread_id = $1 AND checkpoint_ns = $2 "
                    "ORDER BY checkpoint_id DESC LIMIT 1",
                    thread_id,
                    checkpoint_ns,
                )
            return await self._tuple(conn, row) if row else None

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,  # noqa: A002 - the library's parameter name
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        """Checkpoints, newest first. `filter` matches metadata keys exactly."""
        clauses: list[str] = []
        args: list[Any] = []
        if config is not None:
            args.append(_configurable(config)["thread_id"])
            clauses.append(f"thread_id = ${len(args)}")
            if "checkpoint_ns" in _configurable(config):
                args.append(_configurable(config)["checkpoint_ns"])
                clauses.append(f"checkpoint_ns = ${len(args)}")
            if checkpoint_id := get_checkpoint_id(config):
                args.append(checkpoint_id)
                clauses.append(f"checkpoint_id = ${len(args)}")
        if before is not None and (before_id := get_checkpoint_id(before)):
            args.append(before_id)
            clauses.append(f"checkpoint_id < ${len(args)}")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        remaining = limit
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT * FROM checkpoint {where} ORDER BY checkpoint_id DESC",  # noqa: S608
                *args,
            )
            for row in rows:
                if remaining is not None and remaining <= 0:
                    break
                found = await self._tuple(conn, row)
                if filter and any(found.metadata.get(k) != v for k, v in filter.items()):
                    continue
                if remaining is not None:
                    remaining -= 1
                yield found

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        thread_id: str = _configurable(config)["thread_id"]
        checkpoint_ns: str = _configurable(config).get("checkpoint_ns", "")
        kind, blob = self.serde.dumps_typed(checkpoint)
        metadata_kind, metadata_blob = self.serde.dumps_typed(
            get_checkpoint_metadata(config, metadata)
        )
        async with self._pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO checkpoint (thread_id, checkpoint_ns, checkpoint_id, "
                "parent_checkpoint_id, type, checkpoint, metadata_type, metadata) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8) "
                "ON CONFLICT (thread_id, checkpoint_ns, checkpoint_id) DO UPDATE SET "
                "type = EXCLUDED.type, checkpoint = EXCLUDED.checkpoint, "
                "metadata_type = EXCLUDED.metadata_type, metadata = EXCLUDED.metadata",
                thread_id,
                checkpoint_ns,
                checkpoint["id"],
                _configurable(config).get("checkpoint_id"),
                kind,
                blob,
                metadata_kind,
                metadata_blob,
            )
        return _config(thread_id, checkpoint_ns, checkpoint["id"])

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        """Store a task's writes. A regular write is kept as first stored; a
        special write (error, interrupt, resume) replaces the earlier one."""
        thread_id: str = _configurable(config)["thread_id"]
        checkpoint_ns: str = _configurable(config).get("checkpoint_ns", "")
        checkpoint_id: str = _configurable(config)["checkpoint_id"]
        async with self._pool.acquire() as conn, conn.transaction():
            for position, (channel, value) in enumerate(writes):
                idx = WRITES_IDX_MAP.get(channel, position)
                kind, blob = self.serde.dumps_typed(value)
                on_conflict = (
                    "DO NOTHING"
                    if idx >= 0
                    else "DO UPDATE SET channel = EXCLUDED.channel, type = EXCLUDED.type, "
                    "value = EXCLUDED.value, task_path = EXCLUDED.task_path"
                )
                await conn.execute(
                    "INSERT INTO checkpoint_write (thread_id, checkpoint_ns, checkpoint_id, "
                    "task_id, idx, channel, type, value, task_path) "
                    "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) "
                    f"ON CONFLICT (thread_id, checkpoint_ns, checkpoint_id, task_id, idx) "
                    f"{on_conflict}",
                    thread_id,
                    checkpoint_ns,
                    checkpoint_id,
                    task_id,
                    idx,
                    channel,
                    kind,
                    blob,
                    task_path,
                )

    async def adelete_thread(self, thread_id: str) -> None:
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute("DELETE FROM checkpoint_write WHERE thread_id = $1", thread_id)
            await conn.execute("DELETE FROM checkpoint WHERE thread_id = $1", thread_id)
