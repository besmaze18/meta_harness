"""The catalogue api: models, skills, agents, workflows and connectors.

Credentials go in and never come out: a row reports only whether one is
stored. Every change is ledgered on the `catalog` chain (invariant 5).
"""

import time
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from meta_harness_orchestrator import parse_workflow
from meta_harness_runner.adapters import ADAPTERS

from . import connectors, ledger, llm
from .agent_runtime import target_of
from .crypto import Vault
from .db import Conn, Pool, Record
from .model_keys import choose_key

router = APIRouter()

CATALOG_CHAIN = "catalog"
SLUG = r"^[a-z][a-z0-9-]{0,62}$"


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelBody(_Body):
    title: str = Field(min_length=1, max_length=200)
    provider: Literal["stub", "anthropic", "openai_compatible", "bedrock"]
    model_id: str = Field(min_length=1, max_length=300)
    base_url: str | None = Field(default=None, max_length=500)
    # Absent keeps the stored key, an empty string removes it.
    api_key: str | None = Field(default=None, max_length=4000)
    settings: dict[str, Any] = Field(default_factory=dict)


class ModelKeyBody(_Body):
    scope: Literal["person", "group", "role"]
    subject: str = Field(min_length=1, max_length=200)
    label: str = Field(default="", max_length=200)
    api_key: str = Field(min_length=1, max_length=4000)


class ModelTestBody(_Body):
    as_person: str | None = Field(default=None, max_length=200)


class DiscoverBody(_Body):
    base_url: str = Field(min_length=1, max_length=500)
    api_key: str | None = Field(default=None, max_length=4000)
    model: str | None = None  # use this saved model's shared key when no key is given


class PersonBody(_Body):
    title: str = Field(default="", max_length=200)
    role: str = Field(default="", max_length=200)
    groups: list[str] = Field(default_factory=list, max_length=50)


class SkillBody(_Body):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=1000)
    content: str = Field(default="", max_length=100_000)


class AgentBody(_Body):
    title: str = Field(min_length=1, max_length=200)
    role: str = Field(default="", max_length=2000)
    instructions: str = Field(default="", max_length=100_000)
    executor: Literal["model", "harness"] = "model"
    harness: str | None = None
    model: str | None = None
    skills: list[str] = Field(default_factory=list)


class ConnectorBody(_Body):
    title: str = Field(min_length=1, max_length=200)
    kind: Literal["github", "jira", "slack", "azure_devops"]
    config: dict[str, Any] = Field(default_factory=dict)
    secret: str | None = Field(default=None, max_length=4000)


def _pool(request: Request) -> Pool:
    return request.app.state.pool


def _vault(request: Request) -> Vault:
    return request.app.state.vault


def _slug(name: str) -> str:
    import re

    if not re.match(SLUG, name):
        raise HTTPException(
            status_code=422, detail="a name is lower-case letters, digits and hyphens"
        )
    return name


def _public(row: Record) -> dict[str, Any]:
    """A row for the api: the credential becomes a yes or no."""
    body = dict(row)
    if "secret" in body:
        body["has_secret"] = body.pop("secret") is not None
    return body


async def _changed(conn: Conn, kind: str, name: str, action: str) -> None:
    await ledger.append(
        conn,
        chain_id=CATALOG_CHAIN,
        run_id=None,
        kind="catalog.changed",
        payload={"type": kind, "name": name, "action": action},
    )


async def _list(request: Request, table: str) -> list[dict[str, Any]]:
    rows = await _pool(request).fetch(f"SELECT * FROM {table} ORDER BY name")
    return [_public(r) for r in rows]


async def _delete(request: Request, table: str, name: str) -> None:
    async with _pool(request).acquire() as conn, conn.transaction():
        done = await conn.execute(f"DELETE FROM {table} WHERE name = $1", name)
        if done.endswith(" 0"):
            raise HTTPException(status_code=404, detail=f"no {table} named {name}")
        await _changed(conn, table, name, "deleted")


def _sealed(request: Request, given: str | None, stored: str | None) -> str | None:
    if given is None:
        return stored
    return _vault(request).seal(given) if given else None


# ---- models


@router.get("/models")
async def list_models(request: Request) -> list[dict[str, Any]]:
    rows = await _pool(request).fetch(
        "SELECT m.*, (SELECT count(*) FROM model_key k WHERE k.model = m.name) AS scoped_keys "
        "FROM model m ORDER BY m.name"
    )
    return [_public(r) for r in rows]


@router.put("/models/{name}")
async def put_model(name: str, body: ModelBody, request: Request) -> dict[str, Any]:
    _slug(name)
    async with _pool(request).acquire() as conn, conn.transaction():
        stored = await conn.fetchval("SELECT secret FROM model WHERE name = $1", name)
        row = await conn.fetchrow(
            "INSERT INTO model (name, title, provider, model_id, base_url, secret, settings) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7) ON CONFLICT (name) DO UPDATE SET "
            "title = $2, provider = $3, model_id = $4, base_url = $5, secret = $6, "
            "settings = $7, updated_at = now() RETURNING *",
            name,
            body.title,
            body.provider,
            body.model_id,
            body.base_url or None,
            _sealed(request, body.api_key, stored),
            body.settings,
        )
        await _changed(conn, "model", name, "saved")
    return _public(row)


@router.delete("/models/{name}", status_code=204)
async def delete_model(name: str, request: Request) -> None:
    await _delete(request, "model", name)


@router.post("/models/discover")
async def discover_models(body: DiscoverBody, request: Request) -> dict[str, Any]:
    """Ask an OpenAI-compatible endpoint which models it serves."""
    api_key = body.api_key or None
    if api_key is None and body.model:
        stored = await _pool(request).fetchval(
            "SELECT secret FROM model WHERE name = $1", body.model
        )
        api_key = _vault(request).open(stored) if stored else None
    try:
        found = await llm.list_models(body.base_url, api_key, request.app.state.model_transport)
    except (llm.ModelError, ValueError) as problem:
        return {"ok": False, "error": str(problem), "models": []}
    return {"ok": True, "models": found}


@router.get("/models/{name}/keys")
async def list_model_keys(name: str, request: Request) -> list[dict[str, Any]]:
    rows = await _pool(request).fetch(
        "SELECT id, scope, subject, label, created_at FROM model_key WHERE model = $1 "
        "ORDER BY scope, subject",
        name,
    )
    return [dict(r) for r in rows]


@router.put("/models/{name}/keys")
async def put_model_key(name: str, body: ModelKeyBody, request: Request) -> dict[str, Any]:
    """Store a key for one person, group or role. Saving the same subject again replaces it."""
    subject = body.subject.strip()
    async with _pool(request).acquire() as conn, conn.transaction():
        if await conn.fetchval("SELECT 1 FROM model WHERE name = $1", name) is None:
            raise HTTPException(status_code=404, detail=f"no model named {name}")
        row = await conn.fetchrow(
            "INSERT INTO model_key (model, scope, subject, label, secret) "
            "VALUES ($1, $2, $3, $4, $5) ON CONFLICT (model, scope, subject) DO UPDATE SET "
            "label = $4, secret = $5, created_at = now() "
            "RETURNING id, scope, subject, label, created_at",
            name,
            body.scope,
            subject,
            body.label,
            _vault(request).seal(body.api_key),
        )
        await _changed(conn, "model_key", f"{name} {body.scope}:{subject}", "saved")
    return dict(row)


@router.delete("/models/{name}/keys/{key_id}", status_code=204)
async def delete_model_key(name: str, key_id: UUID, request: Request) -> None:
    async with _pool(request).acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            "DELETE FROM model_key WHERE model = $1 AND id = $2 RETURNING scope, subject",
            name,
            key_id,
        )
        if row is None:
            raise HTTPException(status_code=404, detail="no such key")
        await _changed(conn, "model_key", f"{name} {row['scope']}:{row['subject']}", "deleted")


@router.post("/models/{name}/test")
async def test_model(
    name: str, request: Request, body: ModelTestBody | None = None
) -> dict[str, Any]:
    """One small call, to prove the model can be reached with the stored key,
    or with the key a named person's runs would use."""
    row = await _pool(request).fetchrow("SELECT * FROM model WHERE name = $1", name)
    if row is None:
        raise HTTPException(status_code=404, detail=f"no model named {name}")
    started = time.monotonic()
    person = body.as_person if body else None
    try:
        key = await choose_key(_pool(request), _vault(request), row, person)
    except ValueError as problem:
        return {"ok": False, "error": str(problem)}
    try:
        reply = await llm.complete(
            target_of(row, _vault(request), key.api_key),
            "You are a connection test.",
            "Reply with the single word: ready",
            request.app.state.model_transport,
        )
    except (llm.ModelError, ValueError) as problem:
        return {"ok": False, "error": str(problem), "key_scope": key.scope}
    return {
        "ok": True,
        "key_scope": key.scope,
        "answered_model": reply.model,
        "latency_ms": int((time.monotonic() - started) * 1000),
        "text": reply.text[:200],
    }


# ---- people


@router.get("/people")
async def list_people(request: Request) -> list[dict[str, Any]]:
    return await _list(request, "person")


@router.put("/people/{name}")
async def put_person(name: str, body: PersonBody, request: Request) -> dict[str, Any]:
    name = name.strip()
    if not name or len(name) > 200:
        raise HTTPException(status_code=422, detail="a person needs a name of up to 200 characters")
    groups = sorted({g.strip() for g in body.groups if g.strip()})
    async with _pool(request).acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            "INSERT INTO person (name, title, role, groups) VALUES ($1, $2, $3, $4) "
            "ON CONFLICT (name) DO UPDATE SET title = $2, role = $3, groups = $4, "
            "updated_at = now() RETURNING *",
            name,
            body.title.strip(),
            body.role.strip(),
            groups,
        )
        await _changed(conn, "person", name, "saved")
    return dict(row)


@router.delete("/people/{name}", status_code=204)
async def delete_person(name: str, request: Request) -> None:
    await _delete(request, "person", name)


# ---- skills


@router.get("/skills")
async def list_skills(request: Request) -> list[dict[str, Any]]:
    return await _list(request, "skill")


@router.put("/skills/{name}")
async def put_skill(name: str, body: SkillBody, request: Request) -> dict[str, Any]:
    _slug(name)
    async with _pool(request).acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            "INSERT INTO skill (name, title, description, content) VALUES ($1, $2, $3, $4) "
            "ON CONFLICT (name) DO UPDATE SET title = $2, description = $3, content = $4, "
            "updated_at = now() RETURNING *",
            name,
            body.title,
            body.description,
            body.content,
        )
        await _changed(conn, "skill", name, "saved")
    return dict(row)


@router.delete("/skills/{name}", status_code=204)
async def delete_skill(name: str, request: Request) -> None:
    await _delete(request, "skill", name)


# ---- agents


@router.get("/harnesses")
async def list_harnesses() -> list[dict[str, Any]]:
    """The registered harness adapters and what each can do."""
    return [a.capability.model_dump(mode="json") for a in ADAPTERS.values()]


@router.get("/agents")
async def list_agents(request: Request) -> list[dict[str, Any]]:
    return await _list(request, "agent")


@router.put("/agents/{name}")
async def put_agent(name: str, body: AgentBody, request: Request) -> dict[str, Any]:
    _slug(name)
    if body.executor == "harness" and body.harness not in ADAPTERS:
        raise HTTPException(status_code=422, detail=f"unknown harness: {body.harness}")
    async with _pool(request).acquire() as conn, conn.transaction():
        if body.model and not await conn.fetchval(
            "SELECT 1 FROM model WHERE name = $1", body.model
        ):
            raise HTTPException(status_code=422, detail=f"unknown model: {body.model}")
        known = await conn.fetch("SELECT name FROM skill WHERE name = ANY($1::text[])", body.skills)
        if missing := sorted(set(body.skills) - {r["name"] for r in known}):
            raise HTTPException(status_code=422, detail=f"unknown skills: {', '.join(missing)}")
        row = await conn.fetchrow(
            "INSERT INTO agent (name, title, role, instructions, executor, harness, model, skills) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8) ON CONFLICT (name) DO UPDATE SET "
            "title = $2, role = $3, instructions = $4, executor = $5, harness = $6, model = $7, "
            "skills = $8, updated_at = now() RETURNING *",
            name,
            body.title,
            body.role,
            body.instructions,
            body.executor,
            body.harness if body.executor == "harness" else None,
            body.model,
            body.skills,
        )
        await _changed(conn, "agent", name, "saved")
    return dict(row)


@router.delete("/agents/{name}", status_code=204)
async def delete_agent(name: str, request: Request) -> None:
    await _delete(request, "agent", name)


# ---- workflows


def _workflow_row(row: Record) -> dict[str, Any]:
    return {**row["definition"], "digest": row["digest"], "updated_at": row["updated_at"]}


@router.get("/workflows")
async def list_workflows(request: Request) -> list[dict[str, Any]]:
    rows = await _pool(request).fetch("SELECT * FROM workflow ORDER BY name")
    return [_workflow_row(r) for r in rows]


@router.put("/workflows/{name}")
async def put_workflow(name: str, body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Save a workflow. Runs already started keep the definition they began on."""
    _slug(name)
    try:
        workflow = parse_workflow({**body, "name": name})
    except ValueError as problem:
        raise HTTPException(status_code=422, detail=str(problem)) from None
    definition = workflow.model_dump(mode="json", exclude={"digest"}, exclude_none=True)
    async with _pool(request).acquire() as conn, conn.transaction():
        named = sorted({s.agent for s in workflow.stages if s.agent})
        known = await conn.fetch("SELECT name FROM agent WHERE name = ANY($1::text[])", named)
        if missing := sorted(set(named) - {r["name"] for r in known}):
            raise HTTPException(status_code=422, detail=f"unknown agents: {', '.join(missing)}")
        row = await conn.fetchrow(
            "INSERT INTO workflow (name, definition, digest) VALUES ($1, $2, $3) "
            "ON CONFLICT (name) DO UPDATE SET definition = $2, digest = $3, updated_at = now() "
            "RETURNING *",
            name,
            definition,
            workflow.digest,
        )
        await _changed(conn, "workflow", name, "saved")
    return _workflow_row(row)


@router.delete("/workflows/{name}", status_code=204)
async def delete_workflow(name: str, request: Request) -> None:
    await _delete(request, "workflow", name)


# ---- connectors


async def _connection(request: Request, name: str) -> connectors.Connection:
    row = await _pool(request).fetchrow("SELECT * FROM connector WHERE name = $1", name)
    if row is None:
        raise HTTPException(status_code=404, detail=f"no connector named {name}")
    secret = _vault(request).open(row["secret"]) if row["secret"] else None
    return connectors.Connection(row["kind"], row["config"], secret)


@router.get("/connectors")
async def list_connectors(request: Request) -> list[dict[str, Any]]:
    return await _list(request, "connector")


@router.put("/connectors/{name}")
async def put_connector(name: str, body: ConnectorBody, request: Request) -> dict[str, Any]:
    _slug(name)
    async with _pool(request).acquire() as conn, conn.transaction():
        stored = await conn.fetchval("SELECT secret FROM connector WHERE name = $1", name)
        row = await conn.fetchrow(
            "INSERT INTO connector (name, title, kind, config, secret) VALUES ($1, $2, $3, $4, $5) "
            "ON CONFLICT (name) DO UPDATE SET title = $2, kind = $3, config = $4, secret = $5, "
            "updated_at = now() RETURNING *",
            name,
            body.title,
            body.kind,
            body.config,
            _sealed(request, body.secret, stored),
        )
        await _changed(conn, "connector", name, "saved")
    return _public(row)


@router.delete("/connectors/{name}", status_code=204)
async def delete_connector(name: str, request: Request) -> None:
    await _delete(request, "connector", name)


@router.post("/connectors/{name}/test")
async def test_connector(name: str, request: Request) -> dict[str, Any]:
    connection = await _connection(request, name)
    try:
        detail = await connectors.check(connection, request.app.state.connector_transport)
        result: dict[str, Any] = {"ok": True, "detail": detail}
    except (connectors.ConnectorError, ValueError) as problem:
        result = {"ok": False, "detail": str(problem)}
    await _pool(request).execute(
        "UPDATE connector SET last_test = $2 WHERE name = $1",
        name,
        {**result, "at": time.time()},
    )
    return result


@router.get("/connectors/{name}/ticket")
async def read_ticket(name: str, key: str, request: Request) -> dict[str, Any]:
    """Read one ticket through the connector, to start a run from it."""
    connection = await _connection(request, name)
    try:
        ticket = await connectors.fetch_ticket(
            connection, key, request.app.state.connector_transport
        )
    except connectors.ConnectorError as problem:
        raise HTTPException(status_code=502, detail=str(problem)) from None
    except (KeyError, ValueError):
        raise HTTPException(
            status_code=502, detail="the ticket was not in the expected shape"
        ) from None
    return {
        "key": ticket.key,
        "title": ticket.title,
        "description": ticket.description,
        "url": ticket.url,
    }
