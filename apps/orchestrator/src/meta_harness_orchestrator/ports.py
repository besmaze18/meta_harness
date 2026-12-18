"""Ports the orchestrator needs from the control plane (invariant 3)."""

from typing import Any, Protocol

from .state import RunStatus


class RunRecorder(Protocol):
    """Writes run records and ledger events.

    Every method is idempotent on `key`: a node that runs twice after a restart
    records once (invariant 6).
    """

    async def record(self, run_id: str, kind: str, payload: dict[str, Any], *, key: str) -> None:
        """Append one ledger event to the run's chain."""
        ...

    async def set_status(
        self, run_id: str, status: RunStatus, *, stage: str | None, key: str, final: bool = False
    ) -> None:
        """Update the run's status and current stage, and ledger the change.

        `final` ends the run: its ledger chain is sealed and anchored.
        """
        ...

    async def set_risk_class(self, run_id: str, risk_class: str, *, key: str) -> None:
        """Store the computed risk class on the run, and ledger it."""
        ...
