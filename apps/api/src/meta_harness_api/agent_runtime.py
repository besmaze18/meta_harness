"""The orchestrator's AgentPort, backed by the catalogue and the model adapters."""

import json
from typing import Any
from uuid import UUID

import httpx

from meta_harness_orchestrator.ports import AgentContext, AgentOutput, AgentSpec, SkillText

from . import llm
from .crypto import Vault
from .db import Pool, Record
from .model_keys import SHARED, choose_key


def system_prompt(spec: AgentSpec) -> str:
    parts = [f"You are {spec.title}.", spec.role, spec.instructions]
    for skill in spec.skills:
        parts.append(f"## Skill: {skill.name}\n\n{skill.content}")
    return "\n\n".join(p for p in parts if p.strip())


def task_prompt(stage: str, context: AgentContext) -> str:
    parts = [f"# Ticket {context.tracker_key}", json.dumps(context.ticket, indent=1)]
    for earlier_stage, output in context.earlier:
        if earlier_stage != stage:
            parts.append(f"# Output of the {earlier_stage} stage\n\n{output}")
    if context.feedback:
        parts.append(f"# Reviewer feedback to address\n\n{context.feedback}")
    parts.append(f"Produce the {stage} document for this ticket, in Markdown.")
    return "\n\n".join(parts)


_UNSET = object()


def target_of(row: Record, vault: Vault, api_key: object = _UNSET) -> llm.ModelTarget:
    """The model to call. `api_key` replaces the model's shared key when given."""
    if api_key is _UNSET:
        api_key = vault.open(row["secret"]) if row["secret"] else None
    assert api_key is None or isinstance(api_key, str)
    return llm.ModelTarget(
        provider=row["provider"],
        model_id=row["model_id"],
        base_url=row["base_url"],
        api_key=api_key,
        settings=row["settings"],
    )


class CatalogAgents:
    def __init__(
        self, pool: Pool, vault: Vault, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._pool = pool
        self._vault = vault
        self._transport = transport

    async def resolve(self, agent: str) -> AgentSpec | None:
        row = await self._pool.fetchrow("SELECT * FROM agent WHERE name = $1", agent)
        if row is None:
            return None
        skills = await self._pool.fetch(
            "SELECT name, content FROM skill WHERE name = ANY($1::text[]) ORDER BY name",
            list(row["skills"]),
        )
        return AgentSpec(
            name=row["name"],
            title=row["title"],
            role=row["role"],
            instructions=row["instructions"],
            executor=row["executor"],
            harness=row["harness"],
            model=row["model"],
            skills=[SkillText(name=s["name"], content=s["content"]) for s in skills],
        )

    async def complete(
        self, *, run_id: str, stage: str, attempt: int, spec: AgentSpec, context: AgentContext
    ) -> AgentOutput:
        run = UUID(run_id)
        stored = await self._stored(run, stage, attempt)
        if stored is not None:
            return stored
        model = await self._pool.fetchrow("SELECT * FROM model WHERE name = $1", spec.model)
        if model is None:
            raise ValueError(f"agent {spec.name} is assigned a model that no longer exists")
        system, prompt = system_prompt(spec), task_prompt(stage, context)
        text, answered, usage, latency, error = "", model["model_id"], {}, 0, None
        started_by = await self._pool.fetchval("SELECT started_by FROM run WHERE id = $1", run)
        key = await choose_key(self._pool, self._vault, model, started_by)
        try:
            reply = await llm.complete(
                target_of(model, self._vault, key.api_key), system, prompt, self._transport
            )
            text, answered, usage, latency = reply.text, reply.model, reply.usage, reply.latency_ms
        except llm.ModelError as problem:
            error = str(problem)
        await self._pool.execute(
            "INSERT INTO agent_output (run_id, stage, attempt, agent, provider, assigned_model, "
            "answered_model, system_prompt, prompt, output, error, usage, latency_ms, key_scope) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14) "
            "ON CONFLICT (run_id, stage, attempt) DO NOTHING",
            run, stage, attempt, spec.name, model["provider"], model["model_id"],
            answered, system, prompt, text, error, usage, latency, key.scope,
        )  # fmt: skip
        # Read back, so two racing attempts agree on one answer.
        stored = await self._stored(run, stage, attempt)
        assert stored is not None
        return stored

    async def _stored(self, run: UUID, stage: str, attempt: int) -> AgentOutput | None:
        row: Any = await self._pool.fetchrow(
            "SELECT * FROM agent_output WHERE run_id = $1 AND stage = $2 AND attempt = $3",
            run,
            stage,
            attempt,
        )
        if row is None:
            return None
        return AgentOutput(
            text=row["output"],
            assigned_model=row["assigned_model"],
            answered_model=row["answered_model"],
            provider=row["provider"],
            usage=row["usage"],
            latency_ms=row["latency_ms"],
            error=row["error"],
            key_scope=row["key_scope"] or SHARED,
        )
