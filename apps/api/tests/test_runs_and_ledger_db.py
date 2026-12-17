"""T02 against a real Postgres. Skipped unless DATABASE_URL is set."""

import asyncio
import os
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import httpx
import pytest

from meta_harness_api import ledger
from meta_harness_api.db import Conn

pytestmark = pytest.mark.skipif("DATABASE_URL" not in os.environ, reason="DATABASE_URL not set")

TICKET = {"summary": "Add a renewal reminder", "labels": ["feature"], "estimate": 2.5}


async def _create(client: httpx.AsyncClient, key: str = "DEMO-1") -> dict[str, Any]:
    response = await client.post(
        "/runs",
        json={"tracker_key": key, "project": "demo", "title": "Reminder", "ticket": TICKET},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_created_run_is_listed_and_readable(client: httpx.AsyncClient) -> None:
    run = await _create(client)
    assert run["status"] == "created" and run["tracker_key"] == "DEMO-1"
    listed = (await client.get("/runs")).json()
    assert run["id"] in [r["id"] for r in listed]
    assert (await client.get(f"/runs/{run['id']}")).json() == run


async def test_unknown_run_is_404(client: httpx.AsyncClient) -> None:
    assert (await client.get(f"/runs/{uuid4()}")).status_code == 404


async def test_invalid_payload_is_rejected(client: httpx.AsyncClient) -> None:
    response = await client.post("/runs", json={"tracker_key": "", "project": "demo"})
    assert response.status_code == 422


async def test_run_creation_writes_a_chained_ledger(client: httpx.AsyncClient) -> None:
    run = await _create(client)
    export = (await client.get(f"/runs/{run['id']}/audit-export")).json()
    events = export["events"]
    assert [e["kind"] for e in events] == ["run.created", "run.status_changed"]
    assert events[0]["prev_hash"] == ledger.GENESIS_HASH
    assert events[1]["prev_hash"] == events[0]["hash"]
    assert events[0]["payload"]["ticket"] == TICKET
    assert export["chain"] == {
        "valid": True,
        "length": 2,
        "head_hash": events[1]["hash"],
        "broken_at": None,
        "reason": None,
    }


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE ledger_event SET payload = '{}' WHERE run_id = $1",
        "DELETE FROM ledger_event WHERE run_id = $1",
    ],
)
async def test_ledger_rows_reject_update_and_delete(
    client: httpx.AsyncClient, conn: Conn, statement: str
) -> None:
    run = await _create(client)
    with pytest.raises(asyncpg.PostgresError, match="append-only"):
        await conn.execute(statement, UUID(run["id"]))
    export = (await client.get(f"/runs/{run['id']}/audit-export")).json()
    assert export["chain"]["valid"] and export["chain"]["length"] == 2


async def test_ledger_rejects_truncate(client: httpx.AsyncClient, conn: Conn) -> None:
    await _create(client)
    with pytest.raises(asyncpg.PostgresError, match="append-only"):
        await conn.execute("TRUNCATE ledger_event")


async def test_export_detects_a_tampered_row(client: httpx.AsyncClient, conn: Conn) -> None:
    """Someone with owner rights switches the trigger off and edits a row."""
    run = await _create(client)
    async with conn.transaction():
        await conn.execute("ALTER TABLE ledger_event DISABLE TRIGGER ledger_event_no_update_delete")
        await conn.execute(
            "UPDATE ledger_event SET payload = jsonb_set(payload, '{tracker_key}', '\"EVIL-9\"') "
            "WHERE run_id = $1 AND chain_seq = 1",
            UUID(run["id"]),
        )
        await conn.execute("ALTER TABLE ledger_event ENABLE TRIGGER ledger_event_no_update_delete")
    chain = (await client.get(f"/runs/{run['id']}/audit-export")).json()["chain"]
    assert chain["valid"] is False
    assert chain["broken_at"] == 1
    assert chain["reason"] == "stored hash does not match the event's content"


async def test_concurrent_appends_keep_one_unbroken_chain(
    client: httpx.AsyncClient,
) -> None:
    run = await _create(client)
    run_id = UUID(run["id"])
    pool = client._transport.app.state.pool  # type: ignore[attr-defined]

    async def add(n: int) -> None:
        async with pool.acquire() as c, c.transaction():
            await ledger.append(
                c, chain_id=ledger.run_chain(run_id), run_id=run_id, kind="test", payload={"n": n}
            )

    await asyncio.gather(*(add(n) for n in range(20)))
    chain = (await client.get(f"/runs/{run['id']}/audit-export")).json()["chain"]
    assert chain["valid"] and chain["length"] == 22


async def test_anchor_records_the_run_head_on_the_global_chain(
    client: httpx.AsyncClient, conn: Conn
) -> None:
    run = await _create(client)
    export = (await client.get(f"/runs/{run['id']}/audit-export")).json()
    async with conn.transaction():
        anchor = await ledger.anchor_run(conn, UUID(run["id"]))
    assert anchor.chain_id == ledger.GLOBAL_CHAIN and anchor.run_id is None
    assert anchor.payload == {
        "run_id": run["id"],
        "length": 2,
        "head_hash": export["chain"]["head_hash"],
    }
    assert ledger.verify(await ledger.read_chain(conn, ledger.GLOBAL_CHAIN)).valid


async def test_append_outside_a_transaction_is_refused(
    conn: Conn,
) -> None:
    with pytest.raises(RuntimeError, match="inside a transaction"):
        await ledger.append(conn, chain_id="x", run_id=None, kind="k", payload={})
