"""The append-only, hash-chained ledger (CLAUDE.md invariant 5).

Each chain is ordered by chain_seq starting at 1. An event's hash covers its own
fields and the hash of the previous event in the same chain, so changing or
removing any row breaks every hash after it. A run has its own chain; the
'global' chain holds one anchor per finished run.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from .db import Conn, Record

GENESIS_HASH = "0" * 64
GLOBAL_CHAIN = "global"

JsonObject = dict[str, Any]


def run_chain(run_id: UUID) -> str:
    return f"run:{run_id}"


@dataclass(frozen=True)
class LedgerEvent:
    seq: int
    chain_id: str
    chain_seq: int
    run_id: UUID | None
    kind: str
    payload: JsonObject
    created_at: datetime
    prev_hash: str
    hash: str

    def to_json(self) -> JsonObject:
        return {
            "seq": self.seq,
            "chain_id": self.chain_id,
            "chain_seq": self.chain_seq,
            "run_id": str(self.run_id) if self.run_id else None,
            "kind": self.kind,
            "payload": self.payload,
            "created_at": _timestamp(self.created_at),
            "prev_hash": self.prev_hash,
            "hash": self.hash,
        }


@dataclass(frozen=True)
class ChainCheck:
    valid: bool
    length: int
    head_hash: str
    broken_at: int | None = None  # chain_seq of the first bad event
    reason: str | None = None

    def to_json(self) -> JsonObject:
        return {
            "valid": self.valid,
            "length": self.length,
            "head_hash": self.head_hash,
            "broken_at": self.broken_at,
            "reason": self.reason,
        }


def _timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def event_hash(
    *,
    chain_id: str,
    chain_seq: int,
    run_id: UUID | None,
    kind: str,
    payload: JsonObject,
    created_at: datetime,
    prev_hash: str,
) -> str:
    canonical = json.dumps(
        {
            "chain_id": chain_id,
            "chain_seq": chain_seq,
            "run_id": str(run_id) if run_id else None,
            "kind": kind,
            "payload": payload,
            "created_at": _timestamp(created_at),
            "prev_hash": prev_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _event(row: Record) -> LedgerEvent:
    return LedgerEvent(
        seq=row["seq"],
        chain_id=row["chain_id"],
        chain_seq=row["chain_seq"],
        run_id=row["run_id"],
        kind=row["kind"],
        payload=row["payload"],
        created_at=row["created_at"],
        prev_hash=row["prev_hash"],
        hash=row["hash"],
    )


async def append(
    conn: Conn,
    *,
    chain_id: str,
    run_id: UUID | None,
    kind: str,
    payload: JsonObject,
) -> LedgerEvent:
    """Append one event. Call inside the transaction that makes the change it records."""
    if not conn.is_in_transaction():
        raise RuntimeError("ledger.append must run inside a transaction")
    # Normalise through JSON so the hashed payload equals what jsonb returns.
    payload = json.loads(json.dumps(payload))
    # Writers to one chain take turns; other chains are not blocked.
    await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", chain_id)
    head = await conn.fetchrow(
        "SELECT chain_seq, hash FROM ledger_event WHERE chain_id = $1 "
        "ORDER BY chain_seq DESC LIMIT 1",
        chain_id,
    )
    chain_seq = head["chain_seq"] + 1 if head else 1
    prev_hash = head["hash"] if head else GENESIS_HASH
    created_at = datetime.now(UTC)
    digest = event_hash(
        chain_id=chain_id,
        chain_seq=chain_seq,
        run_id=run_id,
        kind=kind,
        payload=payload,
        created_at=created_at,
        prev_hash=prev_hash,
    )
    row = await conn.fetchrow(
        "INSERT INTO ledger_event "
        "(chain_id, chain_seq, run_id, kind, payload, created_at, prev_hash, hash) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8) RETURNING *",
        chain_id,
        chain_seq,
        run_id,
        kind,
        payload,
        created_at,
        prev_hash,
        digest,
    )
    assert row is not None
    return _event(row)


async def anchor_run(conn: Conn, run_id: UUID) -> LedgerEvent:
    """Write the run chain's head to the global chain. Called when a run ends."""
    check = verify(await read_chain(conn, run_chain(run_id)))
    return await append(
        conn,
        chain_id=GLOBAL_CHAIN,
        run_id=None,
        kind="run.anchored",
        payload={"run_id": str(run_id), "length": check.length, "head_hash": check.head_hash},
    )


async def read_chain(conn: Conn, chain_id: str) -> list[LedgerEvent]:
    rows = await conn.fetch(
        "SELECT * FROM ledger_event WHERE chain_id = $1 ORDER BY chain_seq", chain_id
    )
    return [_event(r) for r in rows]


def verify(events: list[LedgerEvent]) -> ChainCheck:
    """Recompute every hash in order and report the first event that does not fit."""
    prev_hash = GENESIS_HASH
    for position, event in enumerate(events, start=1):
        reason = _misfit(event, position, prev_hash)
        if reason:
            return ChainCheck(False, len(events), prev_hash, broken_at=position, reason=reason)
        prev_hash = event.hash
    return ChainCheck(True, len(events), prev_hash)


def _misfit(event: LedgerEvent, position: int, prev_hash: str) -> str | None:
    if event.chain_seq != position:
        return f"expected chain_seq {position}, found {event.chain_seq}"
    if event.prev_hash != prev_hash:
        return "prev_hash does not match the previous event"
    expected = event_hash(
        chain_id=event.chain_id,
        chain_seq=event.chain_seq,
        run_id=event.run_id,
        kind=event.kind,
        payload=event.payload,
        created_at=event.created_at,
        prev_hash=event.prev_hash,
    )
    if event.hash != expected:
        return "stored hash does not match the event's content"
    return None
