"""Typed run state. Edges read this and nothing else (invariant 1)."""

from enum import StrEnum
from typing import Any, NotRequired, TypedDict

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RunStatus(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    REJECTED = "rejected"
    FAILED = "failed"  # a gate failed and the lane has no way forward
    ERROR = "error"  # the orchestrator itself failed; needs a person


class DecisionKind(StrEnum):
    APPROVE = "approve"
    REQUEST_CHANGES = "request_changes"
    SEND_UPSTREAM = "send_upstream"
    REJECT = "reject"


class Decision(BaseModel):
    """A recorded human decision on one approval (FR-04)."""

    model_config = ConfigDict(extra="forbid")
    approval_id: str = Field(min_length=1, max_length=200)
    decision: DecisionKind
    actor: str = Field(min_length=1, max_length=200)
    comment: str = Field(default="", max_length=5000)

    @model_validator(mode="after")
    def _comment_unless_approving(self) -> "Decision":
        if self.decision is not DecisionKind.APPROVE and not self.comment.strip():
            raise ValueError("a comment is required unless the decision is approve")
        return self


class GateResult(TypedDict):
    gate: str | None
    passed: bool
    evidence_uri: str | None
    # Set when the stage's job broke without doing the work; the stage runs again.
    retryable: NotRequired[bool]


class DecisionRecord(TypedDict):
    approval_id: str
    decision: str
    actor: str
    comment: str


class RunState(TypedDict):
    run_id: str
    ticket: dict[str, Any]
    project: NotRequired[str]
    tracker_key: NotRequired[str]
    risk_class: NotRequired[str | None]
    stage: NotRequired[str]
    attempts: NotRequired[dict[str, int]]
    artefacts: NotRequired[dict[str, dict[str, Any]]]
    gate: NotRequired[GateResult | None]
    decision: NotRequired[DecisionRecord | None]
    feedback: NotRequired[str | None]


def approval_id(stage_id: str, attempt: int) -> str:
    return f"{stage_id}:{attempt}"
