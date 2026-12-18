"""Product name, logo and colours, read from the factory's branding.yaml (FR-19)."""

import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, field_validator

_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")


class Colours(BaseModel):
    # Neutral greys: an instance with no branding file shows no client's colours.
    primary: str = "#374151"
    accent: str = "#6b7280"
    background: str = "#f5f6f8"
    text: str = "#1b1f24"

    @field_validator("*")
    @classmethod
    def _hex(cls, value: str) -> str:
        if not _COLOUR.match(value):
            raise ValueError("colours are six-digit hex values such as #1f4e79")
        return value


class Branding(BaseModel):
    name: str = "Control Plane"
    logo_text: str = "CP"
    colours: Colours = Colours()


def load_branding(path: Path) -> Branding:
    """A missing file gives the neutral defaults; an invalid one is an error."""
    if not path.is_file():
        return Branding()
    data: Any = yaml.safe_load(path.read_text()) or {}
    return Branding.model_validate(data)
