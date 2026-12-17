"""Connection pool and forward-only SQL migrations."""

import json
from importlib import resources
from typing import Any

import asyncpg

# asyncpg ships no type stubs; these aliases mark intent.
Conn = Any  # a connection, or a pool-acquired proxy
Pool = Any
Record = Any

_MIGRATION_LOCK = 7_203_001  # arbitrary, stable advisory-lock key


async def init_connection(conn: Conn) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def create_pool(database_url: str) -> Pool:
    return await asyncpg.create_pool(database_url, min_size=1, max_size=10, init=init_connection)


async def migrate(pool: Pool) -> list[str]:
    """Apply migrations not yet recorded. Safe to run from several processes."""
    files = sorted(
        (
            f
            for f in resources.files(__package__).joinpath("migrations").iterdir()
            if f.name.endswith(".sql")
        ),
        key=lambda f: f.name,
    )
    applied: list[str] = []
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock($1)", _MIGRATION_LOCK)
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migration ("
            "version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {r["version"] for r in await conn.fetch("SELECT version FROM schema_migration")}
        for file in files:
            if file.name in done:
                continue
            await conn.execute(file.read_text())
            await conn.execute("INSERT INTO schema_migration (version) VALUES ($1)", file.name)
            applied.append(file.name)
    return applied
