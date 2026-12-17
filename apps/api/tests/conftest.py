import os
from collections.abc import AsyncIterator

import asyncpg
import httpx
import pytest

from meta_harness_api import db
from meta_harness_api.config import Settings
from meta_harness_api.db import Conn
from meta_harness_api.main import create_app

DATABASE_URL = os.environ.get("DATABASE_URL")


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    """The app in-process, with its real lifespan, against DATABASE_URL."""
    app = create_app(Settings.from_env())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http,
    ):
        yield http


@pytest.fixture
async def conn() -> AsyncIterator[Conn]:
    assert DATABASE_URL is not None
    connection = await asyncpg.connect(DATABASE_URL)
    await db.init_connection(connection)
    try:
        yield connection
    finally:
        await connection.close()
