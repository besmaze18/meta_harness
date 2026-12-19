"""T04 end to end: the lane, a real runner process and real sandboxes.

Needs Postgres, the object store and a Docker daemon; skipped without them.
Each test runs its own runner on its own queue, so it shares nothing with a
runner that may already be serving the stack.
"""

import asyncio
import os
import shutil
import subprocess
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import asyncpg
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from meta_harness_contract import Check, idempotency_key
from meta_harness_orchestrator import Decision, DecisionKind, Orchestrator, load_workflow
from meta_harness_orchestrator.definition import Project, ProjectRepo
from meta_harness_orchestrator.testing import FakeRecorder
from meta_harness_runner.fixture import seed_fixture_repo
from meta_harness_runner.sandbox import DockerSandbox
from meta_harness_runner.store import RUNNER_LOST, JobClient
from meta_harness_runner.testing import GOOD_STEPS

FEATURE = Path(__file__).resolve().parents[1] / "factory" / "workflows" / "feature.yaml"


def _ready() -> bool:
    if "DATABASE_URL" not in os.environ or shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0


pytestmark = pytest.mark.skipif(not _ready(), reason="needs DATABASE_URL and a Docker daemon")


@dataclass
class Rig:
    pool: Any
    queue: str
    env: dict[str, str]
    repo: Path
    jobs_dir: Path
    saver: InMemorySaver
    recorder: FakeRecorder
    run_id: str
    runners: list[subprocess.Popen[bytes]]

    def start_runner(self) -> subprocess.Popen[bytes]:
        runner = subprocess.Popen([sys.executable, "-m", "meta_harness_runner"], env=self.env)
        self.runners.append(runner)
        return runner

    def engine(self) -> Orchestrator:
        project = Project(
            repo=ProjectRepo(url=str(self.repo)),
            checks=[Check(name="unit tests", command=["python3", "-m", "unittest", "discover"])],
            stub_script={"steps": [{"sleep": 4}, *GOOD_STEPS]},
        )
        return Orchestrator(
            load_workflow(FEATURE),
            self.recorder,
            self.saver,
            JobClient(self.pool, self.queue, poll_s=0.1, stale_after_s=2),
            {"demo": project},
        )

    async def to_build(self, engine: Orchestrator) -> None:
        """Start the run and approve the intent, so Build begins."""
        await engine.start(self.run_id, {}, project="demo", tracker_key="DEMO-4")
        await engine.wait_idle()
        packet = await engine.pending_approval(self.run_id)
        assert packet is not None
        await engine.decide(
            self.run_id,
            Decision(approval_id=packet["approval_id"], decision=DecisionKind.APPROVE, actor="a"),
        )

    async def jobs(self) -> list[dict[str, Any]]:
        rows = await self.pool.fetch(
            "SELECT attempt, status, response FROM sandbox_job WHERE run_id = $1 ORDER BY attempt",
            self.run_id,
        )
        return [dict(r) for r in rows]

    async def wait_running(self, attempt: int = 1) -> str:
        """Wait until the build job's harness is in its sandbox; return the job key."""
        key = idempotency_key(self.run_id, "build", attempt)
        sandbox = DockerSandbox("unused", self.jobs_dir)
        for _ in range(300):
            if key in await asyncio.to_thread(sandbox.live_jobs):
                return key
            await asyncio.sleep(0.1)
        raise AssertionError("the build job never reached its sandbox")

    def branches(self) -> str:
        return subprocess.run(
            ["git", f"--git-dir={self.repo}", "branch", "--list"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout


@pytest.fixture
async def rig(tmp_path: Path) -> AsyncIterator[Rig]:
    queue = f"test-{uuid4().hex[:12]}"
    repo = tmp_path / "repos" / "demo.git"
    seed_fixture_repo(repo)
    jobs_dir = tmp_path / "jobs"
    env = {
        **os.environ,
        "RUNNER_QUEUE": queue,
        "JOBS_DIR": str(jobs_dir),
        "REPOS_DIR": str(tmp_path / "repos"),
        "RUNNER_POLL_S": "0.1",
        "RUNNER_HEARTBEAT_S": "0.3",
        "RUNNER_STALE_AFTER_S": "2",
    }
    pool = await asyncpg.create_pool(os.environ["DATABASE_URL"], min_size=1, max_size=4)
    run_id = str(uuid4())
    await pool.execute(
        "INSERT INTO run (id, tracker_key, project, title, status, ticket, created_at) "
        "VALUES ($1, 'DEMO-4', 'demo', 'fixture', 'created', '{}'::jsonb, now())",
        run_id,
    )
    rig = Rig(pool, queue, env, repo, jobs_dir, InMemorySaver(), FakeRecorder(), run_id, [])
    try:
        yield rig
    finally:
        for runner in rig.runners:
            runner.kill()
            runner.wait()
        sandbox = DockerSandbox("unused", jobs_dir)
        for attempt in (1, 2, 3):
            sandbox.remove(idempotency_key(run_id, "build", attempt))
        await pool.close()


async def _settle(engine: Orchestrator) -> None:
    await asyncio.wait_for(engine.wait_idle(), timeout=120)


async def test_build_produces_a_branch_in_the_fixture_repository(rig: Rig) -> None:
    rig.start_runner()
    engine = rig.engine()
    await rig.to_build(engine)
    await _settle(engine)

    packet = await engine.pending_approval(rig.run_id)
    assert packet is not None and packet["stage"] == "review"
    assert f"run/demo-4-{rig.run_id[:8]}" in rig.branches()
    assert [(j["attempt"], j["status"]) for j in await rig.jobs()] == [(1, "passed")]
    effect = await rig.pool.fetchrow(
        "SELECT kind, status FROM side_effect WHERE run_id = $1", rig.run_id
    )
    assert dict(effect) == {"kind": "branch_push", "status": "done"}
    await engine.close()


async def test_killing_the_orchestrator_mid_build_starts_no_second_sandbox(rig: Rig) -> None:
    rig.start_runner()
    first = rig.engine()
    await rig.to_build(first)
    await rig.wait_running()
    await first.close()  # the orchestrator dies; the runner keeps the job alive

    second = rig.engine()
    assert await second.recover([rig.run_id]) == [rig.run_id]
    await _settle(second)

    assert [(j["attempt"], j["status"]) for j in await rig.jobs()] == [(1, "passed")]
    packet = await second.pending_approval(rig.run_id)
    assert packet is not None and packet["stage"] == "review"
    assert rig.recorder.kinds(rig.run_id).count("job.submitted") == 1
    await second.close()


async def test_killing_the_runner_mid_build_fails_the_job_cleans_up_and_retries(rig: Rig) -> None:
    doomed = rig.start_runner()
    engine = rig.engine()
    await rig.to_build(engine)
    first_key = await rig.wait_running()
    doomed.kill()
    doomed.wait()

    rig.start_runner()
    await _settle(engine)

    first, second = await rig.jobs()
    assert (first["attempt"], first["status"]) == (1, "error")
    assert RUNNER_LOST in str(first["response"])
    assert (second["attempt"], second["status"]) == (2, "passed")
    assert first_key not in DockerSandbox("unused", rig.jobs_dir).live_jobs()
    assert not (rig.jobs_dir / first_key).exists()
    assert rig.recorder.stages_started(rig.run_id).count(("build", 2)) == 1
    packet = await engine.pending_approval(rig.run_id)
    assert packet is not None and packet["stage"] == "review"
    await engine.close()
