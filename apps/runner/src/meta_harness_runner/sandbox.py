"""The sandbox port and its local Docker driver.

A sandbox runs one command with a set of directories mounted and nothing else:
no network, no credentials, a read-only root file system and a non-root user
(SPEC NFR, invariant 7). The runner, outside the sandbox, does the cloning and
pushing.

Docker Engine behaviour checked against version 29.
"""

import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

OUTPUT_LIMIT = 200_000  # characters of combined output kept per command
SANDBOX_UID = 10001  # used when the runner itself is root
JOB_LABEL = "meta-harness.job"


@dataclass(frozen=True)
class Mount:
    name: str  # visible in the sandbox as /<name>
    source: Path  # a directory under the job directory
    writable: bool = False


@dataclass(frozen=True)
class SandboxCommand:
    job: str  # the job's idempotency key
    step: str  # for example "harness" or "check-1"
    argv: list[str]  # "{name}" in an argument becomes that mount's path
    mounts: list[Mount]
    workdir: str  # a mount name
    timeout_s: int
    env: dict[str, str] = field(default_factory=lambda: {})


@dataclass(frozen=True)
class SandboxResult:
    exit_code: int
    output: str
    duration_s: float
    timed_out: bool = False


class Sandbox(Protocol):
    def describe(self) -> dict[str, object]:
        """How this sandbox confines work; copied into the evidence."""
        ...

    def run(self, command: SandboxCommand) -> SandboxResult: ...

    def live_jobs(self) -> set[str]:
        """Keys of jobs that still have a sandbox running."""
        ...

    def remove(self, job: str) -> None:
        """Stop and delete every sandbox of the job. Safe to repeat."""
        ...


def clip(text: str) -> str:
    if len(text) <= OUTPUT_LIMIT:
        return text
    return text[: OUTPUT_LIMIT // 2] + "\n[... output cut ...]\n" + text[-OUTPUT_LIMIT // 2 :]


def fill(text: str, paths: dict[str, str]) -> str:
    """Put mount paths where a command names them as "{mount}". Other braces
    are the command's own and stay as they are."""
    for name, path in paths.items():
        text = text.replace("{" + name + "}", path)
    return text


def sandbox_user() -> tuple[int, int]:
    """The user sandboxes run as: the runner's own, or a fixed one if it is root."""
    uid = os.getuid()
    return (SANDBOX_UID, SANDBOX_UID) if uid == 0 else (uid, os.getgid())


class DockerSandbox:
    """Runs each command in a fresh container through the docker CLI.

    `jobs_volume` names the Docker volume that holds the jobs directory when the
    runner is itself a container; mounts are then sub-paths of that volume.
    Without it, mounts are host paths.
    """

    def __init__(
        self,
        image: str,
        jobs_dir: Path,
        jobs_volume: str | None = None,
        docker: str = "docker",
        memory: str = "1g",
        pids: int = 256,
    ) -> None:
        self._image = image
        self._jobs_dir = jobs_dir
        self._jobs_volume = jobs_volume
        self._docker = docker
        self._memory = memory
        self._pids = pids

    def describe(self) -> dict[str, object]:
        uid, gid = sandbox_user()
        return {
            "driver": "docker",
            "image": self._image,
            "user": f"{uid}:{gid}",
            "read_only_root": True,
            "network": "none",
            "capabilities": "none",
        }

    def _mount_arg(self, mount: Mount) -> str:
        target = f"/{mount.name}"
        mode = "" if mount.writable else ",readonly"
        if self._jobs_volume is None:
            return f"type=bind,src={mount.source},dst={target}{mode}"
        subpath = mount.source.relative_to(self._jobs_dir)
        return (
            f"type=volume,src={self._jobs_volume},dst={target},volume-subpath={subpath}"
            f",volume-nocopy{mode}"
        )

    def argv(self, command: SandboxCommand) -> list[str]:
        uid, gid = sandbox_user()
        paths = {m.name: f"/{m.name}" for m in command.mounts}
        args = [
            self._docker, "run", "--rm",
            "--name", f"mh-{command.job[:24]}-{command.step}",
            "--label", f"{JOB_LABEL}={command.job}",
            "--user", f"{uid}:{gid}",
            "--read-only",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=256m",
            "--network", "none",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--pids-limit", str(self._pids),
            "--memory", self._memory,
            "--workdir", paths[command.workdir],
            "--env", "HOME=/tmp",
            "--env", "PYTHONDONTWRITEBYTECODE=1",
        ]  # fmt: skip
        for key, value in command.env.items():
            args += ["--env", f"{key}={fill(value, paths)}"]
        for mount in command.mounts:
            args += ["--mount", self._mount_arg(mount)]
        return [*args, self._image, *[fill(a, paths) for a in command.argv]]

    def run(self, command: SandboxCommand) -> SandboxResult:
        started = time.monotonic()
        try:
            done = subprocess.run(
                self.argv(command),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                timeout=command.timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired as late:
            self.remove(command.job)
            output = (late.stdout or b"").decode(errors="replace")
            return SandboxResult(124, clip(output), time.monotonic() - started, timed_out=True)
        output = done.stdout.decode(errors="replace")
        return SandboxResult(done.returncode, clip(output), time.monotonic() - started)

    def _ps(self, *filters: str) -> list[str]:
        done = subprocess.run(
            [self._docker, "ps", "-a", *filters],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        return [line for line in done.stdout.splitlines() if line]

    def live_jobs(self) -> set[str]:
        fmt = '{{.Label "' + JOB_LABEL + '"}}'
        return set(self._ps("--filter", f"label={JOB_LABEL}", "--format", fmt))

    def remove(self, job: str) -> None:
        ids = self._ps("-q", "--filter", f"label={JOB_LABEL}={job}")
        if ids:
            subprocess.run(
                [self._docker, "rm", "-f", *ids], capture_output=True, check=False, timeout=60
            )
