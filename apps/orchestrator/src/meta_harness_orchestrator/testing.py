"""Test doubles for code that drives the orchestrator.

FakeRecorder is an in-memory RunRecorder, idempotent on key like the real one.
"""

from dataclasses import dataclass, field
from typing import Any

from .state import RunStatus


@dataclass
class FakeRecorder:
    events: list[tuple[str, str, dict[str, Any]]] = field(default_factory=lambda: [])
    statuses: dict[str, list[tuple[str, str | None]]] = field(default_factory=lambda: {})
    risk: dict[str, str] = field(default_factory=lambda: {})
    final: set[str] = field(default_factory=lambda: set())
    calls: int = 0
    fail_on_kind: str | None = None  # raise once when this event kind is recorded
    _keys: set[tuple[str, str]] = field(default_factory=lambda: set())

    def _first(self, run_id: str, key: str) -> bool:
        self.calls += 1
        if (run_id, key) in self._keys:
            return False
        self._keys.add((run_id, key))
        return True

    async def record(self, run_id: str, kind: str, payload: dict[str, Any], *, key: str) -> None:
        if self.fail_on_kind == kind:
            self.fail_on_kind = None
            raise ConnectionError("database went away")
        if self._first(run_id, f"event:{key}"):
            self.events.append((run_id, kind, payload))

    async def set_status(
        self, run_id: str, status: RunStatus, *, stage: str | None, key: str, final: bool = False
    ) -> None:
        if self._first(run_id, f"status:{key}"):
            self.statuses.setdefault(run_id, []).append((str(status), stage))
            if final:
                self.final.add(run_id)

    async def set_risk_class(self, run_id: str, risk_class: str, *, key: str) -> None:
        if self._first(run_id, f"risk:{key}"):
            self.risk[run_id] = risk_class

    def status(self, run_id: str) -> str:
        return self.statuses[run_id][-1][0]

    def kinds(self, run_id: str) -> list[str]:
        return [kind for rid, kind, _ in self.events if rid == run_id]

    def stages_started(self, run_id: str) -> list[tuple[str, int]]:
        return [
            (p["stage"], p["attempt"])
            for rid, kind, p in self.events
            if rid == run_id and kind == "stage.started"
        ]
