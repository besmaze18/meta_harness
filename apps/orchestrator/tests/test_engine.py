"""T03 on the in-memory checkpointer: the lane, the four decisions, and recovery."""

from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from meta_harness_orchestrator import (
    Decision,
    DecisionKind,
    NoPendingApprovalError,
    Orchestrator,
    StaleApprovalError,
    load_workflow,
)
from meta_harness_orchestrator.testing import FakeRecorder

FEATURE = Path(__file__).resolve().parents[3] / "factory" / "workflows" / "feature.yaml"
RUN = "run-1"


def _engine(recorder: FakeRecorder, saver: Any = None) -> Orchestrator:
    return Orchestrator(load_workflow(FEATURE), recorder, saver or InMemorySaver())


async def _decide(
    engine: Orchestrator, kind: DecisionKind, comment: str = "", run_id: str = RUN
) -> dict[str, Any]:
    """Decide the pending approval, wait for the run to pause or end, return the packet."""
    packet = await engine.pending_approval(run_id)
    assert packet is not None
    decision = Decision(
        approval_id=packet["approval_id"], decision=kind, actor="approver", comment=comment
    )
    await engine.decide(run_id, decision)
    await engine.wait_idle()
    return packet


async def _started(recorder: FakeRecorder, ticket: dict[str, Any] | None = None) -> Orchestrator:
    engine = _engine(recorder)
    await engine.start(RUN, ticket or {})
    await engine.wait_idle()
    return engine


async def test_run_pauses_at_intent_approval_then_reaches_deploy_on_approve() -> None:
    recorder = FakeRecorder()
    engine = await _started(recorder)

    assert recorder.status(RUN) == "awaiting_approval"
    packet = await engine.pending_approval(RUN)
    assert packet is not None
    assert packet["approval_id"] == "intent:1" and packet["stage"] == "intent"
    assert packet["gate"] == {"gate": "G1", "passed": True, "evidence_uri": None}
    assert recorder.stages_started(RUN) == [("intake", 1), ("intent", 1)]

    await _decide(engine, DecisionKind.APPROVE)  # intent
    # R1: spec needs no approval, so the run goes on to the pull-request approval.
    assert (await engine.pending_approval(RUN) or {})["approval_id"] == "review:1"
    await _decide(engine, DecisionKind.APPROVE)  # review
    assert (await engine.pending_approval(RUN) or {})["approval_id"] == "deploy:1"
    assert recorder.stages_started(RUN)[-1] == ("deploy", 1)
    await _decide(engine, DecisionKind.APPROVE)  # deploy

    assert recorder.status(RUN) == "completed" and RUN in recorder.final
    assert [s for s, _ in recorder.stages_started(RUN)] == [
        "intake", "intent", "spec", "build", "review", "test", "deploy",
    ]  # fmt: skip
    assert await engine.pending_approval(RUN) is None


async def test_an_r2_ticket_also_pauses_for_spec_approval() -> None:
    recorder = FakeRecorder()
    engine = await _started(recorder, {"risk_class": "R2"})
    assert recorder.risk[RUN] == "R2"
    await _decide(engine, DecisionKind.APPROVE)
    assert (await engine.pending_approval(RUN) or {})["approval_id"] == "spec:1"


async def test_request_changes_reruns_the_same_stage_with_the_comment() -> None:
    recorder = FakeRecorder()
    engine = await _started(recorder)
    await _decide(engine, DecisionKind.REQUEST_CHANGES, "Name the user group.")

    assert recorder.stages_started(RUN) == [("intake", 1), ("intent", 1), ("intent", 2)]
    assert (await engine.pending_approval(RUN) or {})["approval_id"] == "intent:2"
    feedback = [
        p["feedback"] for _, k, p in recorder.events if k == "stage.started" and p["attempt"] == 2
    ]
    assert feedback == ["Name the user group."]
    assert recorder.status(RUN) == "awaiting_approval"


async def test_send_upstream_returns_to_the_previous_stage() -> None:
    recorder = FakeRecorder()
    engine = await _started(recorder)
    await _decide(engine, DecisionKind.APPROVE)  # intent
    await _decide(engine, DecisionKind.SEND_UPSTREAM, "The build misses the spec.")  # review

    started = recorder.stages_started(RUN)
    assert started[-3:] == [("review", 1), ("build", 2), ("review", 2)]
    assert (await engine.pending_approval(RUN) or {})["approval_id"] == "review:2"


async def test_reject_ends_the_run() -> None:
    recorder = FakeRecorder()
    engine = await _started(recorder)
    await _decide(engine, DecisionKind.REJECT, "Out of scope.")

    assert recorder.status(RUN) == "rejected" and RUN in recorder.final
    assert recorder.stages_started(RUN) == [("intake", 1), ("intent", 1)]
    assert await engine.pending_approval(RUN) is None
    with pytest.raises(NoPendingApprovalError):
        await engine.decide(
            RUN, Decision(approval_id="intent:1", decision=DecisionKind.APPROVE, actor="a")
        )


async def test_every_decision_is_ledgered_with_actor_and_comment() -> None:
    recorder = FakeRecorder()
    engine = await _started(recorder)
    await _decide(engine, DecisionKind.REQUEST_CHANGES, "Tighter.")
    await _decide(engine, DecisionKind.APPROVE)
    decided = [p for _, k, p in recorder.events if k == "approval.decided"]
    assert [(d["approval_id"], d["decision"], d["actor"], d["comment"]) for d in decided] == [
        ("intent:1", "request_changes", "approver", "Tighter."),
        ("intent:2", "approve", "approver", ""),
    ]
    assert recorder.kinds(RUN)[:2] == ["workflow.started", "stage.started"]


async def test_a_decision_for_an_approval_that_is_no_longer_pending_is_refused() -> None:
    recorder = FakeRecorder()
    engine = await _started(recorder)
    await _decide(engine, DecisionKind.REQUEST_CHANGES, "Again.")
    stale = Decision(approval_id="intent:1", decision=DecisionKind.APPROVE, actor="a")
    with pytest.raises(StaleApprovalError):
        await engine.decide(RUN, stale)
    assert (await engine.pending_approval(RUN) or {})["approval_id"] == "intent:2"


def test_a_decision_other_than_approve_needs_a_comment() -> None:
    with pytest.raises(ValueError, match="comment is required"):
        Decision(approval_id="x:1", decision=DecisionKind.REJECT, actor="a")


async def test_a_paused_run_resumes_in_a_new_process() -> None:
    """Kill the orchestrator while a run waits for approval; a new one carries on."""
    recorder, saver = FakeRecorder(), InMemorySaver()
    first = _engine(recorder, saver)
    await first.start(RUN, {})
    await first.wait_idle()
    await first.close()
    events_before = list(recorder.events)

    second = _engine(recorder, saver)
    assert await second.recover([RUN]) == []  # paused runs need no recovery
    assert (await second.pending_approval(RUN) or {})["approval_id"] == "intent:1"
    await _decide(second, DecisionKind.APPROVE)

    assert recorder.events[: len(events_before)] == events_before  # nothing repeated
    assert recorder.kinds(RUN).count("approval.requested") == 2  # intent, then review
    assert (await second.pending_approval(RUN) or {})["approval_id"] == "review:1"


async def test_a_run_that_died_mid_stage_is_recovered_without_repeating_events() -> None:
    recorder, saver = FakeRecorder(), InMemorySaver()
    recorder.fail_on_kind = "gate.result"  # the first gate write fails, as in a crash
    first = _engine(recorder, saver)
    await first.start(RUN, {})
    await first.wait_idle()
    assert recorder.status(RUN) == "error"
    assert await first.pending_approval(RUN) is None

    second = _engine(recorder, saver)
    assert await second.recover([RUN]) == [RUN]
    await second.wait_idle()

    assert (await second.pending_approval(RUN) or {})["approval_id"] == "intent:1"
    assert recorder.stages_started(RUN) == [("intake", 1), ("intent", 1)]
    assert recorder.kinds(RUN).count("workflow.started") == 1
    assert recorder.kinds(RUN).count("gate.result") == 2


async def test_two_runs_do_not_share_state() -> None:
    recorder = FakeRecorder()
    engine = _engine(recorder)
    await engine.start("a", {})
    await engine.start("b", {"risk_class": "R2"})
    await engine.wait_idle()
    await _decide(engine, DecisionKind.REJECT, "No.", run_id="a")
    assert recorder.status("a") == "rejected"
    assert recorder.status("b") == "awaiting_approval"
    assert recorder.risk == {"a": "R1", "b": "R2"}
