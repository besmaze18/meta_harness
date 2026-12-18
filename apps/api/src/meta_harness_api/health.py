"""Dependency checks behind GET /health.

A check is an async callable that raises when its dependency is unreachable.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import asyncpg
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from .config import Settings

logger = logging.getLogger(__name__)

Check = Callable[[], Awaitable[None]]

_TIMEOUT_S = 3.0


def postgres_check(settings: Settings) -> Check:
    async def check() -> None:
        conn = await asyncio.wait_for(asyncpg.connect(settings.database_url), _TIMEOUT_S)
        try:
            await conn.execute("SELECT 1")
        finally:
            await conn.close()

    return check


def _s3_client(settings: Settings) -> Any:
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name=settings.s3_region,
        config=Config(
            connect_timeout=_TIMEOUT_S,
            read_timeout=_TIMEOUT_S,
            retries={"max_attempts": 1},
            s3={"addressing_style": "path"},
        ),
    )


def _create_bucket_if_missing(settings: Settings) -> None:
    client = _s3_client(settings)
    try:
        client.head_bucket(Bucket=settings.s3_bucket)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") not in ("404", "NoSuchBucket"):
            raise
        client.create_bucket(Bucket=settings.s3_bucket)


async def ensure_bucket(settings: Settings) -> bool:
    """Create the artefact bucket at start-up. A store that is down is left to /health."""
    try:
        await asyncio.to_thread(_create_bucket_if_missing, settings)
    except Exception:  # noqa: BLE001 - start-up continues; /health reports it
        logger.warning("object store not ready at start-up", exc_info=True)
        return False
    return True


def object_store_check(settings: Settings) -> Check:
    """Passes when the artefact bucket exists. Reads only."""

    async def check() -> None:
        client = _s3_client(settings)
        await asyncio.to_thread(client.head_bucket, Bucket=settings.s3_bucket)

    return check


async def run_checks(checks: Mapping[str, Check]) -> dict[str, str]:
    async def one(check: Check) -> str:
        try:
            await asyncio.wait_for(check(), timeout=_TIMEOUT_S * 2)
        except Exception as exc:  # noqa: BLE001 - any failure means "down"
            return f"error: {type(exc).__name__}"
        return "ok"

    results = await asyncio.gather(*(one(c) for c in checks.values()))
    return dict(zip(checks.keys(), results, strict=True))
