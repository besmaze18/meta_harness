"""Runs against the Compose stack. Skipped unless API_BASE_URL is set."""

import os

import httpx
import pytest

BASE_URL = os.environ.get("API_BASE_URL")

pytestmark = [
    pytest.mark.stack,
    pytest.mark.skipif(BASE_URL is None, reason="API_BASE_URL not set"),
]


def test_health_passes_against_the_stack() -> None:
    assert BASE_URL is not None
    response = httpx.get(f"{BASE_URL}/health", timeout=10)
    assert response.status_code == 200, response.text
    assert response.json()["checks"] == {"postgres": "ok", "object_store": "ok"}
