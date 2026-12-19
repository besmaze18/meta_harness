"""Starter content for an empty catalogue: a stub model, the common Claude
models (without keys), a few skills, a team of agents and two workflows.

Each table is seeded only while it is empty, so what a person deletes stays
deleted.
"""

from pathlib import Path
from typing import Any

from meta_harness_orchestrator import load_workflow, parse_workflow

from .db import Conn

MODELS: list[tuple[str, str, str, str]] = [
    ("stub", "Stub model (no key needed)", "stub", "stub-1"),
    ("claude-opus", "Claude Opus 5.5", "anthropic", "claude-opus-5-5"),
    ("claude-sonnet", "Claude Sonnet 5.5", "anthropic", "claude-sonnet-5-5"),
    ("claude-haiku", "Claude Haiku 5.5", "anthropic", "claude-haiku-5-5"),
]

SKILLS: list[tuple[str, str, str, str]] = [
    (
        "user-stories",
        "User stories",
        "Write requirements as stories with a clear actor, need and reason.",
        "Write each requirement as: As a <actor>, I need <capability>, so that <outcome>.\n"
        "One story per need. Name the actor precisely. Leave design out.",
    ),
    (
        "acceptance-criteria",
        "Acceptance criteria",
        "Given / When / Then criteria that a test can check.",
        "For each story write criteria as Given / When / Then. Each criterion must be "
        "checkable by a test, cover one behaviour, and include the main failure case.",
    ),
    (
        "python-standards",
        "Python standards",
        "Typed, tested, small Python.",
        "Target Python 3.12. Type every function. Keep functions short. Write a test for "
        "each behaviour with pytest. No new dependency without a stated reason.",
    ),
    (
        "java-standards",
        "Java standards",
        "Modern Java with tests.",
        "Target Java 21. Prefer records and immutable data. Constructor injection only. "
        "Write JUnit 5 tests for each behaviour. Follow the existing package layout.",
    ),
    (
        "code-review-checklist",
        "Code review checklist",
        "What a reviewer checks before approving.",
        "Check: the change does what the specification asks and nothing more; tests cover "
        "each acceptance criterion; errors are handled; no secret or debug code is left; "
        "names are clear. Report findings as blocking or advisory.",
    ),
]

# name, title, role, instructions, executor, harness, model, skills
AGENTS: list[tuple[str, str, str, str, str, str | None, str | None, list[str]]] = [
    (
        "business-analyst",
        "Business Analyst",
        "You turn a raw ticket into a clear statement of intent.",
        "State the problem, who has it, the outcome wanted, what is out of scope, and the "
        "open questions. Be brief and concrete.",
        "model", None, "stub", ["user-stories"],
    ),
    (
        "product-owner",
        "Product Owner",
        "You turn an agreed intent into a specification a developer can build from.",
        "Write the user stories and acceptance criteria, list the edge cases, and say how "
        "the change will be verified.",
        "model", None, "stub", ["user-stories", "acceptance-criteria"],
    ),
    (
        "python-developer",
        "Python Developer",
        "You implement the specification in the project's Python code base.",
        "Make the smallest change that meets every acceptance criterion, with tests.",
        "harness", "stub", None, ["python-standards"],
    ),
    (
        "java-developer",
        "Java Developer",
        "You implement the specification in the project's Java code base.",
        "Make the smallest change that meets every acceptance criterion, with tests.",
        "harness", "stub", None, ["java-standards"],
    ),
    (
        "code-reviewer",
        "Code Reviewer",
        "You review a change against its specification.",
        "List blocking findings first, then advisory ones, then a one-line verdict.",
        "model", None, "stub", ["code-review-checklist"],
    ),
    (
        "qa-engineer",
        "QA Engineer",
        "You plan how a change is tested.",
        "Write a test plan that maps each acceptance criterion to at least one test.",
        "model", None, "stub", ["acceptance-criteria"],
    ),
]  # fmt: skip

BUGFIX: dict[str, Any] = {
    "name": "bugfix",
    "title": "Bug fix",
    "description": "A shorter lane for defects: triage, fix, review, verify.",
    "stages": [
        {"id": "intake", "name": "Intake", "kind": "rule"},
        {"id": "triage", "name": "Triage", "kind": "agent", "agent": "business-analyst",
         "gate": "G1"},
        {"id": "fix", "name": "Fix", "kind": "agent", "agent": "python-developer", "gate": "G4"},
        {"id": "review", "name": "Review", "kind": "agent", "agent": "code-reviewer",
         "gate": "G5", "approval": "always"},
        {"id": "verify", "name": "Verify", "kind": "agent", "agent": "qa-engineer", "gate": "G6"},
    ],
}  # fmt: skip


async def _empty(conn: Conn, table: str) -> bool:
    return not await conn.fetchval(f"SELECT EXISTS (SELECT 1 FROM {table})")


async def seed(conn: Conn, workflow_file: Path) -> None:
    if await _empty(conn, "model"):
        await conn.executemany(
            "INSERT INTO model (name, title, provider, model_id) VALUES ($1, $2, $3, $4)", MODELS
        )
    if await _empty(conn, "skill"):
        await conn.executemany(
            "INSERT INTO skill (name, title, description, content) VALUES ($1, $2, $3, $4)", SKILLS
        )
    if await _empty(conn, "agent"):
        await conn.executemany(
            "INSERT INTO agent (name, title, role, instructions, executor, harness, model, skills) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8)",
            AGENTS,
        )
    if await _empty(conn, "workflow"):
        for workflow in (
            parse_workflow(load_workflow(workflow_file).model_dump(mode="json")),
            parse_workflow(BUGFIX),
        ):
            definition = workflow.model_dump(mode="json", exclude={"digest"}, exclude_none=True)
            await conn.execute(
                "INSERT INTO workflow (name, definition, digest) VALUES ($1, $2, $3)",
                workflow.name,
                definition,
                workflow.digest,
            )
