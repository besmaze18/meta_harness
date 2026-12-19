"""Which stored key a model call uses, given who started the run.

The order is fixed: a key held for the person, then one for any of their
groups (by group name), then one for their role, then the model's shared key.
The choice is recorded with each call as a scope such as `group:payments`;
the key itself never leaves the control plane (invariant 7).
"""

from dataclasses import dataclass

from .crypto import Vault
from .db import Pool, Record

SHARED = "shared"


@dataclass(frozen=True)
class ChosenKey:
    api_key: str | None
    scope: str  # "shared", or "<scope>:<subject>"


def _same(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()


async def choose_key(pool: Pool, vault: Vault, model: Record, person: str | None) -> ChosenKey:
    shared = ChosenKey(vault.open(model["secret"]) if model["secret"] else None, SHARED)
    if not person or not person.strip():
        return shared
    keys = await pool.fetch(
        "SELECT scope, subject, secret FROM model_key WHERE model = $1 ORDER BY subject",
        model["name"],
    )
    if not keys:
        return shared
    known = await pool.fetchrow(
        "SELECT role, groups FROM person WHERE lower(name) = lower($1)", person.strip()
    )
    wanted: list[tuple[str, str]] = [("person", person)]
    if known is not None:
        wanted += [("group", group) for group in sorted(known["groups"])]
        if known["role"]:
            wanted.append(("role", known["role"]))
    for scope, subject in wanted:
        for key in keys:
            if key["scope"] == scope and _same(key["subject"], subject):
                return ChosenKey(vault.open(key["secret"]), f"{scope}:{key['subject']}")
    return shared
