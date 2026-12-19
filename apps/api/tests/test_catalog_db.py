"""The catalogue, and runs that use it: models, agents, saved workflows,
connectors, notifications and the log reader."""

import asyncio
import json
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from meta_harness_api.config import Settings
from meta_harness_api.main import create_app

pytestmark = pytest.mark.skipif(
    not {"DATABASE_URL", "MIGRATION_DATABASE_URL"} <= os.environ.keys(),
    reason="DATABASE_URL and MIGRATION_DATABASE_URL not set",
)


@asynccontextmanager
async def running_api() -> AsyncGenerator[tuple[httpx.AsyncClient, FastAPI]]:
    app = create_app(Settings.from_env())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http,
    ):
        yield http, app


def _name(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:10]}"


async def _put(client: httpx.AsyncClient, path: str, body: dict[str, Any]) -> dict[str, Any]:
    response = await client.put(path, json=body)
    assert response.status_code == 200, response.text
    return response.json()


async def _wait(client: httpx.AsyncClient, run_id: str, *statuses: str) -> dict[str, Any]:
    run: dict[str, Any] = {}
    for _ in range(400):
        run = (await client.get(f"/runs/{run_id}")).json()
        if run["status"] in statuses:
            return run
        await asyncio.sleep(0.05)
    raise AssertionError(f"run stayed {run.get('status')}; wanted {statuses}")


async def _events(client: httpx.AsyncClient, run_id: str) -> list[dict[str, Any]]:
    return (await client.get(f"/runs/{run_id}/audit-export")).json()["events"]


def _chat_completions(model: str, text: str = "A real answer.") -> httpx.MockTransport:
    """Stands in for an OpenAI-compatible endpoint, and records what it was sent."""
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "model": model,
                "choices": [{"message": {"role": "assistant", "content": text}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4},
            },
        )

    transport = httpx.MockTransport(answer)
    transport.seen = seen  # type: ignore[attr-defined]
    return transport


async def _one_stage_workflow(client: httpx.AsyncClient, agent: str) -> str:
    name = _name("flow")
    stage = {
        "id": "draft",
        "name": "Draft",
        "kind": "agent",
        "agent": agent,
        "gate": "G1",
        "approval": "always",
    }
    await _put(client, f"/workflows/{name}", {"title": "One stage", "stages": [stage]})
    return name


async def _start(client: httpx.AsyncClient, workflow: str) -> str:
    body = {
        "tracker_key": "CAT-1",
        "project": "demo",
        "title": "Renew permits",
        "workflow": workflow,
        "ticket": {"description": "Residents renew online."},
    }
    response = await client.post("/runs", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def test_starter_content_is_there_on_first_boot() -> None:
    async with running_api() as (client, _):
        assert "stub" in {m["name"] for m in (await client.get("/models")).json()}
        agents = {a["name"] for a in (await client.get("/agents")).json()}
        assert {"business-analyst", "product-owner", "python-developer", "java-developer"} <= agents
        assert {"feature", "bugfix"} <= {w["name"] for w in (await client.get("/workflows")).json()}
        assert [h["harness"] for h in (await client.get("/harnesses")).json()] == ["stub"]


async def test_a_model_key_is_stored_sealed_and_never_returned(owner_conn: Any) -> None:
    async with running_api() as (client, _):
        name = _name("model")
        body = {
            "title": "Hosted",
            "provider": "openai_compatible",
            "model_id": "big-1",
            "base_url": "https://models.example.test/v1",
            "api_key": "sk-very-secret",
        }
        saved = await _put(client, f"/models/{name}", body)
        assert saved["has_secret"] is True and "secret" not in saved and "api_key" not in saved
        assert "sk-very-secret" not in (await client.get("/models")).text
        stored = await owner_conn.fetchval("SELECT secret FROM model WHERE name = $1", name)
        assert stored and "sk-very-secret" not in stored

        # Saving again without a key keeps it; an empty key removes it.
        del body["api_key"]
        assert (await _put(client, f"/models/{name}", body))["has_secret"] is True
        assert (await _put(client, f"/models/{name}", {**body, "api_key": ""}))[
            "has_secret"
        ] is False


async def test_testing_a_model_calls_it_with_the_stored_key() -> None:
    async with running_api() as (client, app):
        transport = _chat_completions("big-1-2026", "ready")
        app.state.model_transport = transport
        name = _name("model")
        await _put(
            client,
            f"/models/{name}",
            {
                "title": "Hosted",
                "provider": "openai_compatible",
                "model_id": "big-1",
                "base_url": "https://models.example.test/v1",
                "api_key": "sk-abc",
            },
        )

        result = (await client.post(f"/models/{name}/test")).json()

        assert result["ok"] is True and result["answered_model"] == "big-1-2026"
        (request,) = transport.seen  # type: ignore[attr-defined]
        assert str(request.url) == "https://models.example.test/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer sk-abc"


async def test_an_agent_must_name_a_known_model_skills_and_harness() -> None:
    async with running_api() as (client, _):
        base = {"title": "Dev", "executor": "model"}
        for extra in (
            {"model": "no-such"},
            {"skills": ["no-such"]},
            {"executor": "harness", "harness": "no-such"},
        ):
            response = await client.put(f"/agents/{_name('agent')}", json={**base, **extra})
            assert response.status_code == 422, response.text


async def test_a_saved_workflow_runs_its_agent_on_the_assigned_model() -> None:
    async with running_api() as (client, app):
        transport = _chat_completions("big-1", "## Intent\n\nResidents renew permits online.")
        app.state.model_transport = transport
        app.state.orchestrator._agents._transport = transport  # pyright: ignore[reportPrivateUsage]
        model, skill, agent = _name("model"), _name("skill"), _name("agent")
        await _put(
            client,
            f"/models/{model}",
            {
                "title": "Hosted",
                "provider": "openai_compatible",
                "model_id": "big-1",
                "base_url": "https://models.example.test/v1",
                "api_key": "sk-abc",
            },
        )
        await _put(client, f"/skills/{skill}", {"title": "Stories", "content": "Write stories."})
        await _put(
            client,
            f"/agents/{agent}",
            {"title": "Analyst", "role": "You clarify intent.", "model": model, "skills": [skill]},
        )
        workflow = await _one_stage_workflow(client, agent)

        run_id = await _start(client, workflow)
        await _wait(client, run_id, "awaiting_approval")

        packet = (await client.get(f"/runs/{run_id}/approval")).json()
        assert packet["artefact"]["output"].startswith("## Intent")
        assert packet["gate"]["passed"] is True
        sent = json.loads(transport.seen[0].content)  # type: ignore[attr-defined]
        system, user = (m["content"] for m in sent["messages"])
        assert "You are Analyst." in system and "Write stories." in system
        assert "CAT-1" in user and "Residents renew online." in user
        (call,) = [e["payload"] for e in await _events(client, run_id) if e["kind"] == "model.call"]
        assert call["agent"] == agent and call["answered_model"] == "big-1"
        assert call["usage"] == {"input_tokens": 12, "output_tokens": 4}
        (output,) = (await client.get(f"/runs/{run_id}/outputs")).json()
        assert output["stage"] == "draft" and "Write stories." in output["system_prompt"]
        lane = (await client.get(f"/runs/{run_id}/workflow")).json()
        assert [s["id"] for s in lane["stages"]] == ["draft"]


async def test_a_turn_answered_by_another_model_fails_the_stage() -> None:
    async with running_api() as (client, app):
        transport = _chat_completions("some-other-model")
        app.state.orchestrator._agents._transport = transport  # pyright: ignore[reportPrivateUsage]
        model, agent = _name("model"), _name("agent")
        await _put(
            client,
            f"/models/{model}",
            {"title": "Hosted", "provider": "openai_compatible", "model_id": "big-1"},
        )
        await _put(client, f"/agents/{agent}", {"title": "Analyst", "model": model})
        run_id = await _start(client, await _one_stage_workflow(client, agent))

        await _wait(client, run_id, "failed")

        (call,) = [e["payload"] for e in await _events(client, run_id) if e["kind"] == "model.call"]
        assert call["model_matches"] is False


async def test_a_model_that_cannot_be_reached_fails_the_run_with_the_reason() -> None:
    async with running_api() as (client, app):
        refuse = httpx.MockTransport(lambda request: httpx.Response(401, text="bad key"))
        app.state.orchestrator._agents._transport = refuse  # pyright: ignore[reportPrivateUsage]
        model, agent = _name("model"), _name("agent")
        await _put(
            client,
            f"/models/{model}",
            {"title": "Hosted", "provider": "openai_compatible", "model_id": "big-1"},
        )
        await _put(client, f"/agents/{agent}", {"title": "Analyst", "model": model})
        run_id = await _start(client, await _one_stage_workflow(client, agent))

        await _wait(client, run_id, "failed")

        (call,) = [e["payload"] for e in await _events(client, run_id) if e["kind"] == "model.call"]
        assert "401" in call["error"]


async def test_editing_a_workflow_leaves_a_started_run_on_its_definition() -> None:
    async with running_api() as (client, _):
        agent = _name("agent")
        await _put(client, f"/agents/{agent}", {"title": "Analyst", "model": "stub"})
        workflow = await _one_stage_workflow(client, agent)
        run_id = await _start(client, workflow)
        await _wait(client, run_id, "awaiting_approval")

        two = [
            {"id": "draft", "kind": "agent", "agent": agent, "approval": "always"},
            {"id": "extra", "kind": "tool"},
        ]
        await _put(client, f"/workflows/{workflow}", {"stages": two})
        decision = {"approval_id": "draft:1", "decision": "approve", "actor": "a"}
        assert (await client.post(f"/runs/{run_id}/approval", json=decision)).status_code == 202
        await _wait(client, run_id, "completed")

        started = [
            e["payload"]["stage"]
            for e in await _events(client, run_id)
            if e["kind"] == "stage.started"
        ]
        assert started == ["draft"]


async def test_a_workflow_must_be_valid_and_name_known_agents() -> None:
    async with running_api() as (client, _):
        bad_agent = {"stages": [{"id": "a", "kind": "agent", "agent": "nobody"}]}
        assert (await client.put(f"/workflows/{_name('w')}", json=bad_agent)).status_code == 422
        duplicate = {"stages": [{"id": "a", "kind": "rule"}, {"id": "a", "kind": "rule"}]}
        assert (await client.put(f"/workflows/{_name('w')}", json=duplicate)).status_code == 422
        assert (await client.put("/workflows/Not A Slug", json=duplicate)).status_code == 422
        unknown = {"tracker_key": "X-1", "project": "demo", "workflow": "no-such"}
        assert (await client.post("/runs", json=unknown)).status_code == 422


def _outside_world(posted: list[dict[str, Any]]) -> httpx.MockTransport:
    def answer(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://api.github.com/user":
            assert request.headers["authorization"] == "Bearer ghp_token"
            return httpx.Response(200, json={"login": "octo"})
        if url.endswith("/rest/api/3/issue/PERM-7?fields=summary,description"):
            doc = {
                "type": "doc",
                "content": [
                    {"type": "paragraph", "content": [{"type": "text", "text": "Renew online."}]}
                ],
            }
            return httpx.Response(
                200, json={"key": "PERM-7", "fields": {"summary": "Renewals", "description": doc}}
            )
        if url == "https://hooks.slack.test/services/T/B/x":
            posted.append(json.loads(request.content))
            return httpx.Response(200, text="ok")
        return httpx.Response(404)

    return httpx.MockTransport(answer)


async def test_connectors_keep_their_token_test_it_and_read_tickets() -> None:
    async with running_api() as (client, app):
        app.state.connector_transport = _outside_world([])
        github, jira = _name("github"), _name("jira")
        saved = await _put(
            client,
            f"/connectors/{github}",
            {"title": "GitHub", "kind": "github", "secret": "ghp_token"},
        )
        assert saved["has_secret"] is True and "ghp_token" not in json.dumps(saved)
        tested = (await client.post(f"/connectors/{github}/test")).json()
        assert tested == {"ok": True, "detail": "signed in as octo"}

        await _put(
            client,
            f"/connectors/{jira}",
            {
                "title": "Jira",
                "kind": "jira",
                "secret": "token",
                "config": {"base_url": "https://acme.atlassian.test", "email": "a@example.test"},
            },
        )
        ticket = (await client.get(f"/connectors/{jira}/ticket", params={"key": "PERM-7"})).json()
        assert ticket["title"] == "Renewals" and ticket["description"] == "Renew online."
        assert ticket["url"] == "https://acme.atlassian.test/browse/PERM-7"

        no_token = _name("ado")
        await _put(client, f"/connectors/{no_token}", {"title": "ADO", "kind": "azure_devops"})
        failed = (await client.post(f"/connectors/{no_token}/test")).json()
        assert failed["ok"] is False and "organization_url" in failed["detail"]


async def test_a_waiting_approval_is_announced_once_through_slack() -> None:
    async with running_api() as (client, app):
        posted: list[dict[str, Any]] = []
        app.state.connector_transport = _outside_world(posted)
        slack = _name("slack")
        await _put(
            client,
            f"/connectors/{slack}",
            {
                "title": "Slack",
                "kind": "slack",
                "secret": "https://hooks.slack.test/services/T/B/x",
            },
        )
        try:
            agent = _name("agent")
            await _put(client, f"/agents/{agent}", {"title": "Analyst", "model": "stub"})
            run_id = await _start(client, await _one_stage_workflow(client, agent))
            await _wait(client, run_id, "awaiting_approval")
            for _ in range(100):
                if posted:
                    break
                await asyncio.sleep(0.05)
        finally:
            await client.delete(f"/connectors/{slack}")

        assert len(posted) == 1
        assert "CAT-1" in posted[0]["text"] and "waiting for a decision" in posted[0]["text"]


async def test_logs_can_be_filtered_by_run_kind_and_text() -> None:
    async with running_api() as (client, _):
        agent = _name("agent")
        await _put(client, f"/agents/{agent}", {"title": "Analyst", "model": "stub"})
        run_id = await _start(client, await _one_stage_workflow(client, agent))
        await _wait(client, run_id, "awaiting_approval")

        everything = (await client.get("/logs", params={"run_id": run_id})).json()["events"]
        assert everything[0]["seq"] > everything[-1]["seq"]  # newest first
        assert everything[0]["tracker_key"] == "CAT-1"
        calls = (await client.get("/logs", params={"run_id": run_id, "kind": "model."})).json()
        assert [e["kind"] for e in calls["events"]] == ["model.call"]
        found = (await client.get("/logs", params={"run_id": run_id, "q": agent})).json()["events"]
        assert found and all(agent in json.dumps(e["payload"]) for e in found)
        page = (await client.get("/logs", params={"run_id": run_id, "limit": 2})).json()
        assert len(page["events"]) == 2 and page["next_before"] == page["events"][-1]["seq"]
        assert "model.call" in (await client.get("/logs/kinds")).json()
        changes = (await client.get("/logs", params={"kind": "catalog.", "q": agent})).json()
        assert changes["events"][0]["payload"]["action"] == "saved"


async def _hosted_model(client: httpx.AsyncClient, api_key: str | None = "sk-shared") -> str:
    name = _name("model")
    body: dict[str, Any] = {
        "title": "Hosted",
        "provider": "openai_compatible",
        "model_id": "big-1",
        "base_url": "https://models.example.test/v1",
    }
    if api_key is not None:
        body["api_key"] = api_key
    await _put(client, f"/models/{name}", body)
    return name


async def test_a_run_uses_the_key_held_for_the_person_who_started_it(owner_conn: Any) -> None:
    async with running_api() as (client, app):
        transport = _chat_completions("big-1")
        app.state.model_transport = transport
        app.state.orchestrator._agents._transport = transport  # pyright: ignore[reportPrivateUsage]
        model, agent = await _hosted_model(client), _name("agent")
        await _put(client, f"/agents/{agent}", {"title": "Analyst", "model": model})
        workflow = await _one_stage_workflow(client, agent)
        dana, sam = f"{_name('dana')}@example.test", f"{_name('sam')}@example.test"
        group = _name("payments")
        await _put(client, f"/people/{dana}", {"role": "developer", "groups": [group]})
        await _put(client, f"/people/{sam}", {"role": "developer"})
        for scope, subject, key in (
            ("role", "Developer", "sk-role"),
            ("group", group, "sk-group"),
        ):
            body = {"scope": scope, "subject": subject, "api_key": key, "label": "team budget"}
            await _put(client, f"/models/{model}/keys", body)

        async def run_as(person: str | None) -> tuple[str, dict[str, Any]]:
            before = len(transport.seen)  # type: ignore[attr-defined]
            body = {"tracker_key": "KEY-1", "project": "demo", "workflow": workflow, "ticket": {}}
            if person:
                body["started_by"] = person
            run_id = (await client.post("/runs", json=body)).json()["id"]
            await _wait(client, run_id, "awaiting_approval")
            (request,) = transport.seen[before:]  # type: ignore[attr-defined]
            events = await _events(client, run_id)
            (call,) = [e["payload"] for e in events if e["kind"] == "model.call"]
            assert "sk-" not in json.dumps(events)
            return request.headers["authorization"], call

        # A group key is narrower than a role key; a person outside the group gets the role's.
        auth, call = await run_as(dana)
        assert auth == "Bearer sk-group" and call["key_scope"] == f"group:{group}"
        auth, call = await run_as(sam)
        assert auth == "Bearer sk-role" and call["key_scope"] == "role:Developer"
        # Nobody named, or somebody with no key of their own: the shared key.
        auth, call = await run_as(None)
        assert auth == "Bearer sk-shared" and call["key_scope"] == "shared"
        auth, call = await run_as("visitor@example.test")
        assert auth == "Bearer sk-shared" and call["key_scope"] == "shared"

        # A key for the person herself wins over both, and the test call can prove it.
        mine = {"scope": "person", "subject": dana.upper(), "api_key": "sk-dana"}
        await _put(client, f"/models/{model}/keys", mine)
        result = (await client.post(f"/models/{model}/test", json={"as_person": dana})).json()
        assert result["ok"] is True and result["key_scope"] == f"person:{dana.upper()}"
        assert transport.seen[-1].headers["authorization"] == "Bearer sk-dana"  # type: ignore[attr-defined]

        # Keys are listed without their value, stored sealed, and can be removed.
        listed = await client.get(f"/models/{model}/keys")
        assert "sk-" not in listed.text and len(listed.json()) == 3
        stored = await owner_conn.fetch("SELECT secret FROM model_key WHERE model = $1", model)
        assert all("sk-" not in row["secret"] for row in stored)
        models = {m["name"]: m for m in (await client.get("/models")).json()}
        assert models[model]["scoped_keys"] == 3
        key_id = next(k["id"] for k in listed.json() if k["scope"] == "person")
        assert (await client.delete(f"/models/{model}/keys/{key_id}")).status_code == 204
        result = (await client.post(f"/models/{model}/test", json={"as_person": dana})).json()
        assert result["key_scope"] == f"group:{group}"


async def test_a_self_hosted_model_needs_no_key_and_lists_what_it_serves() -> None:
    async with running_api() as (client, app):
        seen: list[httpx.Request] = []

        def answer(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "qwen3"}, {"id": "llama4"}]})
            body = {"model": "llama4", "choices": [{"message": {"content": "ready"}}]}
            return httpx.Response(200, json=body)

        app.state.model_transport = httpx.MockTransport(answer)
        found = await client.post("/models/discover", json={"base_url": "http://gpu-box:11434/v1"})
        assert found.json() == {"ok": True, "models": ["llama4", "qwen3"]}

        name = _name("model")
        body = {
            "title": "Local",
            "provider": "openai_compatible",
            "model_id": "llama4",
            "base_url": "http://gpu-box:11434/v1",
            "settings": {"preset": "ollama"},
        }
        await _put(client, f"/models/{name}", body)
        result = (await client.post(f"/models/{name}/test")).json()
        assert result["ok"] is True and result["answered_model"] == "llama4"
        assert all("authorization" not in request.headers for request in seen)


async def test_a_gateway_virtual_key_is_sent_as_the_bearer_token_and_lists_its_models() -> None:
    async with running_api() as (client, app):
        seen: list[httpx.Request] = []

        def answer(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            if request.headers.get("authorization") != "Bearer sk-virtual-1":
                return httpx.Response(401, json={"error": "no"})
            return httpx.Response(200, json={"data": [{"id": "team-fast"}]})

        app.state.model_transport = httpx.MockTransport(answer)
        name = await _hosted_model(client, "sk-virtual-1")
        # With no key typed, discovery uses the saved model's key.
        body = {"base_url": "http://gateway:4000", "model": name}
        assert (await client.post("/models/discover", json=body)).json()["models"] == ["team-fast"]
        refused = (await client.post("/models/discover", json={**body, "api_key": "sk-x"})).json()
        assert refused == {"ok": False, "error": "the endpoint answered 401", "models": []}
        assert str(seen[0].url) == "http://gateway:4000/models"
