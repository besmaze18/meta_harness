"""Connector adapters: GitHub, Jira, Slack and Azure DevOps.

Each kind can prove its credential works and, where it has tickets, read one.
Slack can post a message. Every call goes through one HTTP client, so a test
swaps the transport and nothing else. REST shapes: GitHub REST 2022-11-28,
Jira Cloud REST v3, Slack Web API, Azure DevOps REST 7.1.
"""

import base64
from dataclasses import dataclass
from typing import Any

import httpx

KINDS = ("github", "jira", "slack", "azure_devops")
TIMEOUT_S = 15.0


class ConnectorError(Exception):
    """The outside system refused or could not be reached. Safe to show."""


@dataclass(frozen=True)
class Connection:
    kind: str
    config: dict[str, Any]
    secret: str | None


@dataclass(frozen=True)
class Ticket:
    key: str
    title: str
    description: str
    url: str | None = None


def _basic(user: str, secret: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{secret}".encode()).decode()


def _need(connection: Connection, *keys: str) -> None:
    missing = [k for k in keys if not connection.config.get(k)]
    if missing:
        raise ConnectorError(f"the connector is missing: {', '.join(missing)}")
    if not connection.secret:
        raise ConnectorError("the connector has no credential stored")


async def _send(http: httpx.AsyncClient, method: str, url: str, **kwargs: Any) -> httpx.Response:
    try:
        response = await http.request(method, url, **kwargs)
    except httpx.HTTPError:
        raise ConnectorError(f"{httpx.URL(url).host} could not be reached") from None
    if response.status_code >= 400:
        raise ConnectorError(f"{httpx.URL(url).host} answered {response.status_code}")
    return response


def _github(connection: Connection) -> tuple[str, dict[str, str]]:
    _need(connection)
    base = str(connection.config.get("api_url") or "https://api.github.com").rstrip("/")
    headers = {
        "Authorization": f"Bearer {connection.secret}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    return base, headers


def _jira(connection: Connection) -> tuple[str, dict[str, str]]:
    _need(connection, "base_url", "email")
    base = str(connection.config["base_url"]).rstrip("/")
    return base, {"Authorization": _basic(connection.config["email"], connection.secret or "")}


def _azure(connection: Connection) -> tuple[str, dict[str, str]]:
    _need(connection, "organization_url")
    base = str(connection.config["organization_url"]).rstrip("/")
    return base, {"Authorization": _basic("", connection.secret or "")}


def _plain_text(node: Any) -> str:
    """Flatten Jira's document format to text."""
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        own = str(node.get("text", ""))
        inner = "".join(_plain_text(child) for child in node.get("content", []))
        return own + inner + ("\n" if node.get("type") in ("paragraph", "heading") else "")
    return ""


async def check(connection: Connection, transport: httpx.AsyncBaseTransport | None = None) -> str:
    """Prove the credential works. Returns who the outside system says we are."""
    async with httpx.AsyncClient(timeout=TIMEOUT_S, transport=transport) as http:
        match connection.kind:
            case "github":
                base, headers = _github(connection)
                user = (await _send(http, "GET", f"{base}/user", headers=headers)).json()
                return f"signed in as {user.get('login')}"
            case "jira":
                base, headers = _jira(connection)
                me = (await _send(http, "GET", f"{base}/rest/api/3/myself", headers=headers)).json()
                return f"signed in as {me.get('displayName')}"
            case "azure_devops":
                base, headers = _azure(connection)
                url = f"{base}/_apis/projects?api-version=7.1"
                projects = (await _send(http, "GET", url, headers=headers)).json()
                return f"{projects.get('count', 0)} projects visible"
            case "slack":
                _need(connection)
                secret = connection.secret or ""
                if secret.startswith("https://"):
                    return "incoming webhook stored; it is used when an approval is waiting"
                headers = {"Authorization": f"Bearer {secret}"}
                url = "https://slack.com/api/auth.test"
                answer = (await _send(http, "POST", url, headers=headers)).json()
                if not answer.get("ok"):
                    raise ConnectorError(f"Slack refused the token: {answer.get('error')}")
                return f"signed in to {answer.get('team')} as {answer.get('user')}"
            case other:
                raise ConnectorError(f"unknown connector kind: {other}")


async def fetch_ticket(
    connection: Connection, key: str, transport: httpx.AsyncBaseTransport | None = None
) -> Ticket:
    async with httpx.AsyncClient(timeout=TIMEOUT_S, transport=transport) as http:
        match connection.kind:
            case "github":
                _need(connection, "repository")
                base, headers = _github(connection)
                number = key.rsplit("#", 1)[-1]
                url = f"{base}/repos/{connection.config['repository']}/issues/{number}"
                issue = (await _send(http, "GET", url, headers=headers)).json()
                return Ticket(
                    f"#{issue['number']}",
                    issue["title"],
                    issue.get("body") or "",
                    issue["html_url"],
                )
            case "jira":
                base, headers = _jira(connection)
                url = f"{base}/rest/api/3/issue/{key}?fields=summary,description"
                issue = (await _send(http, "GET", url, headers=headers)).json()
                fields = issue["fields"]
                text = _plain_text(fields.get("description")).strip()
                return Ticket(
                    issue["key"], fields["summary"], text, f"{base}/browse/{issue['key']}"
                )
            case "azure_devops":
                _need(connection, "project")
                base, headers = _azure(connection)
                project = connection.config["project"]
                url = f"{base}/{project}/_apis/wit/workitems/{key}?api-version=7.1"
                item = (await _send(http, "GET", url, headers=headers)).json()
                fields = item["fields"]
                return Ticket(
                    str(item["id"]),
                    fields.get("System.Title", ""),
                    fields.get("System.Description") or "",
                    (item.get("_links", {}).get("html", {}) or {}).get("href"),
                )
            case other:
                raise ConnectorError(f"a {other} connector has no tickets to read")


async def post_message(
    connection: Connection, text: str, transport: httpx.AsyncBaseTransport | None = None
) -> None:
    if connection.kind != "slack":
        raise ConnectorError(f"a {connection.kind} connector cannot post messages")
    _need(connection)
    secret = connection.secret or ""
    async with httpx.AsyncClient(timeout=TIMEOUT_S, transport=transport) as http:
        if secret.startswith("https://"):
            await _send(http, "POST", secret, json={"text": text})
            return
        _need(connection, "channel")
        answer = await _send(
            http,
            "POST",
            "https://slack.com/api/chat.postMessage",
            headers={"Authorization": f"Bearer {secret}"},
            json={"channel": connection.config["channel"], "text": text},
        )
        if not answer.json().get("ok"):
            raise ConnectorError(f"Slack refused the message: {answer.json().get('error')}")
