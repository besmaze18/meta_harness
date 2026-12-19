"""Runs compiled workflows: start, decide, and recover after a restart.

One orchestrator process per instance in v1. Each run is one checkpoint thread
keyed by its run id; a run is driven by at most one task at a time.
"""

import asyncio
import logging
from collections.abc import Iterable, Mapping
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command

from meta_harness_contract import JobPort

from .compiler import compile_workflow
from .definition import Project, Workflow
from .ports import AgentPort, RunRecorder
from .state import Decision, RunState, RunStatus

logger = logging.getLogger(__name__)

SETTLE_SECONDS = 2.0


class RunBusyError(Exception):
    """The run is being worked on right now."""


class NoPendingApprovalError(Exception):
    """The run is not waiting for a decision."""


class StaleApprovalError(Exception):
    """The decision names an approval that is no longer the pending one."""


class Orchestrator:
    def __init__(
        self,
        workflow: Workflow,
        recorder: RunRecorder,
        checkpointer: BaseCheckpointSaver[Any],
        jobs: JobPort | None = None,
        projects: Mapping[str, Project] | None = None,
        agents: AgentPort | None = None,
    ) -> None:
        self.workflow = workflow  # the default; a call may name another
        self.projects = dict(projects or {})
        self._recorder = recorder
        self._checkpointer = checkpointer
        self._jobs = jobs
        self._agents = agents
        self._graphs: dict[str, Any] = {}  # compiled graphs by definition digest
        self._run_graph: dict[str, Any] = {}  # the graph each known run follows
        self._graph = self._compiled(workflow)
        self._busy: set[str] = set()
        self._tasks: set[asyncio.Task[None]] = set()
        self._driving: dict[str, asyncio.Task[None]] = {}

    def _compiled(self, workflow: Workflow) -> Any:
        key = workflow.digest or f"name:{workflow.name}"
        if key not in self._graphs:
            self._graphs[key] = compile_workflow(
                workflow,
                self._recorder,
                self._checkpointer,
                self._jobs,
                self.projects,
                self._agents,
            )
        return self._graphs[key]

    def _for(self, run_id: str, workflow: Workflow | None = None) -> Any:
        """The graph a run follows. A run keeps the definition it started on."""
        if workflow is not None:
            self._run_graph[run_id] = self._compiled(workflow)
        return self._run_graph.get(run_id, self._graph)

    @staticmethod
    def _config(run_id: str) -> Any:
        return {"configurable": {"thread_id": run_id}}

    async def start(
        self,
        run_id: str,
        ticket: dict[str, Any],
        *,
        project: str = "",
        tracker_key: str = "",
        workflow: Workflow | None = None,
    ) -> None:
        """Begin a run in the background. Returns once it is scheduled."""
        self._claim(run_id)
        self._for(run_id, workflow)
        state = RunState(run_id=run_id, ticket=ticket, project=project, tracker_key=tracker_key)
        self._spawn(run_id, state)

    async def pending_approval(
        self, run_id: str, workflow: Workflow | None = None
    ) -> dict[str, Any] | None:
        """The review packet the run is paused on, if it is paused."""
        await self._settle(run_id)
        if run_id in self._busy:
            return None
        snapshot = await self._for(run_id, workflow).aget_state(self._config(run_id))
        return snapshot.interrupts[0].value if snapshot.interrupts else None

    async def _settle(self, run_id: str) -> None:
        """Give a run that is just reaching its pause a moment to get there.

        The approval node marks the run as awaiting a decision an instant before
        the graph actually pauses; a caller that saw that status must not be told
        "not waiting". A run busy with real work is not waited for.
        """
        task = self._driving.get(run_id)
        if task is not None:
            await asyncio.wait({task}, timeout=SETTLE_SECONDS)

    async def decide(
        self, run_id: str, decision: Decision, workflow: Workflow | None = None
    ) -> None:
        """Resume a paused run with a decision. Returns once it is scheduled."""
        await self._settle(run_id)
        self._claim(run_id)
        try:
            snapshot = await self._for(run_id, workflow).aget_state(self._config(run_id))
            if not snapshot.interrupts:
                raise NoPendingApprovalError(run_id)
            pending = snapshot.interrupts[0].value["approval_id"]
            if decision.approval_id != pending:
                raise StaleApprovalError(f"pending approval is {pending}")
        except BaseException:
            self._busy.discard(run_id)
            raise
        self._spawn(run_id, Command(resume=decision.model_dump(mode="json")))

    async def recover(self, run_ids: Iterable[str | tuple[str, Workflow]]) -> list[str]:
        """Continue runs that were mid-flight when the process stopped.

        A run paused on an approval needs nothing: its checkpoint waits for the
        decision. A run with unfinished nodes continues from its last checkpoint.
        """
        resumed: list[str] = []
        for entry in run_ids:
            run_id, workflow = (entry, None) if isinstance(entry, str) else entry
            if run_id in self._busy:
                continue
            snapshot = await self._for(run_id, workflow).aget_state(self._config(run_id))
            if snapshot.interrupts or not snapshot.next:
                continue
            self._claim(run_id)
            await self._recorder.set_status(
                run_id,
                RunStatus.RUNNING,
                stage=None,
                key=f"recover:{self._checkpoint_id(snapshot)}",
            )
            self._spawn(run_id, None)
            resumed.append(run_id)
        return resumed

    async def wait_idle(self) -> None:
        """Wait until no run is being driven (paused or finished)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def close(self) -> None:
        """Stop driving runs. Their checkpoints stay; `recover` continues them."""
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def _claim(self, run_id: str) -> None:
        if run_id in self._busy:
            raise RunBusyError(run_id)
        self._busy.add(run_id)

    def _spawn(self, run_id: str, graph_input: RunState | Command[Any] | None) -> None:
        task = asyncio.create_task(self._drive(run_id, graph_input), name=f"run:{run_id}")
        self._tasks.add(task)
        self._driving[run_id] = task
        task.add_done_callback(self._tasks.discard)

    async def _drive(self, run_id: str, graph_input: RunState | Command[Any] | None) -> None:
        try:
            # durability="sync": each checkpoint is written before the next node runs.
            graph = self._for(run_id)
            await graph.ainvoke(graph_input, self._config(run_id), durability="sync")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("run %s stopped on an orchestrator error", run_id)
            await self._record_error(run_id)
        finally:
            self._busy.discard(run_id)
            self._driving.pop(run_id, None)

    @staticmethod
    def _checkpoint_id(snapshot: Any) -> str:
        return snapshot.config.get("configurable", {}).get("checkpoint_id", "none")

    async def _record_error(self, run_id: str) -> None:
        try:
            snapshot = await self._for(run_id).aget_state(self._config(run_id))
            key = f"error:{self._checkpoint_id(snapshot)}"
            await self._recorder.set_status(run_id, RunStatus.ERROR, stage=None, key=key)
        except Exception:
            logger.exception("could not record the error on run %s", run_id)
