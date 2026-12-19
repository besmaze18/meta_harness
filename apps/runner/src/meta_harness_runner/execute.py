"""One job, start to finish: clone, harness, checks, evidence, push.

The runner does the cloning and the pushing, runs the checks itself and writes
the evidence from what it saw (invariants 2 and 7). Files the agent leaves in
the workspace, an `evidence.json` included, are part of the diff and nothing
more.
"""

import asyncio
import fnmatch
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from meta_harness_contract import ExecutorRequest, ExecutorResponse, JobStatus, SideEffect

from .adapters import ADAPTERS
from .artefacts import ArtefactStore, artefact_key
from .gitops import Checkout, GitError
from .sandbox import Mount, Sandbox, SandboxCommand, SandboxResult, sandbox_user

CHECK_TIMEOUT_S = 600
GIT_CONFIG = ".gitconfig"


class EffectLog(Protocol):
    """The side-effect register: record before sending, confirm after."""

    async def begin(self, key: str, run_id: str, kind: str, target: str) -> bool: ...

    async def done(self, key: str, detail: dict[str, Any]) -> None: ...


@dataclass(frozen=True)
class Deps:
    sandbox: Sandbox
    artefacts: ArtefactStore
    effects: EffectLog
    jobs_dir: Path
    repos_dir: Path


def _repo_url(url: str, repos_dir: Path) -> str:
    """A bare name means a repository under the runner's repositories directory."""
    return url if "://" in url or url.startswith("/") else str(repos_dir / url)


def _hand_to_sandbox(*dirs: Path) -> None:
    """Let the sandbox user write here. Needed only when the runner is root."""
    if os.getuid() != 0:
        return
    uid, gid = sandbox_user()
    for top in dirs:
        os.chown(top, uid, gid)
        for root, names, files in os.walk(top):
            for name in [*names, *files]:
                os.chown(Path(root) / name, uid, gid, follow_symlinks=False)


def _step(command: list[str], result: SandboxResult) -> dict[str, Any]:
    return {
        "command": command,
        "exit_code": result.exit_code,
        "timed_out": result.timed_out,
        "duration_s": round(result.duration_s, 3),
        "output": result.output,
    }


def _protected(paths: list[str], patterns: list[str]) -> list[str]:
    return sorted(p for p in paths if any(fnmatch.fnmatch(p, pattern) for pattern in patterns))


async def execute(request: ExecutorRequest, deps: Deps) -> ExecutorResponse:
    job_dir = deps.jobs_dir / request.idempotency_key
    try:
        return await _execute(request, deps, job_dir)
    except (GitError, OSError, KeyError) as problem:
        return ExecutorResponse(status=JobStatus.ERROR, reason=str(problem)[:500])
    finally:
        await asyncio.to_thread(deps.sandbox.remove, request.idempotency_key)
        await asyncio.to_thread(shutil.rmtree, job_dir, True)


async def _execute(request: ExecutorRequest, deps: Deps, job_dir: Path) -> ExecutorResponse:
    key = request.idempotency_key
    adapter = ADAPTERS[request.executor.harness or ""]
    workspace, inputs, harness, output = (
        job_dir / name for name in ("workspace", "inputs", "harness", "output")
    )

    def prepare() -> tuple[Checkout, str]:
        shutil.rmtree(job_dir, ignore_errors=True)
        for directory in (inputs, harness, output):
            directory.mkdir(parents=True)
        config = deps.jobs_dir / GIT_CONFIG
        Checkout.write_config(config)
        checkout = Checkout(job_dir / "git", workspace, config)
        url = _repo_url(request.repo.url, deps.repos_dir)
        base = checkout.clone(url, request.repo.base_ref, request.repo.branch)
        for file in request.inputs:
            (inputs / file.name).write_text(file.content)
        adapter.install(harness)
        _hand_to_sandbox(workspace, output)
        return checkout, base

    checkout, base_commit = await asyncio.to_thread(prepare)
    mounts = [
        Mount("workspace", workspace, writable=True),
        Mount("inputs", inputs),
        Mount("harness", harness),
        Mount("output", output, writable=True),
    ]
    env = {"MH_WORKSPACE": "{workspace}", "MH_INPUTS": "{inputs}", "MH_OUTPUT": "{output}"}

    harness_argv = adapter.argv(request)
    harness_result = await asyncio.to_thread(
        deps.sandbox.run,
        SandboxCommand(key, "harness", harness_argv, mounts, "workspace",
                       request.limits.wall_clock_s, env),
    )  # fmt: skip
    transcript_file = output / "transcript.jsonl"
    transcript = transcript_file.read_text(errors="replace") if transcript_file.exists() else ""

    status, reason = JobStatus.PASSED, None
    if harness_result.timed_out:
        status, reason = JobStatus.BUDGET_EXHAUSTED, "the harness ran past its wall-clock limit"
    elif harness_result.exit_code != 0:
        status, reason = JobStatus.FAILED, f"the harness exited with {harness_result.exit_code}"

    # Invariant 14: the transcript says which model answered; it must be the one assigned.
    models_used = adapter.models_used(transcript)
    strangers = sorted({m for m in models_used if m != request.executor.model})
    if status is JobStatus.PASSED and strangers:
        status, reason = JobStatus.FAILED, f"turns were answered by {', '.join(strangers)}"

    checks: list[dict[str, Any]] = []
    if status is JobStatus.PASSED:
        check_mounts = [Mount("workspace", workspace, writable=True)]
        for number, check in enumerate(request.checks, start=1):
            result = await asyncio.to_thread(
                deps.sandbox.run,
                SandboxCommand(key, f"check-{number}", check.command, check_mounts,
                               "workspace", CHECK_TIMEOUT_S),
            )  # fmt: skip
            checks.append({"name": check.name, **_step(check.command, result)})
        failed = [c["name"] for c in checks if c["exit_code"] != 0]
        if failed:
            status, reason = JobStatus.FAILED, f"checks failed: {', '.join(failed)}"

    changed = await asyncio.to_thread(checkout.changed_paths)
    touched = _protected(changed, request.permissions.protected_paths)
    if status is JobStatus.PASSED and touched:
        status, reason = JobStatus.FAILED, f"protected paths were changed: {', '.join(touched)}"

    commit_sha = None
    diff_stats = None
    if status is JobStatus.PASSED:
        message = f"{request.agent}: run {request.run_id}, attempt {request.attempt}"
        commit_sha = await asyncio.to_thread(checkout.commit_all, message)
        if commit_sha is None:
            status, reason = JobStatus.FAILED, "the harness changed nothing"
        else:
            diff_stats = await asyncio.to_thread(checkout.diff_stats, base_commit)

    evidence = {
        "schema": 1,
        "written_by": "runner",
        "idempotency_key": key,
        "run_id": request.run_id,
        "stage": request.stage,
        "attempt": request.attempt,
        "status": str(status),
        "reason": reason,
        "sandbox": deps.sandbox.describe(),
        "repo": {"base_ref": request.repo.base_ref, "base_commit": base_commit,
                 "branch": request.repo.branch, "commit": commit_sha},
        "harness": {"name": adapter.capability.harness, **_step(harness_argv, harness_result)},
        "checks": checks,
        "changed_paths": changed,
    }  # fmt: skip

    def store(name: str, body: bytes, content_type: str) -> str:
        return deps.artefacts.put(
            artefact_key(request.run_id, request.stage, request.attempt, name), body, content_type
        )

    evidence_uri = await asyncio.to_thread(
        store, "evidence.json", json.dumps(evidence, indent=1).encode(), "application/json"
    )
    transcript_uri = await asyncio.to_thread(
        store, "transcript.jsonl", transcript.encode(), "application/x-ndjson"
    )

    side_effects: list[SideEffect] = []
    if status is JobStatus.PASSED and commit_sha is not None:
        url = _repo_url(request.repo.url, deps.repos_dir)
        effect = SideEffect(key=f"{key}:push", kind="branch_push", target=request.repo.branch)
        # Recorded before it is sent; a write already confirmed is not repeated.
        if await deps.effects.begin(effect.key, request.run_id, effect.kind, effect.target):
            await asyncio.to_thread(checkout.push, url, request.repo.branch)
            await deps.effects.done(effect.key, {"commit_sha": commit_sha})
        side_effects.append(effect)

    return ExecutorResponse(
        status=status,
        reason=reason,
        branch=request.repo.branch if commit_sha else None,
        commit_sha=commit_sha,
        diff_stats=diff_stats,
        evidence_uri=evidence_uri,
        transcript_uri=transcript_uri,
        usage=adapter.usage(transcript),
        models_used=models_used,
        side_effects=side_effects,
    )
