"""Pure tests of the hash chain; no database."""

from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from meta_harness_api import ledger
from meta_harness_api.ledger import GENESIS_HASH, ChainHead, EventContent, LedgerEvent


def _sealed(content: EventContent, seq: int) -> LedgerEvent:
    return LedgerEvent(**asdict(content), seq=seq, hash=content.digest())


def _chain(length: int) -> list[LedgerEvent]:
    run_id = uuid4()
    events: list[LedgerEvent] = []
    prev = GENESIS_HASH
    start = datetime(2026, 12, 17, tzinfo=UTC)
    for seq in range(1, length + 1):
        content = EventContent(
            chain_id=ledger.run_chain(run_id),
            chain_seq=seq,
            run_id=run_id,
            kind="test.event",
            payload={"n": seq, "nested": {"b": 1.5, "a": "é"}},
            created_at=start + timedelta(seconds=seq),
            prev_hash=prev,
        )
        events.append(_sealed(content, seq))
        prev = events[-1].hash
    return events


def _head(events: list[LedgerEvent]) -> ChainHead:
    return ChainHead(len(events), events[-1].hash)


def test_intact_chain_verifies() -> None:
    events = _chain(4)
    check = ledger.verify(events, _head(events))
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
    events[1] = replace(forged, hash=forged.digest())
    check = ledger.verify(events)
    assert not check.valid and check.broken_at == 3
    assert check.reason == "prev_hash does not match the previous event"


def test_removed_middle_event_is_detected() -> None:
    events = _chain(4)
    del events[2]
    check = ledger.verify(events)
    assert not check.valid and check.broken_at == 3


def test_removed_last_events_are_detected_against_the_recorded_head() -> None:
    events = _chain(4)
    head = _head(events)
    check = ledger.verify(events[:2], head)
    assert not check.valid and check.broken_at == 3
    assert check.reason == "the chain has 2 events but its recorded head says 4"
    # Without a recorded head the shortened chain looks whole, which is why one is kept.
    assert ledger.verify(events[:2]).valid


def test_a_whole_chain_rewritten_consistently_fails_against_its_anchor() -> None:
    original = _chain(3)
    rewritten = _chain(3)
    check = ledger.verify(rewritten, _head(original), recorded_by="its anchor")
    assert not check.valid and check.broken_at == 4
    assert check.reason == "the chain's last hash does not match its anchor"


def test_hash_ignores_payload_key_order() -> None:
    def content(payload: dict[str, int]) -> EventContent:
        return EventContent("c", 1, None, "k", payload, datetime(2026, 1, 1, tzinfo=UTC), "0")

    assert content({"a": 1, "b": 2}).digest() == content({"b": 2, "a": 1}).digest()
