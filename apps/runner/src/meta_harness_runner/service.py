"""The runner service: takes queued jobs, runs them one at a time, keeps a
heartbeat on the one it holds, and clears up after runners that died."""

import asyncio
import contextlib
import logging
import os
import shutil
import socket
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import asyncpg

from .artefacts import ArtefactStore, S3ArtefactStore
from .execute import GIT_CONFIG, Deps, execute
from .fixture import seed_fixture_repo
from .sandbox import DockerSandbox, Sandbox
from .store import JobQueue, SideEffects, fail_stale

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    database_url: str
    queue: str
    jobs_dir: Path
    jobs_volume: str | None
    repos_dir: Path
    sandbox_image: str
    seed_fixture: bool
    s3_endpoint_url: str
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str
    s3_region: str
    poll_s: float = 0.3
    heartbeat_s: float = 2.0
    stale_after_s: float = 20.0

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        return cls(
            database_url=env.get(
                "DATABASE_URL", "postgresql://harness_app:harness-app@localhost:5432/harness"
            ),
            queue=env.get("RUNNER_QUEUE", "default"),
            jobs_dir=Path(env.get("JOBS_DIR", "/var/lib/meta-harness/jobs")),
            jobs_volume=env.get("JOBS_VOLUME") or None,
            repos_dir=Path(env.get("REPOS_DIR", "/var/lib/meta-harness/repos")),
            sandbox_image=env.get("SANDBOX_IMAGE", "python:3.13-slim"),
            seed_fixture=env.get("SEED_FIXTURE_REPO", "") == "1",
            s3_endpoint_url=env.get("S3_ENDPOINT_URL", "http://localhost:8333"),
            s3_access_key=env.get("S3_ACCESS_KEY", "harness"),
            s3_secret_key=env.get("S3_SECRET_KEY", "harness-secret"),
            s3_bucket=env.get("S3_BUCKET", "artefacts"),
            s3_region=env.get("S3_REGION", "us-east-1"),
            poll_s=float(env.get("RUNNER_POLL_S", "0.3")),
            heartbeat_s=float(env.get("RUNNER_HEARTBEAT_S", "2")),
            stale_after_s=float(env.get("RUNNER_STALE_AFTER_S", "20")),
        )


async def _sweep(settings: Settings, queue: JobQueue, pool: asyncpg.Pool, sandbox: Sandbox) -> None:
    """Fail jobs whose runner is gone, then remove the sandboxes and work
    directories that jobs already over have left behind."""
    for key in await fail_stale(pool, settings.stale_after_s):
        logger.warning("job %s lost its runner and is failed", key)
    live = await asyncio.to_thread(sandbox.live_jobs)
    dirs = {entry.name for entry in settings.jobs_dir.iterdir() if entry.is_dir()}
    for key in await queue.ended(sorted(live | dirs)):
        if key in live:
            await asyncio.to_thread(sandbox.remove, key)
        if key in dirs:
            await asyncio.to_thread(shutil.rmtree, settings.jobs_dir / key, True)


async def _beat(queue: JobQueue, key: str, sandbox: Sandbox, every_s: float) -> None:
    while True:
        await asyncio.sleep(every_s)
        if not await queue.heartbeat(key):
            # The job was taken away; stop its sandbox so the work ends.
            await asyncio.to_thread(sandbox.remove, key)
            return


async def serve(
    settings: Settings,
    stop: asyncio.Event,
    sandbox: Sandbox | None = None,
    artefacts: ArtefactStore | None = None,
) -> None:
    settings.jobs_dir.mkdir(parents=True, exist_ok=True)
    settings.repos_dir.mkdir(parents=True, exist_ok=True)
    (settings.jobs_dir / GIT_CONFIG).touch()
    if settings.seed_fixture:
        seed_fixture_repo(settings.repos_dir / "demo.git")
    sandbox = sandbox or DockerSandbox(
        settings.sandbox_image, settings.jobs_dir, settings.jobs_volume
    )
    artefacts = artefacts or S3ArtefactStore(
        settings.s3_endpoint_url,
        settings.s3_access_key,
        settings.s3_secret_key,
        settings.s3_bucket,
        settings.s3_region,
    )
    runner_id = f"{socket.gethostname()}-{uuid4().hex[:8]}"
    pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=4)
    try:
        queue = JobQueue(pool, runner_id, settings.queue)
        deps = Deps(sandbox, artefacts, SideEffects(pool), settings.jobs_dir, settings.repos_dir)
        logger.info("runner %s serving queue %s", runner_id, settings.queue)
        while not stop.is_set():
            job = None
            try:
                await _sweep(settings, queue, pool, sandbox)
            except Exception:
                # Clearing up is best effort; the next pass tries again.
                logger.exception("the runner could not clear up after ended jobs")
            try:
                job = await queue.claim()
            except (asyncpg.PostgresError, OSError):
                logger.exception("the runner could not reach its queue; retrying")
            if job is None:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), settings.poll_s)
                continue
            logger.info(
                "job %s started: %s attempt %s", job.key, job.request.stage, job.request.attempt
            )
            beat = asyncio.create_task(_beat(queue, job.key, sandbox, settings.heartbeat_s))
            try:
                response = await execute(job.request, deps)
            finally:
                beat.cancel()
            kept = await queue.finish(job.key, response)
            logger.info("job %s ended %s%s", job.key, response.status, "" if kept else " (late)")
    finally:
        await pool.close()
