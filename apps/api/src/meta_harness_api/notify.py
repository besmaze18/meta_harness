"""Tells people, through Slack connectors, that a run is waiting for them.

A message is a write to an outside system, so it is recorded in `side_effect`
before it is sent and never sent twice (invariant 11). A failed send is logged
and does not stop the run.
"""

import logging
from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx

from meta_harness_runner.store import SideEffects

from . import connectors
from .crypto import Vault
from .db import Pool

logger = logging.getLogger(__name__)


class ApprovalNotifier:
    def __init__(
        self,
        pool: Pool,
        vault: Vault,
        transport: Callable[[], httpx.AsyncBaseTransport | None],
    ) -> None:
        self._pool = pool
        self._vault = vault
        self._transport = transport
        self._effects = SideEffects(pool)

    async def on_event(self, run_id: str, kind: str, payload: dict[str, Any]) -> None:
        if kind != "approval.requested":
            return
        try:
            await self._notify(run_id, payload)
        except Exception:
            logger.exception("could not send approval notifications for run %s", run_id)

    async def _notify(self, run_id: str, payload: dict[str, Any]) -> None:
        rows = await self._pool.fetch("SELECT * FROM connector WHERE kind = 'slack'")
        if not rows:
            return
        run = await self._pool.fetchrow(
            "SELECT tracker_key, title FROM run WHERE id = $1", UUID(run_id)
        )
        text = (
            f"{run['tracker_key']} ({run['title'] or 'untitled'}) is waiting for a decision "
            f"at {payload['stage']}, attempt {payload['attempt']}."
        )
        for row in rows:
            if row["config"].get("notify_approvals") is False or not row["secret"]:
                continue
            key = f"notify:{run_id}:{payload['approval_id']}:{row['name']}"
            if not await self._effects.begin(key, run_id, "slack_message", row["name"]):
                continue
            connection = connectors.Connection(
                "slack", row["config"], self._vault.open(row["secret"])
            )
            try:
                await connectors.post_message(connection, text, self._transport())
            except connectors.ConnectorError as problem:
                logger.warning("slack connector %s: %s", row["name"], problem)
                continue
            await self._effects.done(key, {"approval_id": payload["approval_id"]})
