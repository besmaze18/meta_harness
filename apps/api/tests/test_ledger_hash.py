"""Pure tests of the hash chain; no database."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from meta_harness_api import ledger
from meta_harness_api.ledger import GENESIS_HASH, LedgerEvent


def _chain(length: int) -> list[LedgerEvent]:
    run_id = uuid4()
    chain_id = ledger.run_chain(run_id)
    events: list[LedgerEvent] = []
    prev = GENESIS_HASH
    start = datetime(2026, 12, 17, tzinfo=UTC)
    for seq in range(1, length + 1):
        fields = {
            "chain_id": chain_id,
            "chain_seq": seq,
            "run_id": run_id,
            "kind": "test.event",
            "payload": {"n": seq, "nested": {"b": 1.5, "a": "é"}},
            "created_at": start + timedelta(seconds=seq),
            "prev_hash": prev,
        }
        digest = ledger.event_hash(**fields)  # type: ignore[arg-type]
        events.append(LedgerEvent(seq=seq, hash=digest, **fields))  # type: ignore[arg-type]
        prev = digest
    return events


def test_intact_chain_verifies() -> None:
    events = _chain(4)
    check = ledger.verify(events)
    assert check.valid and check.length == 4 and check.head_hash == events[-1].hash


def test_empty_chain_verifies() -> None:
    assert ledger.verify([]).valid


def test_changed_payload_is_detected_at_that_event() -> None:
    events = _chain(4)
    events[1] = replace(events[1], payload={"n": 999})
    check = ledger.verify(events)
    assert not check.valid and check.broken_at == 2
    assert check.reason == "stored hash does not match the event's content"


def test_rewritten_event_with_a_fresh_hash_breaks_the_next_link() -> None:
    events = _chain(4)
    forged = replace(events[1], payload={"n": 999})
    forged = replace(
        forged,
        hash=ledger.event_hash(
            chain_id=forged.chain_id,
            chain_seq=forged.chain_seq,
            run_id=forged.run_id,
            kind=forged.kind,
            payload=forged.payload,
            created_at=forged.created_at,
            prev_hash=forged.prev_hash,
        ),
    )
    events[1] = forged
    check = ledger.verify(events)
    assert not check.valid and check.broken_at == 3
    assert check.reason == "prev_hash does not match the previous event"


def test_removed_event_is_detected() -> None:
    events = _chain(4)
    del events[2]
    check = ledger.verify(events)
    assert not check.valid and check.broken_at == 3


def test_hash_ignores_payload_key_order() -> None:
    base = {
        "chain_id": "c",
        "chain_seq": 1,
        "run_id": None,
        "kind": "k",
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "prev_hash": GENESIS_HASH,
    }
    one = ledger.event_hash(payload={"a": 1, "b": 2}, **base)  # type: ignore[arg-type]
    two = ledger.event_hash(payload={"b": 2, "a": 1}, **base)  # type: ignore[arg-type]
    assert one == two
