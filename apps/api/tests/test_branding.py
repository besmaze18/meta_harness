from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from meta_harness_api.branding import load_branding
from meta_harness_api.config import Settings
from meta_harness_api.main import create_app


async def _branding(path: Path) -> dict[str, object]:
    settings = replace(Settings.from_env(), branding_file=str(path))
    transport = httpx.ASGITransport(app=create_app(settings, checks={}))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return (await client.get("/branding")).json()


async def test_a_second_branding_file_rebrands_with_no_code_change(tmp_path: Path) -> None:
    file = tmp_path / "branding.yaml"
    file.write_text('name: Citizen Delivery Hub\nlogo_text: CD\ncolours:\n  primary: "#aa3300"\n')
    body = await _branding(file)
    assert body["name"] == "Citizen Delivery Hub"
    assert body["logo_text"] == "CD"
    assert body["colours"]["primary"] == "#aa3300"  # type: ignore[index]
    assert body["colours"]["accent"] == "#6b7280"  # type: ignore[index]


async def test_missing_file_gives_neutral_defaults(tmp_path: Path) -> None:
    assert (await _branding(tmp_path / "absent.yaml"))["name"] == "Control Plane"


def test_a_colour_that_is_not_hex_is_refused(tmp_path: Path) -> None:
    file = tmp_path / "branding.yaml"
    file.write_text('colours:\n  primary: "red; background: url(x)"\n')
    with pytest.raises(ValidationError):
        load_branding(file)
