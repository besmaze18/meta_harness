"""Workflow definitions: YAML in the factory repo, validated before compiling."""

import hashlib
import json
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from meta_harness_contract import Check, Executor, ExecutorKind

RESERVED_NODE_NAMES = {"begin", "completed", "rejected", "failed"}


class NodeKind(StrEnum):
    """Kinds a stage's work node can have (ARCHITECTURE section 4).

    Gates and approvals are separate nodes that the compiler adds per stage.
    """

    RULE = "rule"
    TOOL = "tool"
    AGENT = "agent"
    JUDGE = "judge"


class RiskApproval(BaseModel):
    """Approval needed only for the listed risk classes."""

    model_config = ConfigDict(extra="forbid")
    risk_classes: list[str] = Field(min_length=1)


class Stage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    name: str | None = None  # shown to people; the id when absent
    kind: NodeKind
    agent: str | None = None  # the catalogue agent that does this stage's work
    gate: str | None = None
    approval: Literal["always"] | RiskApproval | None = None
    # The workflow's default assignment for this stage's agent (invariant 4).
    executor: Executor | None = None

    @property
    def runs_as_job(self) -> bool:
        return self.executor is not None and self.executor.kind is ExecutorKind.HARNESS

    def needs_approval(self, risk_class: str | None) -> bool:
        if self.approval is None:
            return False
        if self.approval == "always":
            return True
        return risk_class in self.approval.risk_classes


class Workflow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    title: str | None = None
    description: str | None = None
    stages: list[Stage] = Field(min_length=1)
    digest: str = ""  # sha256 of the definition file, recorded on each run

    @model_validator(mode="after")
    def _unique_unreserved_ids(self) -> "Workflow":
        ids = [s.id for s in self.stages]
        if len(set(ids)) != len(ids):
            raise ValueError("stage ids must be unique")
        if clash := RESERVED_NODE_NAMES & set(ids):
            raise ValueError(f"stage ids are reserved: {sorted(clash)}")
        return self

    def stage(self, stage_id: str) -> Stage:
        return next(s for s in self.stages if s.id == stage_id)

    def next_stage(self, stage_id: str) -> Stage | None:
        index = [s.id for s in self.stages].index(stage_id)
        return self.stages[index + 1] if index + 1 < len(self.stages) else None

    def upstream_stage(self, stage_id: str) -> Stage:
        """Where "send upstream" goes: the previous stage, or the first stage itself."""
        index = [s.id for s in self.stages].index(stage_id)
        return self.stages[max(index - 1, 0)]


def workflow_digest(definition: dict[str, Any]) -> str:
    """A stable hash of a definition, whatever order its keys were written in."""
    canonical = json.dumps(definition, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def parse_workflow(definition: dict[str, Any]) -> Workflow:
    """Validate a definition held as data (for example a saved one) and stamp its digest."""
    workflow = Workflow.model_validate({k: v for k, v in definition.items() if k != "digest"})
    body = workflow.model_dump(mode="json", exclude={"digest"}, exclude_none=True)
    return workflow.model_copy(update={"digest": workflow_digest(body)})


def load_workflow(path: Path) -> Workflow:
    raw = path.read_bytes()
    workflow = Workflow.model_validate(yaml.safe_load(raw))
    return workflow.model_copy(update={"digest": hashlib.sha256(raw).hexdigest()})


class ProjectRepo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1)
    base_ref: str = "main"


class Project(BaseModel):
    """What the lane needs to know about one code repository."""

    model_config = ConfigDict(extra="forbid")
    repo: ProjectRepo
    checks: list[Check] = Field(default_factory=lambda: [])  # the Build gate's commands
    protected_paths: list[str] = Field(default_factory=lambda: [])
    # The stub harness's scripted edits, for trials and tests.
    stub_script: dict[str, Any] | None = None


def load_projects(path: Path) -> dict[str, Project]:
    raw: dict[str, Any] = yaml.safe_load(path.read_text()) or {}
    return {name: Project.model_validate(body) for name, body in raw.items()}
