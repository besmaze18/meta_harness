"""Fail when a locked dependency is missing from LICENSES.md or is not permitted.

Rules (CLAUDE.md invariant 9):
- every package in uv.lock has a row in the register;
- its licence is MIT, Apache-2.0, BSD or PostgreSQL, or the package has a row
  in the "Accepted exceptions" table;
- nothing on the deny list is locked (the LangGraph Agent Server package);
- the licence a package declares in its own metadata is permitted too, and
  agrees with its register row, unless the package is an accepted exception
  (a package not installed on this platform cannot be cross-checked);
- a dependency from git, a URL or a path counts like any other;
- the register holds no row for a package that is no longer locked.

Node packages (package-lock.json, which records each package's licence):
- a package that ships in the portal bundle follows the rules above;
- a build-only package is permitted, or its licence has a row in the
  "Build-tool licence exceptions" table.

Usage: python tools/check_licences.py [--lock uv.lock] [--register LICENSES.md]
           [--npm-lock apps/portal/package-lock.json]
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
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
# Free-text licence fields and trove classifiers, mapped to SPDX identifiers.
# Anything not listed here stays as written and is therefore not permitted.
ALIASES = {
    "mit": "MIT",
    "mit license": "MIT",
    "apache-2.0": "Apache-2.0",
    "apache 2.0": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "apache license, version 2.0": "Apache-2.0",
    "apache software license": "Apache-2.0",
    "bsd": "BSD-3-Clause",
    "bsd license": "BSD-3-Clause",
    "bsd-3-clause": "BSD-3-Clause",
    "bsd-2-clause": "BSD-2-Clause",
    "postgresql": "PostgreSQL",
    "postgresql license": "PostgreSQL",
    "mpl-2.0": "MPL-2.0",
    "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0",
    "psf-2.0": "PSF-2.0",
    "python software foundation license": "PSF-2.0",
    "isc": "ISC",
    "isc license (iscl)": "ISC",
}


@dataclass(frozen=True)
class Register:
    licences: dict[str, str]  # Python package -> licence expression
    exceptions: set[str]
    node_licences: dict[str, str]  # shipped Node package -> licence
    build_tool_licences: set[str]  # licences accepted for build-only Node packages


def normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_register(text: str) -> Register:
    licences: dict[str, str] = {}
    exceptions: set[str] = set()
    node_licences: dict[str, str] = {}
    build_tool_licences: set[str] = set()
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
        first = cells[0].strip("`")
        if section.startswith("accepted exceptions"):
            exceptions.add(normalise(first))
        elif section.startswith("build-tool licence exceptions"):
            build_tool_licences.add(first)
        elif section.startswith("node packages"):
            node_licences[first] = cells[1]
        elif section.startswith("python packages"):
            licences[normalise(first)] = cells[1]
    return Register(licences, exceptions, node_licences, build_tool_licences)


@dataclass(frozen=True)
class NodePackage:
    name: str
    licence: str | None
    ships: bool  # False for build-only (dev) packages


def node_packages(lock_text: str) -> list[NodePackage]:
    packages = json.loads(lock_text).get("packages", {})
    return [
        NodePackage(
            name=path.rsplit("node_modules/", 1)[-1],
            licence=entry.get("license"),
            ships=not entry.get("dev", False),
        )
        for path, entry in packages.items()
        if path
    ]


def check_node(packages: list[NodePackage], register: Register) -> list[str]:
    problems: list[str] = []
    shipped: set[str] = set()
    for package in sorted(packages, key=lambda p: p.name):
        name, licence = package.name, package.licence
        if not licence:
            problems.append(f"{name} (node): no licence recorded in the lock file")
        elif package.ships:
            shipped.add(name)
            if name not in register.node_licences:
                problems.append(f"{name} (node): ships in the bundle, not listed in LICENSES.md")
            elif not permitted(licence):
                problems.append(f"{name} (node): licence '{licence}' is not permitted")
        elif not permitted(licence) and licence not in register.build_tool_licences:
            problems.append(f"{name} (node): build-tool licence '{licence}' is not accepted")
    for name in sorted(set(register.node_licences) - shipped):
        problems.append(f"{name} (node): listed in LICENSES.md but not shipped")
    return problems


def locked_packages(lock_text: str) -> set[str]:
    lock = tomllib.loads(lock_text)
    # Workspace members are ours; everything else, from any source, is a dependency.
    return {
        normalise(p["name"])
        for p in lock.get("package", [])
        if not ({"editable", "virtual"} & p.get("source", {}).keys())
    }


def _alternatives(expression: str) -> list[frozenset[str]]:
    """An SPDX expression as OR-alternatives, each a set of AND-ed licences."""
    return [
        frozenset(part.strip(" ()") for part in re.split(r"\s+AND\s+", alternative))
        for alternative in re.split(r"\s+OR\s+", expression)
    ]


def permitted(expression: str) -> bool:
    """True when at least one alternative consists only of allowed licences."""
    return any(alternative <= ALLOWED for alternative in _alternatives(expression))


def _family(expression: str) -> set[frozenset[str]]:
    """For comparing two expressions: BSD variants count as one licence."""
    return {
        frozenset("BSD" if p.startswith("BSD-") else p for p in alternative)
        for alternative in _alternatives(expression)
    }


def _spdx(text: str) -> str:
    first_line = text.strip().splitlines()[0].strip() if text.strip() else ""
    return ALIASES.get(first_line.lower(), first_line[:80])


def declared_licence(name: str) -> str | None:
    """The licence an installed package declares, as an SPDX expression where known.

    None when the package is not installed here or declares nothing.
    """
    try:
        meta = importlib.metadata.metadata(name)
    except importlib.metadata.PackageNotFoundError:
        return None
    if expression := meta.get("License-Expression"):
        return expression
    classifiers = [
        _spdx(c.rsplit("::", 1)[-1])
        for c in meta.get_all("Classifier") or []
        if c.startswith("License ::")
    ]
    if classifiers:
        return " OR ".join(sorted(set(classifiers)))
    if text := meta.get("License"):
        return _spdx(text)
    return None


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
        if own is None or excepted:
            continue
        if not permitted(own):
            problems.append(f"{name}: its own metadata declares '{own}', which is not permitted")
        elif _family(own) != _family(licence):
            problems.append(f"{name}: LICENSES.md says '{licence}' but it declares '{own}'")
    for name in sorted(set(register.licences) - locked):
        problems.append(f"{name}: listed in LICENSES.md but no longer a dependency")
    for name in sorted(register.exceptions - set(register.licences)):
        problems.append(f"{name}: an accepted exception with no register row")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", type=Path, default=Path("uv.lock"))
    parser.add_argument("--register", type=Path, default=Path("LICENSES.md"))
    parser.add_argument("--npm-lock", type=Path, action="append", default=[])
    args = parser.parse_args(argv)
    register = parse_register(args.register.read_text())
    problems = check(locked_packages(args.lock.read_text()), register)
    for npm_lock in args.npm_lock:
        problems += check_node(node_packages(npm_lock.read_text()), register)
    for problem in problems:
        print(f"licence check: {problem}", file=sys.stderr)
    if not problems:
        print("licence check: every locked dependency is registered and permitted")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
