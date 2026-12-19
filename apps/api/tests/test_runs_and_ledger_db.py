"""T02 against a real Postgres. Skipped unless the database URLs are set.

DATABASE_URL is the runtime role; MIGRATION_DATABASE_URL is the owner.
"""

import asyncio
import os
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import httpx
import pytest

from meta_harness_api import ledger
from meta_harness_api.db import Conn

pytestmark = pytest.mark.skipif(
    not {"DATABASE_URL", "MIGRATION_DATABASE_URL"} <= os.environ.keys(),
    reason="DATABASE_URL and MIGRATION_DATABASE_URL not set",
)

TICKET = {"summary": "Add a renewal reminder", "labels": ["feature"], "estimate": 2.5}
TRIGGER = "ledger_event_no_update_delete"


async def _create(
    client: httpx.AsyncClient, ticket: dict[str, Any] | None = None, **headers: str
) -> dict[str, Any]:
    response = await client.post(
        "/runs",
        json={
            "tracker_key": "DEMO-1",
            "project": "demo",
            "title": "Reminder",
            "ticket": TICKET if ticket is None else ticket,
            "start": False,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _export(client: httpx.AsyncClient, run: dict[str, Any]) -> dict[str, Any]:
    return (await client.get(f"/runs/{run['id']}/audit-export")).json()


async def _as_administrator(owner_conn: Conn, statement: str, *args: object) -> None:
    """Run one statement with the append-only trigger switched off."""
    async with owner_conn.transaction():
        await owner_conn.execute(f"ALTER TABLE ledger_event DISABLE TRIGGER {TRIGGER}")
        await owner_conn.execute(statement, *args)
        await owner_conn.execute(f"ALTER TABLE ledger_event ENABLE TRIGGER {TRIGGER}")


# --- run records -----------------------------------------------------------


async def test_created_run_is_listed_and_readable(client: httpx.AsyncClient) -> None:
    run = await _create(client)
    assert run["status"] == "created" and run["tracker_key"] == "DEMO-1"
    listed = (await client.get("/runs")).json()
    assert run["id"] in [r["id"] for r in listed]
    assert (await client.get(f"/runs/{run['id']}")).json() == run


async def test_unknown_run_is_404(client: httpx.AsyncClient) -> None:
    assert (await client.get(f"/runs/{uuid4()}")).status_code == 404
    assert (await client.get(f"/runs/{uuid4()}/audit-export")).status_code == 404


async def test_invalid_payload_is_rejected(client: httpx.AsyncClient) -> None:
    response = await client.post("/runs", json={"tracker_key": "", "project": "demo"})
    assert response.status_code == 422


async def test_repeating_a_request_with_the_same_key_creates_one_run(
    client: httpx.AsyncClient,
) -> None:
    key = f"key-{uuid4()}"
    body = {"tracker_key": "DEMO-2", "project": "demo", "ticket": {}, "start": False}
    first, second, third = await asyncio.gather(
        *(client.post("/runs", json=body, headers={"Idempotency-Key": key}) for _ in range(3))
    )
    assert sorted(r.status_code for r in (first, second, third)) == [200, 200, 201]
    assert first.json() == second.json() == third.json()
    assert (await _export(client, first.json()))["chain"]["length"] == 2


async def test_requests_without_a_key_each_create_a_run(client: httpx.AsyncClient) -> None:
    assert (await _create(client))["id"] != (await _create(client))["id"]


# --- the ledger chain ------------------------------------------------------


async def test_run_creation_writes_a_chained_ledger(client: httpx.AsyncClient) -> None:
    run = await _create(client)
    export = await _export(client, run)
    events = export["events"]
    assert [e["kind"] for e in events] == ["run.created", "run.status_changed"]
    assert events[0]["prev_hash"] == ledger.GENESIS_HASH
    assert events[1]["prev_hash"] == events[0]["hash"]
    assert events[0]["payload"]["ticket"] == TICKET
    assert export["anchor"] is None
    assert export["chain"] == {
        "valid": True,
        "length": 2,
        "head_hash": events[1]["hash"],
        "broken_at": None,
        "reason": None,
    }


async def test_numbers_the_database_rewrites_do_not_raise_a_false_alarm(
    client: httpx.AsyncClient,
) -> None:
    """jsonb stores 1e25 as a 26-digit integer and drops the sign of -0.0."""
    ticket = {
        "huge_float": 1e25,
        "tiny": 1e-7,
        "negative_zero": -0.0,
        "big_int": 12345678901234567890123,
        "precise": 0.1234567890123456789,
        "nested": [{"x": 1.0, "y": 3e16}],
    }
    run = await _create(client, ticket)
    assert (await _export(client, run))["chain"]["valid"] is True


async def test_concurrent_appends_keep_one_unbroken_chain(client: httpx.AsyncClient) -> None:
    run = await _create(client)
    run_id = UUID(run["id"])
    pool = client._transport.app.state.pool  # type: ignore[attr-defined]

    async def add(n: int) -> None:
        async with pool.acquire() as c, c.transaction():
            await ledger.append(
                c, chain_id=ledger.run_chain(run_id), run_id=run_id, kind="test", payload={"n": n}
            )

    await asyncio.gather(*(add(n) for n in range(20)))
    chain = (await _export(client, run))["chain"]
    assert chain["valid"] and chain["length"] == 22


async def test_append_outside_a_transaction_is_refused(app_conn: Conn) -> None:
    with pytest.raises(RuntimeError, match="inside a transaction"):
        await ledger.append(app_conn, chain_id="x", run_id=None, kind="k", payload={})


# --- append-only at the database level -------------------------------------


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE ledger_event SET payload = '{}' WHERE run_id = $1",
        "DELETE FROM ledger_event WHERE run_id = $1",
    ],
)
async def test_the_service_role_may_not_update_or_delete_ledger_rows(
    client: httpx.AsyncClient, app_conn: Conn, statement: str
) -> None:
    run = await _create(client)
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await app_conn.execute(statement, UUID(run["id"]))
    assert (await _export(client, run))["chain"]["valid"]


@pytest.mark.parametrize(
    "statement",
    [
        "TRUNCATE ledger_event",
        f"ALTER TABLE ledger_event DISABLE TRIGGER {TRIGGER}",
        "DROP TABLE ledger_event",
        "DELETE FROM ledger_chain_head",
    ],
)
async def test_the_service_role_cannot_get_around_the_ledger(
    client: httpx.AsyncClient, app_conn: Conn, statement: str
) -> None:
    await _create(client)
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await app_conn.execute(statement)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE ledger_event SET payload = '{}' WHERE run_id = $1",
        "DELETE FROM ledger_event WHERE run_id = $1",
    ],
)
async def test_even_the_owner_is_stopped_by_the_trigger(
    client: httpx.AsyncClient, owner_conn: Conn, statement: str
) -> None:
    run = await _create(client)
    with pytest.raises(asyncpg.PostgresError, match="append-only"):
        await owner_conn.execute(statement, UUID(run["id"]))


async def test_the_owner_cannot_truncate(client: httpx.AsyncClient, owner_conn: Conn) -> None:
    await _create(client)
    with pytest.raises(asyncpg.PostgresError, match="append-only"):
        await owner_conn.execute("TRUNCATE ledger_event, ledger_chain_head")


# --- an export detects tampering by an administrator ------------------------


async def test_export_detects_a_changed_row(client: httpx.AsyncClient, owner_conn: Conn) -> None:
    run = await _create(client)
    await _as_administrator(
        owner_conn,
        "UPDATE ledger_event SET payload = jsonb_set(payload, '{tracker_key}', '\"EVIL-9\"') "
        "WHERE run_id = $1 AND chain_seq = 1",
        UUID(run["id"]),
    )
    chain = (await _export(client, run))["chain"]
    assert chain["valid"] is False and chain["broken_at"] == 1
    assert chain["reason"] == "stored hash does not match the event's content"


async def test_export_detects_a_removed_last_row(
    client: httpx.AsyncClient, owner_conn: Conn
) -> None:
    run = await _create(client)
    await _as_administrator(
        owner_conn,
        "DELETE FROM ledger_event WHERE run_id = $1 AND chain_seq = 2",
        UUID(run["id"]),
    )
    chain = (await _export(client, run))["chain"]
    assert chain["valid"] is False and chain["broken_at"] == 2
    assert chain["reason"] == "the chain has 1 events but its recorded head says 2"


# --- anchoring a finished run ------------------------------------------------


async def test_anchor_seals_the_run_and_records_its_head(
    client: httpx.AsyncClient, app_conn: Conn
) -> None:
    run = await _create(client)
    run_id = UUID(run["id"])
    before = await _export(client, run)
    async with app_conn.transaction():
        anchor = await ledger.anchor_run(app_conn, run_id)
    assert anchor.chain_id == ledger.GLOBAL_CHAIN and anchor.run_id is None
    assert anchor.payload == {
        "run_id": run["id"],
        "length": 2,
        "head_hash": before["chain"]["head_hash"],
    }
    after = await _export(client, run)
    assert after["chain"]["valid"] and after["anchor"]["hash"] == anchor.hash

    # Anchoring again returns the same anchor and writes nothing.
    async with app_conn.transaction():
        again = await ledger.anchor_run(app_conn, run_id)
    assert again == anchor

    # A sealed chain accepts no further events.
    with pytest.raises(ledger.ChainSealedError):
        async with app_conn.transaction():
            await ledger.append(
                app_conn, chain_id=ledger.run_chain(run_id), run_id=run_id, kind="late", payload={}
            )
    assert (await _export(client, run))["chain"]["length"] == 2


async def test_a_broken_chain_is_not_anchored(
    client: httpx.AsyncClient, app_conn: Conn, owner_conn: Conn
) -> None:
    run = await _create(client)
    await _as_administrator(
        owner_conn,
        "UPDATE ledger_event SET kind = 'forged' WHERE run_id = $1 AND chain_seq = 1",
        UUID(run["id"]),
    )
    with pytest.raises(ledger.ChainBrokenError):
        async with app_conn.transaction():
            await ledger.anchor_run(app_conn, UUID(run["id"]))
    assert (await _export(client, run))["anchor"] is None


async def test_rows_removed_after_anchoring_are_detected_even_if_the_head_is_edited(
    client: httpx.AsyncClient, app_conn: Conn, owner_conn: Conn
) -> None:
    """The recorded head is an ordinary row; the anchor is itself in the ledger."""
    run = await _create(client)
    run_id = UUID(run["id"])
    async with app_conn.transaction():
        await ledger.anchor_run(app_conn, run_id)
    first_hash = (await _export(client, run))["events"][0]["hash"]
    await _as_administrator(
        owner_conn, "DELETE FROM ledger_event WHERE run_id = $1 AND chain_seq = 2", run_id
    )
    await owner_conn.execute(
        "UPDATE ledger_chain_head SET chain_seq = 1, hash = $2 WHERE chain_id = $1",
        ledger.run_chain(run_id),
        first_hash,
    )
    chain = (await _export(client, run))["chain"]
    assert chain["valid"] is False
    assert chain["reason"] == "the chain has 1 events but its anchor says 2"
