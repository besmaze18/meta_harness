"""T04 in the graph: a harness stage is a job, attached to by key."""

import asyncio
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver

from meta_harness_contract import JobStatus
from meta_harness_orchestrator import (
    Decision,
    DecisionKind,
    Orchestrator,
    load_projects,
    load_workflow,
)
from meta_harness_orchestrator.testing import FakeJobs, FakeRecorder

FACTORY = Path(__file__).resolve().parents[3] / "factory"
RUN = "run-1"


def _engine(recorder: FakeRecorder, jobs: FakeJobs, saver: InMemorySaver) -> Orchestrator:
    return Orchestrator(
        load_workflow(FACTORY / "workflows" / "feature.yaml"),
        recorder,
        saver,
        jobs,
        load_projects(FACTORY / "projects.yaml"),
    )


async def _approve_intent(engine: Orchestrator) -> None:
    await engine.wait_idle()
    packet = await engine.pending_approval(RUN)
    assert packet is not None and packet["stage"] == "intent"
    await engine.decide(
        RUN,
        Decision(approval_id=packet["approval_id"], decision=DecisionKind.APPROVE, actor="a"),
    )


async def _to_build(recorder: FakeRecorder, jobs: FakeJobs, project: str = "demo") -> Orchestrator:
    engine = _engine(recorder, jobs, InMemorySaver())
    await engine.start(RUN, {}, project=project, tracker_key="DEMO-7")
    await _approve_intent(engine)
    await engine.wait_idle()
    return engine


async def test_build_runs_as_one_job_and_its_result_decides_the_gate() -> None:
    recorder, jobs = FakeRecorder(), FakeJobs()
    engine = await _to_build(recorder, jobs)

    (request,) = jobs.started
    assert (request.stage, request.attempt, request.executor.harness) == ("build", 1, "stub")
    assert request.repo.branch == "run/demo-7-run-1"
    assert [c.name for c in request.checks] == ["unit tests"]
    packet = await engine.pending_approval(RUN)
    assert packet is not None and packet["stage"] == "review"
    gates = [p for _, kind, p in recorder.events if kind == "gate.result" and p["stage"] == "build"]
    assert gates == [
        {
            "stage": "build",
            "attempt": 1,
            "gate": "G4",
            "passed": True,
            "evidence_uri": f"memory://{request.idempotency_key}/evidence.json",
        }
    ]
    assert "job.submitted" in recorder.kinds(RUN) and "job.completed" in recorder.kinds(RUN)


async def test_a_restart_mid_build_attaches_to_the_same_job() -> None:
    recorder, saver = FakeRecorder(), InMemorySaver()
    jobs = FakeJobs(hold=asyncio.Event())
    first = _engine(recorder, jobs, saver)
    await first.start(RUN, {}, project="demo", tracker_key="DEMO-7")
    await _approve_intent(first)
    while not jobs.started:  # noqa: ASYNC110 - the build job is running
        await asyncio.sleep(0.01)
    await first.close()  # the orchestrator dies mid-Build

    second = _engine(recorder, jobs, saver)
    assert await second.recover([RUN]) == [RUN]
    jobs.hold.set()  # pyright: ignore[reportOptionalMemberAccess]
    await second.wait_idle()

    assert len(jobs.started) == 1  # no second sandbox
    assert recorder.kinds(RUN).count("job.submitted") == 1
    packet = await second.pending_approval(RUN)
    assert packet is not None and packet["stage"] == "review"


async def test_a_broken_job_is_retried_as_a_new_attempt() -> None:
    recorder, jobs = FakeRecorder(), FakeJobs(script=[JobStatus.ERROR])
    engine = await _to_build(recorder, jobs)

    assert [(r.attempt, r.idempotency_key) for r in jobs.started] == [
        (1, jobs.started[0].idempotency_key),
        (2, jobs.started[1].idempotency_key),
    ]
    assert jobs.started[0].idempotency_key != jobs.started[1].idempotency_key
    packet = await engine.pending_approval(RUN)
    assert packet is not None and packet["stage"] == "review"


async def test_a_job_that_keeps_breaking_fails_the_run_after_three_attempts() -> None:
    recorder, jobs = FakeRecorder(), FakeJobs(script=[JobStatus.ERROR] * 5)
    await _to_build(recorder, jobs)

    assert [r.attempt for r in jobs.started] == [1, 2, 3]
    assert recorder.status(RUN) == "failed"


async def test_failed_checks_fail_the_run_without_a_retry() -> None:
    recorder, jobs = FakeRecorder(), FakeJobs(script=[JobStatus.FAILED])
    await _to_build(recorder, jobs)

    assert len(jobs.started) == 1
    assert recorder.status(RUN) == "failed"


async def test_an_unknown_project_stops_the_run_as_an_error() -> None:
    recorder, jobs = FakeRecorder(), FakeJobs()
    await _to_build(recorder, jobs, project="nowhere")

    assert jobs.started == []
    assert recorder.status(RUN) == "error"
