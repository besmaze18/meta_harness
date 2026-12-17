import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "check_licences", ROOT / "tools" / "check_licences.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cl = _load()

REGISTER = """
## Python packages

| Package | Licence | Scope |
|---|---|---|
| good | MIT | runtime |
| dual | Apache-2.0 OR GPL-2.0 | runtime |
| odd | PSF-2.0 | runtime |

## Accepted exceptions

| Package | Licence | Why |
|---|---|---|
| odd | PSF-2.0 | permissive |
"""


def _none(_: str) -> None:
    return None


def _check(locked: set[str], register: str = REGISTER) -> list[str]:
    return cl.check(locked, cl.parse_register(register), _none)


def test_registered_and_permitted_passes() -> None:
    assert _check({"good", "dual", "odd"}) == []


def test_unlisted_dependency_fails() -> None:
    assert _check({"good", "dual", "odd", "newcomer"}) == ["newcomer: not listed in LICENSES.md"]


def test_unpermitted_licence_fails() -> None:
    register = REGISTER.replace("| good | MIT |", "| good | AGPL-3.0 |")
    assert _check({"good", "dual", "odd"}, register) == [
        "good: licence 'AGPL-3.0' is not permitted"
    ]


def test_agent_server_package_is_denied_even_when_listed() -> None:
    register = REGISTER.replace("| good |", "| langgraph-api | MIT | runtime |\n| good |")
    assert _check({"good", "dual", "odd", "langgraph-api"}, register) == [
        "langgraph-api: on the deny list"
    ]


def test_metadata_that_contradicts_the_register_fails() -> None:
    def declared(name: str) -> str | None:
        return "GNU General Public License v3" if name == "good" else None

    problems = cl.check({"good", "dual", "odd"}, cl.parse_register(REGISTER), declared)
    assert problems == ["good: its own metadata declares 'GNU General Public License v3'"]


def test_stale_register_row_fails() -> None:
    assert _check({"good", "odd"}) == ["dual: listed in LICENSES.md but no longer a dependency"]


def test_lock_parsing_skips_workspace_members() -> None:
    lock = """
[[package]]
name = "Some_Dep"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "meta-harness-api"
source = { editable = "apps/api" }
"""
    assert cl.locked_packages(lock) == {"some-dep"}


def test_repository_register_is_clean() -> None:
    assert cl.main(["--lock", str(ROOT / "uv.lock"), "--register", str(ROOT / "LICENSES.md")]) == 0
