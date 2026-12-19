"""Harness adapters. Each tells the runner how to drive one harness in a
sandbox and publishes a capability record (ARCHITECTURE section 6)."""

import json
import shutil
from pathlib import Path
from typing import Protocol

from meta_harness_contract import CapabilityRecord, ExecutorRequest, Usage


class HarnessAdapter(Protocol):
    capability: CapabilityRecord

    def install(self, harness_dir: Path) -> None:
        """Put what the harness needs into the directory mounted at /harness."""
        ...

    def argv(self, request: ExecutorRequest) -> list[str]:
        """The command to run; "{harness}" and other mount names are filled in."""
        ...

    def models_used(self, transcript: str) -> list[str]:
        """The model that answered each turn, read from the transcript."""
        ...

    def usage(self, transcript: str) -> Usage: ...


class StubAdapter:
    capability = CapabilityRecord(
        harness="stub",
        model_access="none",
        accepted_models=[],
        drive_modes=["headless"],
        kit_format="none",
    )

    def install(self, harness_dir: Path) -> None:
        shutil.copyfile(
            Path(__file__).with_name("stub_harness.py"), harness_dir / "stub_harness.py"
        )

    def argv(self, request: ExecutorRequest) -> list[str]:
        return ["python3", "{harness}/stub_harness.py"]

    def models_used(self, transcript: str) -> list[str]:
        models: list[str] = []
        for line in transcript.splitlines():
            try:
                model = json.loads(line).get("model")
            except (ValueError, AttributeError):
                continue
            if isinstance(model, str):
                models.append(model)
        return models

    def usage(self, transcript: str) -> Usage:
        return Usage(source="harness_reported", tokens=0, cost=0.0)


ADAPTERS: dict[str, HarnessAdapter] = {"stub": StubAdapter()}
