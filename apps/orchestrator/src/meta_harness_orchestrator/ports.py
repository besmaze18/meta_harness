"""Ports the orchestrator needs from the control plane (invariant 3)."""

from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from .state import RunStatus


class RunRecorder(Protocol):
    """Writes run records and ledger events.

    Every method is idempotent on `key`: a node that runs twice after a restart
    records once (invariant 6).
    """

    async def record(self, run_id: str, kind: str, payload: dict[str, Any], *, key: str) -> None:
        """Append one ledger event to the run's chain."""
        ...

    async def set_status(
        self, run_id: str, status: RunStatus, *, stage: str | None, key: str, final: bool = False
    ) -> None:
        """Update the run's status and current stage, and ledger the change.

        `final` ends the run: its ledger chain is sealed and anchored.
        """
        ...

    async def set_risk_class(self, run_id: str, risk_class: str, *, key: str) -> None:
        """Store the computed risk class on the run, and ledger it."""
        ...


class SkillText(BaseModel):
    name: str
    content: str


class AgentSpec(BaseModel):
    """An agent as the catalogue defines it: who it is, what it knows, and the
    executor and model assigned to it (invariant 4)."""

    name: str
    title: str
    role: str = ""
    instructions: str = ""
    executor: Literal["model", "harness"] = "model"
    harness: str | None = None
    model: str | None = None  # the catalogue name of the assigned model
    skills: list[SkillText] = Field(default_factory=lambda: [])


class AgentContext(BaseModel):
    """What an agent attempt is given. Handoffs are documents, not chat history."""

    tracker_key: str = ""
    project: str = ""
    ticket: dict[str, Any] = Field(default_factory=lambda: {})
    earlier: list[tuple[str, str]] = Field(default_factory=lambda: [])  # (stage, output)
    feedback: str | None = None


class AgentOutput(BaseModel):
    text: str
    assigned_model: str  # the model id the catalogue assigns
    answered_model: str  # the model id the provider says answered
    provider: str
    usage: dict[str, Any] = Field(default_factory=lambda: {})
    latency_ms: int = 0
    error: str | None = None  # why there is no answer, when there is none
    key_scope: str = "shared"  # whose key paid for the call; never the key itself


class AgentPort(Protocol):
    async def resolve(self, agent: str) -> AgentSpec | None:
        """The agent's current definition, or None if no such agent exists."""
        ...

    async def complete(
        self, *, run_id: str, stage: str, attempt: int, spec: AgentSpec, context: AgentContext
    ) -> AgentOutput:
        """Run one attempt on the agent's model. Idempotent on run, stage and
        attempt: a repeated call returns the stored output and calls no model."""
        ...
