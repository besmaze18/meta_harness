"""Application factory for the api service."""

from collections.abc import Mapping

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from .config import Settings
from .health import Check, object_store_check, postgres_check, run_checks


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
    app = FastAPI(title="api", docs_url=None, redoc_url=None)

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
