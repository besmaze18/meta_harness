"""Fail when a locked dependency is missing from LICENSES.md or is not permitted.

Rules (CLAUDE.md invariant 9):
- every package in uv.lock has a row in the register;
- its licence is MIT, Apache-2.0, BSD or PostgreSQL, or the package has a row
  in the "Accepted exceptions" table;
- nothing on the deny list is locked (the LangGraph Agent Server package);
- the licence a package declares in its own metadata is not copyleft or
  source-available unless the package is an accepted exception;
- the register holds no row for a package that is no longer locked.

Usage: python tools/check_licences.py [--lock uv.lock] [--register LICENSES.md]
"""

from __future__ import annotations

import argparse
import importlib.metadata
import re
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ALLOWED = {
    "MIT",
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "PostgreSQL",
}
# The Agent Server package and its runtime are Elastic License 2.0.
DENIED_PACKAGES = {"langgraph-api", "langgraph-runtime-inmem"}
RESTRICTED = re.compile(
    r"\b(AGPL|LGPL|GPL|SSPL|BUSL|MPL|EPL|CDDL|EUPL)\b"
    r"|Elastic|Commons Clause|Business Source|Mozilla Public|General Public|Server Side",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Register:
    licences: dict[str, str]  # package -> licence expression
    exceptions: set[str]


def normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_register(text: str) -> Register:
    licences: dict[str, str] = {}
    exceptions: set[str] = set()
    section = ""
    for line in text.splitlines():
        if line.startswith("#"):
            section = line.lstrip("# ").strip().lower()
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not line.startswith("|") or len(cells) < 2 or set(cells[0]) <= set("-: "):
            continue
        if cells[0].lower() == "package":
            continue
        name = normalise(cells[0].strip("`"))
        if section.startswith("accepted exceptions"):
            exceptions.add(name)
        elif section.endswith("packages"):
            licences[name] = cells[1]
    return Register(licences, exceptions)


def locked_packages(lock_text: str) -> set[str]:
    lock = tomllib.loads(lock_text)
    return {
        normalise(p["name"]) for p in lock.get("package", []) if "registry" in p.get("source", {})
    }


def permitted(expression: str) -> bool:
    """True when at least one alternative of an OR expression is allowed."""
    alternatives = [a.strip(" ()") for a in re.split(r"\s+OR\s+", expression)]
    return any(a in ALLOWED for a in alternatives)


def declared_licence(name: str) -> str | None:
    """What the installed package says about itself, if it is installed."""
    try:
        meta = importlib.metadata.metadata(name)
    except importlib.metadata.PackageNotFoundError:
        return None
    parts = [meta.get("License-Expression") or "", (meta.get("License") or "")[:200]]
    parts += [c for c in meta.get_all("Classifier") or [] if c.startswith("License")]
    return " ".join(p for p in parts if p) or None


def check(
    locked: set[str],
    register: Register,
    declared: Callable[[str], str | None] = declared_licence,
) -> list[str]:
    problems: list[str] = []
    for name in sorted(locked):
        if name in DENIED_PACKAGES:
            problems.append(f"{name}: on the deny list")
            continue
        licence = register.licences.get(name)
        if licence is None:
            problems.append(f"{name}: not listed in LICENSES.md")
            continue
        excepted = name in register.exceptions
        if not permitted(licence) and not excepted:
            problems.append(f"{name}: licence '{licence}' is not permitted")
        own = declared(name)
        if own and RESTRICTED.search(own) and not excepted:
            problems.append(f"{name}: its own metadata declares '{own.strip()[:80]}'")
    for name in sorted(set(register.licences) - locked):
        problems.append(f"{name}: listed in LICENSES.md but no longer a dependency")
    for name in sorted(register.exceptions - set(register.licences)):
        problems.append(f"{name}: an accepted exception with no register row")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", type=Path, default=Path("uv.lock"))
    parser.add_argument("--register", type=Path, default=Path("LICENSES.md"))
    args = parser.parse_args(argv)
    problems = check(
        locked_packages(args.lock.read_text()), parse_register(args.register.read_text())
    )
    for problem in problems:
        print(f"licence check: {problem}", file=sys.stderr)
    if not problems:
        print("licence check: every locked dependency is registered and permitted")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
