"""FR-02: edges are pure functions of typed state and gate results."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from meta_harness_orchestrator import routing
from meta_harness_orchestrator.definition import Workflow, load_workflow
from meta_harness_orchestrator.state import DecisionRecord, GateResult, RunState

FEATURE = Path(__file__).resolve().parents[3] / "factory" / "workflows" / "feature.yaml"


@pytest.fixture
def workflow() -> Workflow:
    return load_workflow(FEATURE)


def _state(*, passed: bool = True, risk: str = "R1", decision: str | None = None) -> RunState:
    state = RunState(
        run_id="r",
        ticket={},
        risk_class=risk,
        gate=GateResult(gate="G", passed=passed, evidence_uri=None),
    )
    if decision:
        state["decision"] = DecisionRecord(
            approval_id="x:1", decision=decision, actor="a", comment="c"
        )
    return state


def test_the_feature_lane_has_the_seven_stages_of_the_spec(workflow: Workflow) -> None:
    assert [(s.id, s.kind, s.gate) for s in workflow.stages] == [
        ("intake", "rule", None),
        ("intent", "agent", "G1"),
        ("spec", "agent", "G3"),
        ("build", "agent", "G4"),
        ("review", "agent", "G5"),
        ("test", "tool", "G6"),
        ("deploy", "tool", "G7"),
    ]
    assert len(workflow.digest) == 64


def test_a_failed_gate_never_reaches_approval_or_the_next_stage(workflow: Workflow) -> None:
    for stage in workflow.stages:
        assert routing.after_gate(workflow, stage, _state(passed=False)) == "failed"


def test_a_missing_gate_result_counts_as_failed(workflow: Workflow) -> None:
    state = RunState(run_id="r", ticket={})
    assert routing.after_gate(workflow, workflow.stage("build"), state) == "failed"


@pytest.mark.parametrize(
    ("stage", "risk", "expected"),
    [
        ("intake", "R1", "intent"),
        ("intent", "R1", "intent.approval"),  # always
        ("spec", "R1", "build"),  # approval for R2 only
        ("spec", "R2", "spec.approval"),
        ("build", "R2", "review"),
        ("review", "R1", "review.approval"),
        ("test", "R1", "deploy"),
        ("deploy", "R1", "deploy.approval"),
    ],
)
def test_after_a_passed_gate(workflow: Workflow, stage: str, risk: str, expected: str) -> None:
    assert routing.after_gate(workflow, workflow.stage(stage), _state(risk=risk)) == expected


@pytest.mark.parametrize(
    ("stage", "decision", "expected"),
    [
        ("intent", "approve", "spec"),
        ("intent", "request_changes", "intent"),
        ("intent", "send_upstream", "intake"),
        ("intent", "reject", "rejected"),
        ("review", "send_upstream", "build"),
        ("deploy", "approve", "completed"),
        ("deploy", "send_upstream", "test"),
    ],
)
def test_after_an_approval_decision(
    workflow: Workflow, stage: str, decision: str, expected: str
) -> None:
    state = _state(decision=decision)
    assert routing.after_approval(workflow, workflow.stage(stage), state) == expected


def test_every_route_an_edge_can_return_is_a_declared_target(workflow: Workflow) -> None:
    for stage in workflow.stages:
        gate_routes = {
            routing.after_gate(workflow, stage, _state(passed=p, risk=r))
            for p in (True, False)
            for r in ("R1", "R2")
        }
        assert gate_routes <= set(routing.gate_targets(workflow, stage))
        if stage.approval is not None:
            routes = {
                routing.after_approval(workflow, stage, _state(decision=d))
                for d in ("approve", "request_changes", "send_upstream", "reject")
            }
            assert routes == set(routing.approval_targets(workflow, stage))


@pytest.mark.parametrize(
    "stages",
    [
        [],
        [{"id": "a", "kind": "rule"}, {"id": "a", "kind": "rule"}],
        [{"id": "completed", "kind": "rule"}],
        [{"id": "a", "kind": "wizard"}],
        [{"id": "a", "kind": "rule", "approval": "sometimes"}],
        [{"id": "a", "kind": "rule", "surprise": True}],
    ],
)
def test_an_invalid_definition_is_refused(stages: list[dict[str, object]]) -> None:
    with pytest.raises(ValidationError):
        Workflow.model_validate({"name": "x", "stages": stages})
