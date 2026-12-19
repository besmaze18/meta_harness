"""T03 through the API, on Postgres with the asyncpg checkpoint saver.

Skipped unless the database URLs are set.
"""

import asyncio
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest

from meta_harness_api.config import Settings
from meta_harness_api.main import create_app
from meta_harness_api.recorder import LedgerRecorder

pytestmark = pytest.mark.skipif(
    not {"DATABASE_URL", "MIGRATION_DATABASE_URL"} <= os.environ.keys(),
    reason="DATABASE_URL and MIGRATION_DATABASE_URL not set",
)

STAGES = ["intake", "intent", "spec", "build", "review", "test", "deploy"]


@asynccontextmanager
async def running_api() -> AsyncGenerator[httpx.AsyncClient]:
    """One api process: its lifespan starts and stops the orchestrator."""
    app = create_app(Settings.from_env())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http,
    ):
        yield http


async def _start(client: httpx.AsyncClient, ticket: dict[str, Any] | None = None) -> str:
    response = await client.post(
        "/runs", json={"tracker_key": "DEMO-7", "project": "demo", "ticket": ticket or {}}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _wait(client: httpx.AsyncClient, run_id: str, *statuses: str) -> dict[str, Any]:
    """Poll until the run reaches one of the statuses."""
    run: dict[str, Any] = {}
    for _ in range(1200):  # Build runs in a real sandbox, which takes seconds
        run = (await client.get(f"/runs/{run_id}")).json()
        if run["status"] in statuses:
            return run
        await asyncio.sleep(0.05)
    raise AssertionError(f"run stayed {run.get('status')}; wanted {statuses}")


async def _wait_for_approval(client: httpx.AsyncClient, run_id: str, approval_id: str) -> None:
    for _ in range(1200):
        response = await client.get(f"/runs/{run_id}/approval")
        if response.status_code == 200 and response.json()["approval_id"] == approval_id:
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"approval {approval_id} never became pending")


async def _decide(
    client: httpx.AsyncClient, run_id: str, approval_id: str, decision: str, comment: str = ""
) -> httpx.Response:
    return await client.post(
        f"/runs/{run_id}/approval",
        json={
            "approval_id": approval_id,
            "decision": decision,
            "actor": "approver@example.test",
            "comment": comment,
        },
    )


async def _events(client: httpx.AsyncClient, run_id: str) -> list[dict[str, Any]]:
    export = (await client.get(f"/runs/{run_id}/audit-export")).json()
    assert export["chain"]["valid"], export["chain"]
    return export["events"]


def _started(events: list[dict[str, Any]]) -> list[tuple[str, int]]:
    return [
        (e["payload"]["stage"], e["payload"]["attempt"])
        for e in events
        if e["kind"] == "stage.started"
    ]


async def test_run_pauses_at_intent_approval_resumes_on_approve_and_reaches_deploy() -> None:
    async with running_api() as client:
        run_id = await _start(client)
        run = await _wait(client, run_id, "awaiting_approval")
        assert run["current_stage"] == "intent" and run["risk_class"] == "R1"

        packet = (await client.get(f"/runs/{run_id}/approval")).json()
        assert packet["approval_id"] == "intent:1"
        assert packet["gate"] == {"gate": "G1", "passed": True, "evidence_uri": None}

        assert (await _decide(client, run_id, "intent:1", "approve")).status_code == 202
        await _wait_for_approval(client, run_id, "review:1")
        assert (await _decide(client, run_id, "review:1", "approve")).status_code == 202
        await _wait_for_approval(client, run_id, "deploy:1")
        assert (await client.get(f"/runs/{run_id}")).json()["current_stage"] == "deploy"
        assert (await _decide(client, run_id, "deploy:1", "approve")).status_code == 202

        run = await _wait(client, run_id, "completed")
        export = (await client.get(f"/runs/{run_id}/audit-export")).json()
        events = export["events"]
        assert [s for s, _ in _started(events)] == STAGES
        assert [e["payload"]["gate"] for e in events if e["kind"] == "gate.result"] == [
            None, "G1", "G3", "G4", "G5", "G6", "G7",
        ]  # fmt: skip
        decided = [e["payload"] for e in events if e["kind"] == "approval.decided"]
        assert [(d["stage"], d["decision"], d["actor"]) for d in decided] == [
            ("intent", "approve", "approver@example.test"),
            ("review", "approve", "approver@example.test"),
            ("deploy", "approve", "approver@example.test"),
        ]
        # The finished run is sealed and anchored on the global chain.
        assert export["chain"]["valid"] and export["anchor"]["payload"]["run_id"] == run_id
        assert events[-1]["payload"]["to"] == "completed"
        assert (await client.get(f"/runs/{run_id}/approval")).status_code == 404


async def test_request_changes_reruns_the_stage_and_asks_again() -> None:
    async with running_api() as client:
        run_id = await _start(client)
        await _wait_for_approval(client, run_id, "intent:1")
        response = await _decide(client, run_id, "intent:1", "request_changes", "Name the users.")
        assert response.status_code == 202
        await _wait_for_approval(client, run_id, "intent:2")
        events = await _events(client, run_id)
        assert _started(events) == [("intake", 1), ("intent", 1), ("intent", 2)]
        rerun = [e for e in events if e["kind"] == "stage.started"][-1]
        assert rerun["payload"]["feedback"] == "Name the users."


async def test_send_upstream_returns_to_the_previous_stage() -> None:
    async with running_api() as client:
        run_id = await _start(client)
        await _wait_for_approval(client, run_id, "intent:1")
        await _decide(client, run_id, "intent:1", "approve")
        await _wait_for_approval(client, run_id, "review:1")
        await _decide(client, run_id, "review:1", "send_upstream", "Build misses the spec.")
        await _wait_for_approval(client, run_id, "review:2")
        assert _started(await _events(client, run_id))[-3:] == [
            ("review", 1),
            ("build", 2),
            ("review", 2),
        ]


async def test_reject_ends_the_run_and_seals_its_ledger() -> None:
    async with running_api() as client:
        run_id = await _start(client)
        await _wait_for_approval(client, run_id, "intent:1")
        await _decide(client, run_id, "intent:1", "reject", "Out of scope.")
        await _wait(client, run_id, "rejected")
        export = (await client.get(f"/runs/{run_id}/audit-export")).json()
        assert export["chain"]["valid"] and export["anchor"] is not None
        assert _started(export["events"]) == [("intake", 1), ("intent", 1)]
        again = await _decide(client, run_id, "intent:1", "approve")
        assert again.status_code == 409


async def test_an_r2_ticket_needs_spec_approval_too() -> None:
    async with running_api() as client:
        run_id = await _start(client, {"risk_class": "R2"})
        await _wait_for_approval(client, run_id, "intent:1")
        await _decide(client, run_id, "intent:1", "approve")
        await _wait_for_approval(client, run_id, "spec:1")
        assert (await client.get(f"/runs/{run_id}")).json()["risk_class"] == "R2"


async def test_decisions_that_do_not_fit_are_refused() -> None:
    async with running_api() as client:
        run_id = await _start(client)
        await _wait_for_approval(client, run_id, "intent:1")
        stale = await _decide(client, run_id, "intent:9", "approve")
        assert stale.status_code == 409 and "intent:1" in stale.json()["detail"]
        no_comment = await _decide(client, run_id, "intent:1", "reject")
        assert no_comment.status_code == 422
        unknown = await _decide(client, run_id, "intent:1", "maybe")
        assert unknown.status_code == 422
        # None of that moved the run.
        assert (await client.get(f"/runs/{run_id}/approval")).json()["approval_id"] == "intent:1"


async def test_two_decisions_at_once_are_applied_once() -> None:
    async with running_api() as client:
        run_id = await _start(client)
        await _wait_for_approval(client, run_id, "intent:1")
        first, second = await asyncio.gather(
            _decide(client, run_id, "intent:1", "approve"),
            _decide(client, run_id, "intent:1", "reject", "No."),
        )
        assert sorted([first.status_code, second.status_code]) == [202, 409]
        if first.status_code == 202:
            await _wait_for_approval(client, run_id, "review:1")
        else:
            await _wait(client, run_id, "rejected")
        decided = [e for e in await _events(client, run_id) if e["kind"] == "approval.decided"]
        assert len(decided) == 1
        assert decided[0]["payload"]["decision"] == (
            "approve" if first.status_code == 202 else "reject"
        )


async def test_a_run_created_without_starting_can_be_started_later() -> None:
    async with running_api() as client:
        body = {"tracker_key": "DEMO-8", "project": "demo", "ticket": {}, "start": False}
        run_id = (await client.post("/runs", json=body)).json()["id"]
        assert (await client.get(f"/runs/{run_id}/approval")).status_code == 404
        assert (await client.post(f"/runs/{run_id}/start")).status_code == 202
        await _wait_for_approval(client, run_id, "intent:1")
        assert (await client.post(f"/runs/{run_id}/start")).status_code == 409


async def test_a_paused_run_survives_a_restart() -> None:
    """Stop the api while a run waits for approval; a new process resumes it."""
    async with running_api() as first:
        run_id = await _start(first)
        await _wait_for_approval(first, run_id, "intent:1")
        before = await _events(first, run_id)

    async with running_api() as second:
        packet = (await second.get(f"/runs/{run_id}/approval")).json()
        assert packet["approval_id"] == "intent:1"
        assert (await _decide(second, run_id, "intent:1", "approve")).status_code == 202
        await _wait_for_approval(second, run_id, "review:1")
        after = await _events(second, run_id)
        assert after[: len(before)] == before  # nothing rewritten or repeated
        assert [s for s, _ in _started(after)] == STAGES[:5]


async def test_a_run_that_died_mid_stage_is_recovered_on_restart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The process fails while writing a gate result; the next one finishes the stage."""
    real_record = LedgerRecorder.record
    failed: list[str] = []

    async def record_failing_once(
        self: LedgerRecorder, run_id: str, kind: str, payload: dict[str, Any], *, key: str
    ) -> None:
        if kind == "gate.result" and not failed:
            failed.append(run_id)
            raise ConnectionError("database went away")
        await real_record(self, run_id, kind, payload, key=key)

    monkeypatch.setattr(LedgerRecorder, "record", record_failing_once)
    async with running_api() as first:
        run_id = await _start(first)
        await _wait(first, run_id, "error")

    async with running_api() as second:
        await _wait_for_approval(second, run_id, "intent:1")
        events = await _events(second, run_id)
        kinds = [e["kind"] for e in events]
        assert _started(events) == [("intake", 1), ("intent", 1)]
        assert kinds.count("workflow.started") == 1
        assert kinds.count("stage.completed") == 2
        statuses = [e["payload"]["to"] for e in events if e["kind"] == "run.status_changed"]
        assert statuses[:4] == ["created", "running", "running", "error"]
        assert statuses[-1] == "awaiting_approval"


async def test_a_run_reports_the_lane_it_follows() -> None:
    async with running_api() as client:
        run_id = await _start(client)
        lane = (await client.get(f"/runs/{run_id}/workflow")).json()
        assert lane["name"] == "feature"
        assert [s["id"] for s in lane["stages"]] == STAGES
        by_id = {s["id"]: s for s in lane["stages"]}
        assert by_id["intent"]["approval"] == "always"
        assert by_id["intent"]["agent"] == "business-analyst"
        assert by_id["spec"]["approval"] == {"risk_classes": ["R2"]}
        assert "approval" not in by_id["build"] and by_id["build"]["gate"] == "G4"


async def test_the_inbox_lists_runs_waiting_on_a_person_and_drops_decided_ones() -> None:
    async with running_api() as client:
        run_id = await _start(client)
        await _wait_for_approval(client, run_id, "intent:1")
        inbox = (await client.get("/approvals")).json()
        mine = [item for item in inbox if item["run"]["id"] == run_id]
        assert len(mine) == 1 and mine[0]["packet"]["approval_id"] == "intent:1"
        assert mine[0]["run"]["tracker_key"] == "DEMO-7"

        await _decide(client, run_id, "intent:1", "reject", "No.")
        await _wait(client, run_id, "rejected")
        inbox = (await client.get("/approvals")).json()
        assert run_id not in [item["run"]["id"] for item in inbox]
