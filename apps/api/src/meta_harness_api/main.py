"""Application factory for the api service."""

from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from meta_harness_orchestrator import Orchestrator, load_projects, load_workflow
from meta_harness_orchestrator.checkpoint_postgres import AsyncpgSaver
from meta_harness_runner.store import JobClient

from . import catalog, db, logs, runs, seed
from .agent_runtime import CatalogAgents
from .branding import Branding, load_branding
from .config import Settings
from .crypto import Vault
from .health import Check, ensure_bucket, object_store_check, postgres_check, run_checks
from .notify import ApprovalNotifier
from .recorder import LedgerRecorder


def create_app(
    settings: Settings | None = None, checks: Mapping[str, Check] | None = None
) -> FastAPI:
    settings = settings or Settings.from_env()
    health_checks: Mapping[str, Check] = (
        checks
        if checks is not None
        else {
            "postgres": postgres_check(settings),
            "object_store": object_store_check(settings),
        }
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        await db.migrate(settings.migration_database_url, settings.runtime_db_role)
        pool = app.state.pool = await db.create_pool(settings.database_url)
        async with pool.acquire() as conn, conn.transaction():
            await seed.seed(conn, Path(settings.workflow_file))
        vault = app.state.vault
        notifier = ApprovalNotifier(pool, vault, lambda: app.state.connector_transport)
        orchestrator = app.state.orchestrator = Orchestrator(
            load_workflow(Path(settings.workflow_file)),
            LedgerRecorder(pool, notifier.on_event),
            AsyncpgSaver(pool),
            JobClient(pool, settings.job_queue),
            load_projects(Path(settings.projects_file)),
            CatalogAgents(pool, vault, app.state.model_transport),
        )
        try:
            await ensure_bucket(settings)
            # Runs that were mid-flight when the last process stopped carry on.
            await orchestrator.recover(await runs.interrupted_runs(pool))
            yield
        finally:
            await orchestrator.close()
            await pool.close()

    app = FastAPI(title="api", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.settings = settings
    app.state.vault = Vault(settings.secrets_key)
    app.state.workflow_cache = {}
    # Tests replace these to stand in for the outside world.
    app.state.model_transport = None
    app.state.connector_transport = None
    app.include_router(runs.router)
    app.include_router(catalog.router)
    app.include_router(logs.router)
    brand = load_branding(Path(settings.branding_file))

    @app.get("/branding")
    async def branding() -> Branding:  # pyright: ignore[reportUnusedFunction]
        return brand

    @app.get("/health")
    async def health() -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        results = await run_checks(health_checks)
        healthy = all(v == "ok" for v in results.values())
        return JSONResponse(
            {"status": "ok" if healthy else "degraded", "checks": results},
            status_code=200 if healthy else 503,
        )

    return app


def app() -> FastAPI:
    """Factory entry point for `uvicorn --factory`."""
    return create_app()
