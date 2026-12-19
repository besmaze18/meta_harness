"""Connection pool, forward-only SQL migrations and the runtime role's grants.

Two database roles (ARCHITECTURE section 11). The owner role runs migrations
and owns the tables. The service connects as a runtime role that can read and
insert ledger events but cannot update, delete or truncate them, and, not
being the owner, cannot switch the append-only triggers off.
"""

import json
import re
from importlib import resources
from typing import Any

import asyncpg

# asyncpg ships no type stubs; these aliases mark intent.
Conn = Any  # a connection, or a pool-acquired proxy
Pool = Any
Record = Any

_MIGRATION_LOCK = 7_203_001  # arbitrary, stable advisory-lock key
_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


async def init_connection(conn: Conn) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def create_pool(database_url: str) -> Pool:
    return await asyncpg.create_pool(database_url, min_size=1, max_size=10, init=init_connection)


async def migrate(owner_url: str, runtime_role: str | None = None) -> list[str]:
    """Apply migrations not yet recorded, then grant the runtime role its rights.

    Connects as the owner for the duration only. Safe to run from several processes.
    """
    if runtime_role is not None and not _ROLE_NAME.match(runtime_role):
        raise ValueError(f"not a plain role name: {runtime_role!r}")
    files = sorted(
        (
            f
            for f in resources.files(__package__).joinpath("migrations").iterdir()
            if f.name.endswith(".sql")
        ),
        key=lambda f: f.name,
    )
    applied: list[str] = []
    conn = await asyncpg.connect(owner_url)
    try:
        async with conn.transaction():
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
            if runtime_role is not None:
                await conn.execute(_grants(runtime_role))
    finally:
        await conn.close()
    return applied


def _grants(role: str) -> str:
    """Idempotent. The ledger is insert-and-read only for the runtime role."""
    return f"""
        GRANT USAGE ON SCHEMA public TO {role};
        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role};
        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role};
        REVOKE ALL ON ledger_event, schema_migration FROM {role};
        GRANT SELECT, INSERT ON ledger_event TO {role};
        GRANT SELECT ON schema_migration TO {role};
        REVOKE DELETE, TRUNCATE ON ledger_chain_head FROM {role};
    """
