"""The append-only, hash-chained ledger (CLAUDE.md invariant 5).

Each chain is ordered by chain_seq starting at 1. An event's hash covers its own
fields and the hash of the previous event in the same chain, so changing or
removing any row breaks every hash after it. A run has its own chain; the
'global' chain holds one anchor per finished run.

Removing the newest rows of a chain breaks no later hash, so each chain also
has a recorded head (ledger_chain_head), and a finished run has its head
written to the global chain. An export checks the chain against both.
"""

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from .db import Conn, Record

GENESIS_HASH = "0" * 64
GLOBAL_CHAIN = "global"
ANCHOR_KIND = "run.anchored"

JsonObject = dict[str, Any]


class LedgerError(Exception):
    """The ledger refused an operation."""


class ChainSealedError(LedgerError):
    """The chain was anchored; it accepts no further events."""


class ChainBrokenError(LedgerError):
    """The chain does not verify, so it cannot be anchored."""


def run_chain(run_id: UUID) -> str:
    return f"run:{run_id}"


def _timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds")


@dataclass(frozen=True)
class EventContent:
    """The fields an event's hash covers."""

    chain_id: str
    chain_seq: int
    run_id: UUID | None
    kind: str
    payload: JsonObject
    created_at: datetime
    prev_hash: str

    def content_json(self) -> JsonObject:
        return {
            "chain_id": self.chain_id,
            "chain_seq": self.chain_seq,
            "run_id": str(self.run_id) if self.run_id else None,
            "kind": self.kind,
            "payload": self.payload,
            "created_at": _timestamp(self.created_at),
            "prev_hash": self.prev_hash,
        }

    def digest(self) -> str:
        canonical = json.dumps(
            self.content_json(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class LedgerEvent(EventContent):
    seq: int
    hash: str

    def to_json(self) -> JsonObject:
        return {"seq": self.seq, **self.content_json(), "hash": self.hash}


@dataclass(frozen=True)
class ChainHead:
    """Where a chain is recorded to end."""

    length: int
    head_hash: str


@dataclass(frozen=True)
class ChainCheck:
    valid: bool
    length: int
    head_hash: str
    broken_at: int | None = None  # chain_seq of the first bad or missing event
    reason: str | None = None

    def to_json(self) -> JsonObject:
        return asdict(self)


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


async def has_event(conn: Conn, chain_id: str, dedupe_key: str) -> bool:
    return bool(
        await conn.fetchval(
            "SELECT 1 FROM ledger_event WHERE chain_id = $1 AND dedupe_key = $2",
            chain_id,
            dedupe_key,
        )
    )


async def lock_chain(conn: Conn, chain_id: str) -> None:
    """Writers to one chain take turns; other chains are not blocked."""
    if not conn.is_in_transaction():
        raise RuntimeError("ledger writes must run inside a transaction")
    await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", chain_id)


async def append(
    conn: Conn,
    *,
    chain_id: str,
    run_id: UUID | None,
    kind: str,
    payload: JsonObject,
    dedupe_key: str | None = None,
) -> LedgerEvent:
    """Append one event. Call inside the transaction that makes the change it records.

    With a `dedupe_key`, a second append with the same key on the same chain
    writes nothing and returns the first event.
    """
    await lock_chain(conn, chain_id)
    if dedupe_key is not None:
        existing = await conn.fetchrow(
            "SELECT * FROM ledger_event WHERE chain_id = $1 AND dedupe_key = $2",
            chain_id,
            dedupe_key,
        )
        if existing is not None:
            return _event(existing)
    head = await conn.fetchrow(
        "SELECT chain_seq, hash, sealed FROM ledger_chain_head WHERE chain_id = $1", chain_id
    )
    if head and head["sealed"]:
        raise ChainSealedError(f"chain {chain_id} is anchored and accepts no further events")
    # Hash the payload as the database will return it: jsonb rewrites some
    # numbers (1e25, -0.0), and an export recomputes the hash from what it reads.
    stored_payload: JsonObject = await conn.fetchval("SELECT $1::jsonb", payload)
    content = EventContent(
        chain_id=chain_id,
        chain_seq=head["chain_seq"] + 1 if head else 1,
        run_id=run_id,
        kind=kind,
        payload=stored_payload,
        created_at=datetime.now(UTC),
        prev_hash=head["hash"] if head else GENESIS_HASH,
    )
    digest = content.digest()
    row = await conn.fetchrow(
        "INSERT INTO ledger_event "
        "(chain_id, chain_seq, run_id, kind, payload, created_at, prev_hash, hash, dedupe_key) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) RETURNING *",
        content.chain_id,
        content.chain_seq,
        content.run_id,
        content.kind,
        content.payload,
        content.created_at,
        content.prev_hash,
        digest,
        dedupe_key,
    )
    await conn.execute(
        "INSERT INTO ledger_chain_head (chain_id, chain_seq, hash) VALUES ($1, $2, $3) "
        "ON CONFLICT (chain_id) DO UPDATE SET chain_seq = EXCLUDED.chain_seq, hash = EXCLUDED.hash",
        chain_id,
        content.chain_seq,
        digest,
    )
    return _event(row)


async def read_chain(conn: Conn, chain_id: str) -> list[LedgerEvent]:
    rows = await conn.fetch(
        "SELECT * FROM ledger_event WHERE chain_id = $1 ORDER BY chain_seq", chain_id
    )
    return [_event(r) for r in rows]


async def read_head(conn: Conn, chain_id: str) -> ChainHead | None:
    row = await conn.fetchrow(
        "SELECT chain_seq, hash FROM ledger_chain_head WHERE chain_id = $1", chain_id
    )
    return ChainHead(row["chain_seq"], row["hash"]) if row else None


async def read_anchor(conn: Conn, run_id: UUID) -> LedgerEvent | None:
    row = await conn.fetchrow(
        "SELECT * FROM ledger_event WHERE chain_id = $1 AND kind = $2 "
        "AND payload ->> 'run_id' = $3 ORDER BY chain_seq LIMIT 1",
        GLOBAL_CHAIN,
        ANCHOR_KIND,
        str(run_id),
    )
    return _event(row) if row else None


def anchored_head(anchor: LedgerEvent) -> ChainHead:
    return ChainHead(anchor.payload["length"], anchor.payload["head_hash"])


async def verify_run(conn: Conn, run_id: UUID) -> tuple[list[LedgerEvent], ChainCheck]:
    """Read a run's chain and check it against its recorded head and its anchor."""
    chain_id = run_chain(run_id)
    events = await read_chain(conn, chain_id)
    anchor = await read_anchor(conn, run_id)
    check = verify(events, await read_head(conn, chain_id))
    if check.valid and anchor is not None:
        check = verify(events, anchored_head(anchor), recorded_by="its anchor")
    return events, check


async def anchor_run(conn: Conn, run_id: UUID) -> LedgerEvent:
    """Seal a finished run's chain and write its head to the global chain.

    Idempotent: a run already anchored returns its existing anchor. A chain
    that does not verify is not anchored.
    """
    chain_id = run_chain(run_id)
    await lock_chain(conn, chain_id)
    existing = await read_anchor(conn, run_id)
    if existing is not None:
        return existing
    check = verify(await read_chain(conn, chain_id), await read_head(conn, chain_id))
    if not check.valid:
        raise ChainBrokenError(f"chain {chain_id} does not verify: {check.reason}")
    if check.length == 0:
        raise ChainBrokenError(f"chain {chain_id} has no events to anchor")
    await conn.execute("UPDATE ledger_chain_head SET sealed = true WHERE chain_id = $1", chain_id)
    return await append(
        conn,
        chain_id=GLOBAL_CHAIN,
        run_id=None,
        kind=ANCHOR_KIND,
        payload={"run_id": str(run_id), "length": check.length, "head_hash": check.head_hash},
    )


def verify(
    events: list[LedgerEvent],
    recorded: ChainHead | None = None,
    *,
    recorded_by: str = "its recorded head",
) -> ChainCheck:
    """Recompute every hash in order and report the first event that does not fit.

    With a recorded head, also require the chain to end exactly there.
    """
    prev_hash = GENESIS_HASH
    for position, event in enumerate(events, start=1):
        reason = _misfit(event, position, prev_hash)
        if reason:
            return ChainCheck(False, len(events), prev_hash, broken_at=position, reason=reason)
        prev_hash = event.hash
    if recorded is not None and (len(events), prev_hash) != (recorded.length, recorded.head_hash):
        return ChainCheck(
            False,
            len(events),
            prev_hash,
            broken_at=min(len(events), recorded.length) + 1,
            reason=f"the chain has {len(events)} events but {recorded_by} says {recorded.length}"
            if len(events) != recorded.length
            else f"the chain's last hash does not match {recorded_by}",
        )
    return ChainCheck(True, len(events), prev_hash)


def _misfit(event: LedgerEvent, position: int, prev_hash: str) -> str | None:
    if event.chain_seq != position:
        return f"expected chain_seq {position}, found {event.chain_seq}"
    if event.prev_hash != prev_hash:
        return "prev_hash does not match the previous event"
    if event.hash != event.digest():
        return "stored hash does not match the event's content"
    return None
