"""Compile a workflow definition into a LangGraph state graph.

Each stage becomes a work node, a gate node and, where the definition asks for
one, an approval node. In this slice the work and gate nodes are placeholders
of the right kind: they produce typed output and ledger what they did, and do
no real work yet. The exception is a stage assigned to a harness: its work is
a sandbox job, started or attached to by idempotency key (invariant 11).
"""

import hashlib
import json
import re
from collections.abc import Awaitable, Mapping
from functools import partial
from typing import Any, Protocol

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt

from meta_harness_contract import (
    Executor,
    ExecutorKind,
    ExecutorRequest,
    ExecutorResponse,
    InputFile,
    JobPort,
    JobStatus,
    Permissions,
    Repo,
    idempotency_key,
)

from . import routing
from .definition import NodeKind, Project, Stage, Workflow
from .ports import AgentContext, AgentPort, AgentSpec, RunRecorder
from .state import Decision, GateResult, RunState, RunStatus, approval_id


class Node(Protocol):
    def __call__(self, state: RunState) -> Awaitable[dict[str, Any]]: ...


RISK_CLASSES = ("R1", "R2", "R3")
DEFAULT_RISK_CLASS = "R1"
MAX_JOB_ATTEMPTS = 3  # attempts at a stage whose job keeps breaking


def _attempt(state: RunState, stage: Stage) -> int:
    return state.get("attempts", {}).get(stage.id, 0)


def _begin(workflow: Workflow, recorder: RunRecorder) -> Node:
    async def begin(state: RunState) -> dict[str, Any]:
        run_id = state["run_id"]
        await recorder.record(
            run_id,
            "workflow.started",
            {"workflow": workflow.name, "definition_digest": workflow.digest},
            key="workflow.started",
        )
        await recorder.set_status(run_id, RunStatus.RUNNING, stage=None, key="begin")
        return {"attempts": {}, "artefacts": {}}

    return begin


def _branch(state: RunState) -> str:
    ticket = re.sub(r"[^a-z0-9]+", "-", state.get("tracker_key", "").lower()).strip("-")
    return f"run/{ticket or 'ticket'}-{state['run_id'][:8]}"


def _job_request(
    stage: Stage,
    state: RunState,
    attempt: int,
    project: Project,
    executor: Executor,
    handoff: list[InputFile],
) -> ExecutorRequest:
    inputs = list(handoff)
    if executor.harness == "stub" and project.stub_script is not None:
        inputs.append(InputFile(name="stub_script.json", content=json.dumps(project.stub_script)))
    return ExecutorRequest(
        run_id=state["run_id"],
        stage=stage.id,
        attempt=attempt,
        agent=stage.id,
        idempotency_key=idempotency_key(state["run_id"], stage.id, attempt),
        executor=executor,
        repo=Repo(url=project.repo.url, base_ref=project.repo.base_ref, branch=_branch(state)),
        inputs=inputs,
        checks=project.checks,
        permissions=Permissions(protected_paths=project.protected_paths),
    )


async def _run_job(
    stage: Stage,
    state: RunState,
    attempt: int,
    recorder: RunRecorder,
    jobs: JobPort,
    projects: Mapping[str, Project],
    executor: Executor,
    handoff: list[InputFile],
) -> ExecutorResponse:
    """Start the stage's job, or attach to it if this node ran before, and wait.

    A restarted orchestrator arrives here with the same attempt and so the same
    key: it finds the job already there and starts no second sandbox.
    """
    run_id = state["run_id"]
    project = projects.get(state.get("project", ""))
    if project is None:
        raise ValueError(f"run {run_id} names no known project: {state.get('project')!r}")
    request = _job_request(stage, state, attempt, project, executor, handoff)
    key = f"{stage.id}:{attempt}"
    await recorder.record(
        run_id,
        "job.submitted",
        {
            "stage": stage.id,
            "attempt": attempt,
            "idempotency_key": request.idempotency_key,
            "executor": request.executor.model_dump(mode="json"),
            "branch": request.repo.branch,
        },
        key=f"{key}:job.submitted",
    )
    response = await jobs.run(request)
    await recorder.record(
        run_id,
        "job.completed",
        {"stage": stage.id, "attempt": attempt, **response.model_dump(mode="json")},
        key=f"{key}:job.completed",
    )
    for effect in response.side_effects:
        await recorder.record(
            run_id,
            "side_effect.sent",
            {"stage": stage.id, **effect.model_dump(mode="json")},
            key=f"side_effect:{effect.key}",
        )
    return response


def _context(state: RunState) -> AgentContext:
    """What earlier stages produced, in the order they ran, plus any feedback."""
    earlier = [
        (stage_id, artefact["output"])
        for stage_id, artefact in state.get("artefacts", {}).items()
        if isinstance(artefact.get("output"), str)
    ]
    return AgentContext(
        tracker_key=state.get("tracker_key", ""),
        project=state.get("project", ""),
        ticket=state["ticket"],
        earlier=earlier,
        feedback=state.get("feedback"),
    )


def _same_model(assigned: str, answered: str) -> bool:
    """Providers often answer with a dated name for the model that was asked for."""
    return answered.startswith(assigned) or assigned.startswith(answered)


def _handoff(spec: AgentSpec, context: AgentContext) -> list[InputFile]:
    """An agent's kit and context as files for a harness."""
    files = [InputFile(name="instructions.md", content=spec.instructions or spec.role)]
    files += [
        InputFile(name=f"skill-{re.sub(r'[^A-Za-z0-9._-]+', '-', s.name)}.md", content=s.content)
        for s in spec.skills
    ]
    files.append(InputFile(name="context.json", content=context.model_dump_json(indent=1)))
    return files


async def _run_agent(
    stage: Stage,
    state: RunState,
    attempt: int,
    recorder: RunRecorder,
    agents: AgentPort,
    spec: AgentSpec,
) -> dict[str, Any]:
    """One attempt on the agent's model. Returns what the stage adds to its artefact."""
    run_id = state["run_id"]
    key = f"{stage.id}:{attempt}"
    output = await agents.complete(
        run_id=run_id, stage=stage.id, attempt=attempt, spec=spec, context=_context(state)
    )
    # Invariant 14: record the model that answered, and fail the stage if it
    # is not the one assigned.
    matches = _same_model(output.assigned_model, output.answered_model)
    await recorder.record(
        run_id,
        "model.call",
        {
            "stage": stage.id,
            "attempt": attempt,
            "agent": spec.name,
            "provider": output.provider,
            "key_scope": output.key_scope,
            "assigned_model": output.assigned_model,
            "answered_model": output.answered_model,
            "model_matches": matches,
            "usage": output.usage,
            "latency_ms": output.latency_ms,
            "output_sha256": hashlib.sha256(output.text.encode()).hexdigest(),
            "output_chars": len(output.text),
            "error": output.error,
        },
        key=f"{key}:model.call",
    )
    result: dict[str, Any] = {
        "output": output.text,
        "model": output.answered_model,
        "model_matches": matches,
    }
    if output.error is not None:
        result["error"] = output.error
    return result


def _work(
    stage: Stage,
    recorder: RunRecorder,
    jobs: JobPort | None,
    projects: Mapping[str, Project],
    agents: AgentPort | None,
) -> Node:
    async def work(state: RunState) -> dict[str, Any]:
        run_id = state["run_id"]
        attempt = _attempt(state, stage) + 1
        key = f"{stage.id}:{attempt}"
        await recorder.set_status(run_id, RunStatus.RUNNING, stage=stage.id, key=f"{key}:running")
        await recorder.record(
            run_id,
            "stage.started",
            {
                "stage": stage.id,
                "kind": stage.kind,
                "attempt": attempt,
                "feedback": state.get("feedback"),
            },
            key=f"{key}:started",
        )
        artefact: dict[str, Any] = {"kind": stage.kind, "attempt": attempt}
        spec = None
        if stage.agent is not None and agents is not None:
            spec = await agents.resolve(stage.agent)
            if spec is None:
                raise ValueError(f"stage {stage.id} names no known agent: {stage.agent!r}")
            artefact["agent"] = spec.name
        executor = stage.executor
        handoff: list[InputFile] = []
        if spec is not None and spec.executor == "harness":
            executor = Executor(kind=ExecutorKind.HARNESS, harness=spec.harness)
            handoff = _handoff(spec, _context(state))
        if executor is not None and executor.kind is ExecutorKind.HARNESS and jobs is not None:
            response = await _run_job(
                stage, state, attempt, recorder, jobs, projects, executor, handoff
            )
            artefact["job"] = response.model_dump(
                mode="json",
                include={"status", "reason", "branch", "commit_sha", "diff_stats", "evidence_uri"},
            )
        elif spec is not None and agents is not None and spec.model is not None:
            artefact |= await _run_agent(stage, state, attempt, recorder, agents, spec)
        else:
            artefact["placeholder"] = True
            if spec is not None:
                artefact["note"] = "the agent has no model assigned yet"
        update: dict[str, Any] = {
            "stage": stage.id,
            "attempts": {**state.get("attempts", {}), stage.id: attempt},
            "artefacts": {**state.get("artefacts", {}), stage.id: artefact},
            "gate": None,
            "decision": None,
            "feedback": None,
        }
        if stage.kind is NodeKind.RULE and "risk_class" not in state:
            # Placeholder intake rule: take a valid class from the ticket, else the default.
            claimed = state["ticket"].get("risk_class")
            risk_class = claimed if claimed in RISK_CLASSES else DEFAULT_RISK_CLASS
            await recorder.set_risk_class(run_id, risk_class, key=f"{key}:risk_class")
            update["risk_class"] = risk_class
        await recorder.record(
            run_id,
            "stage.completed",
            {"stage": stage.id, "attempt": attempt},
            key=f"{key}:completed",
        )
        return update

    return work


def _gate(stage: Stage, recorder: RunRecorder) -> Node:
    async def gate(state: RunState) -> dict[str, Any]:
        attempt = _attempt(state, stage)
        artefact = state.get("artefacts", {}).get(stage.id, {})
        job = artefact.get("job")
        if "output" in artefact:
            # The agent's document must exist and come from the assigned model.
            passed = bool(str(artefact["output"]).strip()) and artefact.get("model_matches", True)
            result = GateResult(gate=stage.gate, passed=passed, evidence_uri=None)
        elif job is None:
            # Placeholder: a stage with no job passes. Real gates arrive in T05.
            result = GateResult(gate=stage.gate, passed=True, evidence_uri=None)
        else:
            # The runner ran the checks; its status and evidence decide the gate.
            result = GateResult(
                gate=stage.gate,
                passed=job["status"] == JobStatus.PASSED,
                evidence_uri=job["evidence_uri"],
            )
            if job["status"] == JobStatus.ERROR and attempt < MAX_JOB_ATTEMPTS:
                result["retryable"] = True
        await recorder.record(
            state["run_id"],
            "gate.result",
            {"stage": stage.id, "attempt": attempt, **result},
            key=f"{stage.id}:{attempt}:gate",
        )
        return {"gate": result}

    return gate


def _approval(stage: Stage, recorder: RunRecorder) -> Node:
    async def approval(state: RunState) -> dict[str, Any]:
        """Pause for a person. On resume the node runs again from the top, so
        everything before `interrupt` is idempotent by key."""
        run_id = state["run_id"]
        attempt = _attempt(state, stage)
        this_approval = approval_id(stage.id, attempt)
        packet: dict[str, Any] = {
            "approval_id": this_approval,
            "run_id": run_id,
            "stage": stage.id,
            "attempt": attempt,
            "risk_class": state.get("risk_class"),
            "gate": state.get("gate"),
            "artefact": state.get("artefacts", {}).get(stage.id),
            "summary": f"{stage.name or stage.id}, attempt {attempt}, is ready for a decision.",
            "cost_so_far": None,
        }
        await recorder.record(
            run_id, "approval.requested", packet, key=f"{this_approval}:requested"
        )
        await recorder.set_status(
            run_id, RunStatus.AWAITING_APPROVAL, stage=stage.id, key=f"{this_approval}:awaiting"
        )
        # Never auto-approves: the graph stays here until a decision is recorded.
        decision = Decision.model_validate(interrupt(packet))
        if decision.approval_id != this_approval:
            raise ValueError(f"decision is for {decision.approval_id}, not {this_approval}")
        record = decision.model_dump(mode="json")
        await recorder.record(
            run_id,
            "approval.decided",
            {"stage": stage.id, **record},
            key=f"{this_approval}:decided",
        )
        await recorder.set_status(
            run_id, RunStatus.RUNNING, stage=stage.id, key=f"{this_approval}:resumed"
        )
        return {"decision": record, "feedback": decision.comment or None}

    return approval


def _finish(status: RunStatus, recorder: RunRecorder) -> Node:
    async def finish(state: RunState) -> dict[str, Any]:
        await recorder.set_status(
            state["run_id"], status, stage=state.get("stage"), key=f"finish:{status}", final=True
        )
        return {}

    return finish


def compile_workflow(
    workflow: Workflow,
    recorder: RunRecorder,
    checkpointer: BaseCheckpointSaver[Any],
    jobs: JobPort | None = None,
    projects: Mapping[str, Project] | None = None,
    agents: AgentPort | None = None,
) -> CompiledStateGraph[RunState, None, RunState, RunState]:
    graph = StateGraph(RunState)
    graph.add_node("begin", _begin(workflow, recorder))
    graph.add_edge(START, "begin")
    graph.add_edge("begin", workflow.stages[0].id)

    for stage in workflow.stages:
        graph.add_node(stage.id, _work(stage, recorder, jobs, projects or {}, agents))
        graph.add_node(routing.gate_node(stage), _gate(stage, recorder))
        graph.add_edge(stage.id, routing.gate_node(stage))
        graph.add_conditional_edges(
            routing.gate_node(stage),
            partial(routing.after_gate, workflow, stage),
            routing.gate_targets(workflow, stage),
        )
        if stage.approval is not None:
            graph.add_node(routing.approval_node(stage), _approval(stage, recorder))
            graph.add_conditional_edges(
                routing.approval_node(stage),
                partial(routing.after_approval, workflow, stage),
                routing.approval_targets(workflow, stage),
            )

    for node, status in (
        (routing.COMPLETED, RunStatus.COMPLETED),
        (routing.REJECTED, RunStatus.REJECTED),
        (routing.FAILED, RunStatus.FAILED),
    ):
        graph.add_node(node, _finish(status, recorder))
        graph.add_edge(node, END)

    return graph.compile(checkpointer=checkpointer, name=workflow.name)
