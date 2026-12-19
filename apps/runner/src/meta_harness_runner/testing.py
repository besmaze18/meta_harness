"""Test doubles for the runner.

SubprocessSandbox runs commands as plain local processes. It confines nothing;
it exists so the job pipeline can be tested where Docker is not available.
"""

import json
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from meta_harness_contract import (
    Check,
    Executor,
    ExecutorKind,
    ExecutorRequest,
    InputFile,
    Limits,
    Permissions,
    Repo,
    idempotency_key,
)

from .execute import Deps
from .sandbox import SandboxCommand, SandboxResult, clip, fill


class SubprocessSandbox:
    def __init__(self) -> None:
        self.commands: list[SandboxCommand] = []
        self.removed: list[str] = []

    def describe(self) -> dict[str, object]:
        return {"driver": "subprocess", "confined": False}

    def run(self, command: SandboxCommand) -> SandboxResult:
        self.commands.append(command)
        paths = {m.name: str(m.source) for m in command.mounts}
        argv = [fill(a, paths) for a in command.argv]
        if argv[0] in ("python", "python3"):
            argv[0] = sys.executable
        env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
        env |= {k: fill(v, paths) for k, v in command.env.items()}
        started = time.monotonic()
        try:
            done = subprocess.run(
                argv,
                cwd=paths[command.workdir],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=command.timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return SandboxResult(124, "", time.monotonic() - started, timed_out=True)
        return SandboxResult(
            done.returncode, clip(done.stdout.decode()), time.monotonic() - started
        )

    def live_jobs(self) -> set[str]:
        return set()

    def remove(self, job: str) -> None:
        self.removed.append(job)


RUN_ID = "00000000-0000-4000-8000-000000000001"

GOOD_STEPS: list[dict[str, Any]] = [
    {
        "write": {
            "path": "permits/renewal.py",
            "content": "def can_renew(days_left: int) -> bool:\n    return days_left <= 30\n",
        }
    },
    {
        "write": {
            "path": "tests/test_renewal.py",
            "content": (
                "import unittest\n\nfrom permits.renewal import can_renew\n\n\n"
                "class Renewal(unittest.TestCase):\n"
                "    def test_window(self) -> None:\n"
                "        self.assertTrue(can_renew(10))\n"
                "        self.assertFalse(can_renew(90))\n"
            ),
        }
    },
]
UNIT_TESTS = Check(name="unit tests", command=["python3", "-m", "unittest", "discover", "-v"])


@dataclass
class FakeEffects:
    begun: list[str] = field(default_factory=lambda: [])
    finished: dict[str, dict[str, Any]] = field(default_factory=lambda: {})

    async def begin(self, key: str, run_id: str, kind: str, target: str) -> bool:
        self.begun.append(key)
        return key not in self.finished

    async def done(self, key: str, detail: dict[str, Any]) -> None:
        self.finished[key] = detail


@dataclass
class Bench:
    deps: Deps
    sandbox: SubprocessSandbox
    effects: FakeEffects
    repo: Path
    artefacts: Path

    def request(
        self,
        steps: list[dict[str, Any]],
        *,
        attempt: int = 1,
        checks: list[Check] | None = None,
        wall_clock_s: int = 60,
        protected: list[str] | None = None,
        model: str | None = None,
    ) -> ExecutorRequest:
        return ExecutorRequest(
            run_id=RUN_ID,
            stage="build",
            attempt=attempt,
            agent="build",
            idempotency_key=idempotency_key(RUN_ID, "build", attempt),
            executor=Executor(kind=ExecutorKind.HARNESS, harness="stub", model=model),
            repo=Repo(url=str(self.repo), base_ref="main", branch="mh/demo-1"),
            inputs=[InputFile(name="stub_script.json", content=json.dumps({"steps": steps}))],
            checks=[UNIT_TESTS] if checks is None else checks,
            limits=Limits(wall_clock_s=wall_clock_s),
            permissions=Permissions(protected_paths=protected or []),
        )

    def branch_files(self, branch: str = "mh/demo-1") -> list[str]:
        out = subprocess.run(
            ["git", f"--git-dir={self.repo}", "ls-tree", "-r", "--name-only", branch],
            capture_output=True,
            text=True,
            check=False,
        )
        return out.stdout.split()

    def evidence(self, attempt: int = 1) -> dict[str, Any]:
        path = self.artefacts / "runs" / RUN_ID / "build" / str(attempt) / "evidence.json"
        return json.loads(path.read_text())
