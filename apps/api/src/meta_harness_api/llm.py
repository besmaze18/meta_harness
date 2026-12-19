"""The model port's adapters: one call shape, four ways to reach a model.

- `anthropic`: the Anthropic SDK (verified against anthropic 2.23).
- `openai_compatible`: any endpoint that speaks the chat-completions shape.
  That covers hosted providers, self-hosted servers (Ollama, vLLM, LM Studio,
  llama.cpp, which need no key) and a LiteLLM proxy, whose virtual keys
  (`sk-…`) travel as the bearer token like any other key. Checked against the
  LiteLLM proxy documentation on 19 Dec 2026 (bearer auth, `/chat/completions`
  and `/v1/models`, default port 4000); no LiteLLM package is installed here.
- `bedrock`: the Bedrock Converse API through boto3.
- `stub`: a deterministic stand-in, for tests and for trying the lane with no key.
"""

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

import anthropic
import boto3
import httpx

PROVIDERS = ("stub", "anthropic", "openai_compatible", "bedrock")
DEFAULT_MAX_TOKENS = 16000
TIMEOUT_S = 300.0


class ModelError(Exception):
    """The provider did not give a usable answer. The message is safe to show."""


@dataclass(frozen=True)
class ModelTarget:
    provider: str
    model_id: str
    base_url: str | None = None
    api_key: str | None = None
    settings: dict[str, Any] = field(default_factory=lambda: {})


@dataclass(frozen=True)
class ModelReply:
    text: str
    model: str  # the model the provider says answered
    usage: dict[str, Any]
    latency_ms: int = 0


def _stub(target: ModelTarget, system: str, prompt: str) -> ModelReply:
    who = system.splitlines()[0] if system else "The agent"
    task = prompt.strip().splitlines()[-1] if prompt.strip() else ""
    text = (
        "> Stub model output. Connect a real model in the model catalogue to get real work.\n\n"
        f"{who}\n\n{task}\n\n"
        f"The request carried {len(prompt)} characters of context."
    )
    usage = {"input_tokens": len(system + prompt) // 4, "output_tokens": len(text) // 4}
    return ModelReply(text=text, model=target.model_id, usage=usage)


async def _anthropic(target: ModelTarget, system: str, prompt: str) -> ModelReply:
    client = anthropic.AsyncAnthropic(
        api_key=target.api_key, base_url=target.base_url or None, timeout=TIMEOUT_S
    )
    try:
        message = await client.messages.create(
            model=target.model_id,
            max_tokens=int(target.settings.get("max_tokens", DEFAULT_MAX_TOKENS)),
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.APIStatusError as problem:
        raise ModelError(
            f"the provider answered {problem.status_code}: {problem.message}"
        ) from None
    except anthropic.APIConnectionError:
        raise ModelError("the provider could not be reached") from None
    finally:
        await client.close()
    if message.stop_reason == "refusal":
        raise ModelError("the model declined the request")
    text = "".join(block.text for block in message.content if block.type == "text")
    usage = {
        "input_tokens": message.usage.input_tokens,
        "output_tokens": message.usage.output_tokens,
    }
    return ModelReply(text=text, model=message.model, usage=usage)


async def _openai_compatible(
    target: ModelTarget, system: str, prompt: str, transport: httpx.AsyncBaseTransport | None
) -> ModelReply:
    base = (target.base_url or "https://api.openai.com/v1").rstrip("/")
    headers = {"Authorization": f"Bearer {target.api_key}"} if target.api_key else {}
    body: dict[str, Any] = {
        "model": target.model_id,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
    }
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S, transport=transport) as http:
            response = await http.post(f"{base}/chat/completions", json=body, headers=headers)
    except httpx.HTTPError:
        raise ModelError("the provider could not be reached") from None
    if response.status_code >= 400:
        raise ModelError(f"the provider answered {response.status_code}: {response.text[:300]}")
    try:
        data = response.json()
        text = data["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError, TypeError):
        raise ModelError("the provider's answer was not in the chat-completions shape") from None
    used = data.get("usage") or {}
    usage = {
        "input_tokens": used.get("prompt_tokens"),
        "output_tokens": used.get("completion_tokens"),
    }
    return ModelReply(text=text, model=str(data.get("model") or target.model_id), usage=usage)


def _bedrock(target: ModelTarget, system: str, prompt: str) -> ModelReply:
    client: Any = boto3.client(
        "bedrock-runtime",
        region_name=target.settings.get("region", "us-east-1"),
        aws_access_key_id=target.settings.get("access_key_id") or None,
        aws_secret_access_key=target.api_key or None,
    )
    try:
        answer = client.converse(
            modelId=target.model_id,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": prompt}]}],
        )
    except Exception as problem:  # botocore raises many types; all mean "no answer"
        raise ModelError(f"Bedrock did not answer: {str(problem)[:300]}") from None
    blocks = answer["output"]["message"]["content"]
    text = "".join(block.get("text", "") for block in blocks)
    used = answer.get("usage", {})
    usage = {"input_tokens": used.get("inputTokens"), "output_tokens": used.get("outputTokens")}
    # Converse does not name the model that answered; the request's id stands.
    return ModelReply(text=text, model=target.model_id, usage=usage)


async def list_models(
    base_url: str, api_key: str | None, transport: httpx.AsyncBaseTransport | None = None
) -> list[str]:
    """The model ids an OpenAI-compatible endpoint offers to this key."""
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        async with httpx.AsyncClient(timeout=20.0, transport=transport) as http:
            response = await http.get(f"{base_url.rstrip('/')}/models", headers=headers)
    except httpx.HTTPError:
        raise ModelError("the endpoint could not be reached") from None
    if response.status_code >= 400:
        raise ModelError(f"the endpoint answered {response.status_code}")
    try:
        entries = response.json()["data"]
        return sorted(str(entry["id"]) for entry in entries)
    except (ValueError, KeyError, TypeError):
        raise ModelError("the endpoint's model list was not in the expected shape") from None


async def complete(
    target: ModelTarget,
    system: str,
    prompt: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ModelReply:
    started = time.monotonic()
    match target.provider:
        case "stub":
            reply = _stub(target, system, prompt)
        case "anthropic":
            reply = await _anthropic(target, system, prompt)
        case "openai_compatible":
            reply = await _openai_compatible(target, system, prompt, transport)
        case "bedrock":
            reply = await asyncio.to_thread(_bedrock, target, system, prompt)
        case other:
            raise ModelError(f"unknown provider: {other}")
    return ModelReply(
        reply.text, reply.model, reply.usage, int((time.monotonic() - started) * 1000)
    )
