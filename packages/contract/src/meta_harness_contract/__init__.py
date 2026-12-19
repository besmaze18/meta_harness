"""The executor contract (ARCHITECTURE section 5).

Every agent node calls this one contract, whatever harness or model runs it.
The orchestrator builds an `ExecutorRequest`; the runner answers with an
`ExecutorResponse`. `JobPort` is how a graph node hands the work over.
"""

import hashlib
from enum import StrEnum
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


def idempotency_key(run_id: str, stage: str, attempt: int) -> str:
    """One key per run, stage and attempt. The same key always means the same job."""
    return hashlib.sha256(f"{run_id}\n{stage}\n{attempt}".encode()).hexdigest()


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExecutorKind(StrEnum):
    MODEL = "model"
    HARNESS = "harness"


class Executor(_Model):
    kind: ExecutorKind
    harness: str | None = None  # a registered adapter name, when kind is harness
    mode: Literal["headless", "acp"] = "headless"
    model: str | None = None  # the assigned model; None where the harness uses none


class Repo(_Model):
    url: str
    base_ref: str
    branch: str


class InputFile(_Model):
    """A file handed to the agent, read-only. Hold-out tests are never inputs."""

    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    content: str


class Check(_Model):
    """A command the runner executes after the harness exits. Its captured
    output is the gate's evidence (invariant 2)."""

    name: str = Field(min_length=1)
    command: list[str] = Field(min_length=1)


class Limits(_Model):
    iterations: int | None = None
    tokens: int | None = None
    wall_clock_s: int = Field(default=900, ge=1)
    cost: float | None = None


class Permissions(_Model):
    protected_paths: list[str] = Field(default_factory=lambda: [])
    egress: list[str] = Field(default_factory=lambda: [])


class ExecutorRequest(_Model):
    run_id: str
    stage: str
    attempt: int = Field(ge=1)
    agent: str
    idempotency_key: str
    executor: Executor
    repo: Repo
    inputs: list[InputFile] = Field(default_factory=lambda: [])
    checks: list[Check] = Field(default_factory=lambda: [])
    model_access: Literal["none", "harness_native", "gateway"] = "none"
    limits: Limits = Field(default_factory=Limits)
    permissions: Permissions = Field(default_factory=Permissions)


class JobStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"  # the work ran and did not meet its checks
    BUDGET_EXHAUSTED = "budget_exhausted"
    ERROR = "error"  # the job itself broke (for example the runner was lost)


class DiffStats(_Model):
    files: int = 0
    insertions: int = 0
    deletions: int = 0


class Usage(_Model):
    source: Literal["gateway", "harness_reported", "unknown"] = "unknown"
    tokens: int | None = None
    cost: float | None = None


class SideEffect(_Model):
    """A write to an outside system, recorded before it was sent (invariant 11)."""

    key: str
    kind: str
    target: str


class ExecutorResponse(_Model):
    status: JobStatus
    reason: str | None = None  # one line on why, when not passed
    branch: str | None = None
    commit_sha: str | None = None
    diff_stats: DiffStats | None = None
    evidence_uri: str | None = None
    transcript_uri: str | None = None
    usage: Usage = Field(default_factory=Usage)
    models_used: list[str] = Field(default_factory=lambda: [])
    side_effects: list[SideEffect] = Field(default_factory=lambda: [])


class CapabilityRecord(_Model):
    """What a harness adapter can do (ARCHITECTURE section 6). Assignments are
    validated against these records."""

    harness: str
    model_access: Literal["none", "harness_native", "gateway"]
    accepted_models: list[str]
    drive_modes: list[Literal["headless", "acp"]]
    kit_format: str


class JobPort(Protocol):
    """Sandbox work is a job (invariant 11): start it, or attach to the one
    already running under the request's idempotency key, and wait for its end."""

    async def run(self, request: ExecutorRequest) -> ExecutorResponse: ...
