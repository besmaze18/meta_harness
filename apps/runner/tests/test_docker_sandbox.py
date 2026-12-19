"""The Docker sandbox driver against a real daemon. Skipped without one."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from meta_harness_contract import Check, JobStatus
from meta_harness_runner.artefacts import DirArtefactStore
from meta_harness_runner.execute import Deps, execute
from meta_harness_runner.sandbox import DockerSandbox
from meta_harness_runner.testing import GOOD_STEPS, Bench

IMAGE = "python:3.13-slim"


def _docker_works() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0


pytestmark = pytest.mark.skipif(not _docker_works(), reason="no Docker daemon")

PROBE = """
import json, os, socket
def can_write(path):
    try:
        open(path, "w").close(); os.remove(path); return True
    except OSError:
        return False
def online():
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=2).close(); return True
    except OSError:
        return False
print("PROBE" + json.dumps({
    "uid": os.getuid(),
    "root_writable": can_write("/probe"),
    "workspace_writable": can_write("/workspace/probe"),
    "git_data": os.path.exists("/workspace/.git"),
    "online": online(),
    "env": sorted(os.environ),
}))
"""


async def test_the_sandbox_is_non_root_read_only_offline_and_holds_no_credential(
    bench: Bench, tmp_path: Path
) -> None:
    sandbox = DockerSandbox(IMAGE, bench.deps.jobs_dir)
    deps = Deps(
        sandbox,
        DirArtefactStore(bench.artefacts),
        bench.effects,
        bench.deps.jobs_dir,
        bench.deps.repos_dir,
    )
    probe = Check(name="probe", command=["python3", "-c", PROBE])

    response = await execute(bench.request(GOOD_STEPS, checks=[probe]), deps)

    assert response.status is JobStatus.PASSED, response.reason
    assert "permits/renewal.py" in bench.branch_files()
    output = bench.evidence()["checks"][0]["output"]
    seen = json.loads(output.split("PROBE", 1)[1])
    assert seen["uid"] != 0
    assert seen["root_writable"] is False
    assert seen["workspace_writable"] is True
    assert seen["git_data"] is False
    assert seen["online"] is False
    # Only what the image and the sandbox driver set; nothing from the runner.
    # GPG_KEY is the image's public release-signing fingerprint.
    image_env = {"PATH", "HOSTNAME", "LANG", "GPG_KEY", "PYTHON_VERSION", "PYTHON_SHA256"}
    assert set(seen["env"]) <= image_env | {"HOME", "PYTHONDONTWRITEBYTECODE"}
    assert bench.evidence()["sandbox"]["read_only_root"] is True
    assert request_key(bench) not in sandbox.live_jobs()


def request_key(bench: Bench) -> str:
    return bench.request([]).idempotency_key
