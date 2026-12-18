import os
from collections.abc import AsyncIterator

import asyncpg
import httpx
import pytest

from meta_harness_api import db
from meta_harness_api.config import Settings
from meta_harness_api.db import Conn
from meta_harness_api.main import create_app


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    """The app in-process, with its real lifespan, against DATABASE_URL."""
    app = create_app(Settings.from_env())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http,
    ):
        yield http


async def _connect(url: str) -> Conn:
    connection = await asyncpg.connect(url)
    await db.init_connection(connection)
    return connection


@pytest.fixture
async def app_conn() -> AsyncIterator[Conn]:
    """A connection as the runtime role the service uses."""
    connection = await _connect(os.environ["DATABASE_URL"])
    try:
        yield connection
    finally:
        await connection.close()


@pytest.fixture
async def owner_conn() -> AsyncIterator[Conn]:
    """A connection as the table owner: what a database administrator could do."""
    connection = await _connect(os.environ["MIGRATION_DATABASE_URL"])
    try:
        yield connection
    finally:
        await connection.close()
