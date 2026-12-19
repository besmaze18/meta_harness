"""Edge functions. Pure functions of typed state and the definition (FR-02).

No model output is read here: `gate` and `decision` enter state only after
validation in the node that produced them.
"""

from .definition import Stage, Workflow
from .state import DecisionKind, RunState

COMPLETED = "completed"
REJECTED = "rejected"
FAILED = "failed"


def gate_node(stage: Stage) -> str:
    return f"{stage.id}.gate"


def approval_node(stage: Stage) -> str:
    return f"{stage.id}.approval"


def _onward(workflow: Workflow, stage: Stage) -> str:
    following = workflow.next_stage(stage.id)
    return following.id if following else COMPLETED


def after_gate(workflow: Workflow, stage: Stage, state: RunState) -> str:
    gate = state.get("gate")
    if gate is not None and gate.get("retryable"):
        return stage.id  # the job broke; a new attempt is a new job
    if gate is None or not gate["passed"]:
        return FAILED  # the retry ladder replaces this in T05
    if stage.needs_approval(state.get("risk_class")):
        return approval_node(stage)
    return _onward(workflow, stage)


def after_approval(workflow: Workflow, stage: Stage, state: RunState) -> str:
    decision = state.get("decision")
    if decision is None:
        raise ValueError(f"no decision in state after approval of {stage.id}")
    match DecisionKind(decision["decision"]):
        case DecisionKind.APPROVE:
            return _onward(workflow, stage)
        case DecisionKind.REQUEST_CHANGES:
            return stage.id
        case DecisionKind.SEND_UPSTREAM:
            return workflow.upstream_stage(stage.id).id
        case DecisionKind.REJECT:
            return REJECTED


def gate_targets(workflow: Workflow, stage: Stage) -> list[str]:
    targets = [FAILED, _onward(workflow, stage), stage.id]
    if stage.approval is not None:
        targets.append(approval_node(stage))
    return targets


def approval_targets(workflow: Workflow, stage: Stage) -> list[str]:
    return list(
        dict.fromkeys(
            [_onward(workflow, stage), stage.id, workflow.upstream_stage(stage.id).id, REJECTED]
        )
    )
