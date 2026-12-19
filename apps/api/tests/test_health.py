import httpx
import pytest

from meta_harness_api.main import create_app


async def _ok() -> None:
    return None


async def _down() -> None:
    raise ConnectionError("unreachable")


async def _get_health(checks: dict) -> httpx.Response:  # type: ignore[type-arg]
    transport = httpx.ASGITransport(app=create_app(checks=checks))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get("/health")


async def test_health_ok_when_every_dependency_answers() -> None:
    response = await _get_health({"postgres": _ok, "object_store": _ok})
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "checks": {"postgres": "ok", "object_store": "ok"},
    }


@pytest.mark.parametrize("failing", ["postgres", "object_store"])
async def test_health_503_names_the_failing_dependency(failing: str) -> None:
    checks = {"postgres": _ok, "object_store": _ok, failing: _down}
    response = await _get_health(checks)
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["checks"][failing] == "error: ConnectionError"
