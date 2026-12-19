"""Connector and model adapters against stand-in transports (no network)."""

import httpx
import pytest

from meta_harness_api import connectors, llm
from meta_harness_api.crypto import Vault


def _transport(routes: dict[str, httpx.Response]) -> httpx.MockTransport:
    return httpx.MockTransport(lambda request: routes.get(str(request.url), httpx.Response(404)))


async def test_azure_devops_reads_a_work_item() -> None:
    url = "https://dev.azure.test/acme/Permits/_apis/wit/workitems/42?api-version=7.1"
    item = {"id": 42, "fields": {"System.Title": "Renewals", "System.Description": "<p>Do</p>"}}
    connection = connectors.Connection(
        "azure_devops",
        {"organization_url": "https://dev.azure.test/acme", "project": "Permits"},
        "pat",
    )
    ticket = await connectors.fetch_ticket(
        connection, "42", _transport({url: httpx.Response(200, json=item)})
    )
    assert (ticket.key, ticket.title, ticket.description) == ("42", "Renewals", "<p>Do</p>")


async def test_github_reads_an_issue_from_the_configured_repository() -> None:
    url = "https://api.github.com/repos/acme/permits/issues/12"
    issue = {"number": 12, "title": "Renewals", "body": None, "html_url": "https://gh.test/12"}
    connection = connectors.Connection("github", {"repository": "acme/permits"}, "t")
    ticket = await connectors.fetch_ticket(
        connection, "#12", _transport({url: httpx.Response(200, json=issue)})
    )
    assert (ticket.key, ticket.title, ticket.description) == ("#12", "Renewals", "")


async def test_a_refused_credential_is_reported_without_the_secret() -> None:
    connection = connectors.Connection("github", {}, "ghp_secret")
    with pytest.raises(connectors.ConnectorError) as raised:
        await connectors.check(connection, _transport({}))
    assert "404" in str(raised.value) and "ghp_secret" not in str(raised.value)


async def test_slack_with_a_bot_token_posts_to_the_configured_channel() -> None:
    sent: list[bytes] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request.content)
        return httpx.Response(200, json={"ok": True})

    connection = connectors.Connection("slack", {"channel": "#approvals"}, "xoxb-1")
    await connectors.post_message(connection, "hello", httpx.MockTransport(answer))
    assert b"#approvals" in sent[0] and b"hello" in sent[0]


async def test_the_stub_model_is_deterministic_and_says_what_it_is() -> None:
    target = llm.ModelTarget(provider="stub", model_id="stub-1")
    first = await llm.complete(target, "You are Analyst.", "Do the thing.")
    second = await llm.complete(target, "You are Analyst.", "Do the thing.")
    assert first.text == second.text and "Stub model output" in first.text
    assert first.model == "stub-1"


async def test_an_openai_compatible_error_becomes_a_model_error() -> None:
    target = llm.ModelTarget(provider="openai_compatible", model_id="m", base_url="https://x.test")
    with pytest.raises(llm.ModelError, match="404"):
        await llm.complete(target, "s", "p", _transport({}))


def test_a_sealed_credential_opens_only_with_its_key() -> None:
    vault = Vault(None)
    sealed = vault.seal("token")
    assert sealed != "token" and vault.open(sealed) == "token"
    from cryptography.fernet import Fernet

    with pytest.raises(ValueError):
        Vault(Fernet.generate_key().decode()).open(sealed)
