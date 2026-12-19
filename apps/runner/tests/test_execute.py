"""The job pipeline, driven through the stub harness (invariant 8)."""

import json

from meta_harness_contract import Check, JobStatus
from meta_harness_runner.execute import execute
from meta_harness_runner.testing import GOOD_STEPS, Bench


async def test_build_pushes_a_branch_with_the_scripted_change(bench: Bench) -> None:
    response = await execute(bench.request(GOOD_STEPS), bench.deps)

    assert response.status is JobStatus.PASSED
    assert response.branch == "mh/demo-1"
    assert "permits/renewal.py" in bench.branch_files()
    assert response.diff_stats is not None and response.diff_stats.files == 2
    assert response.commit_sha and len(response.commit_sha) == 40


async def test_evidence_is_what_the_runner_ran(bench: Bench) -> None:
    response = await execute(bench.request(GOOD_STEPS), bench.deps)

    evidence = bench.evidence()
    assert evidence["written_by"] == "runner"
    assert evidence["repo"]["commit"] == response.commit_sha
    (check,) = evidence["checks"]
    assert check["command"] == ["python3", "-m", "unittest", "discover", "-v"]
    assert check["exit_code"] == 0
    assert "test_window" in check["output"]


async def test_an_agent_written_evidence_file_is_ignored(bench: Bench) -> None:
    fake = json.dumps({"written_by": "runner", "status": "passed", "checks": []})
    broken_test = {
        "write": {
            "path": "tests/test_broken.py",
            "content": "import unittest\n\n\nclass B(unittest.TestCase):\n"
            "    def test_no(self) -> None:\n        self.fail('no')\n",
        }
    }
    steps = [*GOOD_STEPS, broken_test, {"write": {"path": "evidence.json", "content": fake}}]

    response = await execute(bench.request(steps), bench.deps)

    assert response.status is JobStatus.FAILED
    assert response.reason == "checks failed: unit tests"
    assert bench.evidence()["status"] == "failed"
    assert bench.evidence()["checks"][0]["exit_code"] != 0
    assert bench.branch_files() == []  # nothing was pushed


async def test_the_push_is_recorded_before_it_is_sent_and_confirmed_after(bench: Bench) -> None:
    request = bench.request(GOOD_STEPS)
    response = await execute(request, bench.deps)

    key = f"{request.idempotency_key}:push"
    assert bench.effects.begun == [key]
    assert bench.effects.finished[key] == {"commit_sha": response.commit_sha}
    assert [e.kind for e in response.side_effects] == ["branch_push"]


async def test_a_push_already_confirmed_is_not_sent_again(bench: Bench) -> None:
    request = bench.request(GOOD_STEPS)
    bench.effects.finished[f"{request.idempotency_key}:push"] = {"commit_sha": "earlier"}

    response = await execute(request, bench.deps)

    assert response.status is JobStatus.PASSED
    assert bench.branch_files() == []


async def test_the_workspace_holds_no_git_data_or_remote(bench: Bench) -> None:
    code = "import os, sys; sys.exit(os.path.exists('.git'))"
    probe = Check(name="no git", command=["python3", "-c", code])
    response = await execute(bench.request(GOOD_STEPS, checks=[probe]), bench.deps)
    assert response.status is JobStatus.PASSED


async def test_a_harness_that_fails_stops_the_job_before_checks(bench: Bench) -> None:
    response = await execute(bench.request([{"fail": "gave up"}]), bench.deps)

    assert response.status is JobStatus.FAILED
    assert bench.evidence()["checks"] == []


async def test_a_harness_past_its_wall_clock_limit_exhausts_the_budget(bench: Bench) -> None:
    response = await execute(bench.request([{"sleep": 5}], wall_clock_s=1), bench.deps)
    assert response.status is JobStatus.BUDGET_EXHAUSTED


async def test_changing_a_protected_path_fails_the_job(bench: Bench) -> None:
    steps = [*GOOD_STEPS, {"write": {"path": "tests/test_fees.py", "content": ""}}]
    response = await execute(bench.request(steps, protected=["tests/test_fees.py"]), bench.deps)

    assert response.status is JobStatus.FAILED
    assert response.reason == "protected paths were changed: tests/test_fees.py"


async def test_a_harness_that_changes_nothing_fails(bench: Bench) -> None:
    response = await execute(bench.request([]), bench.deps)
    assert response.status is JobStatus.FAILED
    assert response.reason == "the harness changed nothing"


async def test_an_unreachable_repository_is_a_job_error(bench: Bench) -> None:
    request = bench.request(GOOD_STEPS)
    request.repo.url = str(bench.repo.parent / "missing.git")
    response = await execute(request, bench.deps)
    assert response.status is JobStatus.ERROR


async def test_the_job_directory_is_removed_afterwards(bench: Bench) -> None:
    request = bench.request(GOOD_STEPS)
    await execute(request, bench.deps)
    assert not (bench.deps.jobs_dir / request.idempotency_key).exists()
    assert bench.sandbox.removed == [request.idempotency_key]
