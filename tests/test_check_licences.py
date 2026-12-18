import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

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
    assert problems == [
        "good: its own metadata declares 'GNU General Public License v3', which is not permitted"
    ]


@pytest.mark.parametrize(
    "own", ["GPLv3", "AGPLv3+", "LGPLv2.1", "Proprietary", "CC-BY-NC-4.0", "MIT AND GPL-3.0-only"]
)
def test_any_declared_licence_outside_the_permitted_list_fails(own: str) -> None:
    def declared(_: str) -> str | None:
        return own

    problems = cl.check({"good", "dual", "odd"}, cl.parse_register(REGISTER), declared)
    assert f"good: its own metadata declares '{own}', which is not permitted" in problems


def test_register_row_that_disagrees_with_the_package_fails() -> None:
    def declared(name: str) -> str | None:
        return "Apache-2.0" if name == "good" else None

    problems = cl.check({"good", "dual", "odd"}, cl.parse_register(REGISTER), declared)
    assert problems == ["good: LICENSES.md says 'MIT' but it declares 'Apache-2.0'"]


def test_bsd_variants_and_alternative_order_count_as_agreement() -> None:
    register = REGISTER.replace("| good | MIT |", "| good | BSD-3-Clause OR Apache-2.0 |")

    def declared(name: str) -> str | None:
        return "Apache-2.0 OR BSD-2-Clause" if name == "good" else None

    assert cl.check({"good", "dual", "odd"}, cl.parse_register(register), declared) == []


def test_an_accepted_exception_is_not_cross_checked() -> None:
    def declared(name: str) -> str | None:
        return "PSF-2.0" if name == "odd" else None

    assert cl.check({"good", "dual", "odd"}, cl.parse_register(REGISTER), declared) == []


def test_stale_register_row_fails() -> None:
    assert _check({"good", "odd"}) == ["dual: listed in LICENSES.md but no longer a dependency"]


def test_lock_parsing_skips_workspace_members() -> None:
    lock = """
[[package]]
name = "Some_Dep"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "from-git"
source = { git = "https://example.test/x.git?rev=abc#abc" }

[[package]]
name = "from-url"
source = { url = "https://example.test/x.whl" }

[[package]]
name = "from-path"
source = { path = "vendor/x.whl" }

[[package]]
name = "meta-harness-api"
source = { editable = "apps/api" }

[[package]]
name = "meta-harness"
source = { virtual = "." }
"""
    assert cl.locked_packages(lock) == {"some-dep", "from-git", "from-url", "from-path"}


NODE_REGISTER = """
## Node packages

| Package | Licence | Scope |
|---|---|---|
| react | MIT | runtime |

## Build-tool licence exceptions

| Licence | Why |
|---|---|
| ISC | permissive |
"""


def _node(*packages: tuple[str, str | None, bool]) -> list[str]:
    return cl.check_node([cl.NodePackage(*p) for p in packages], cl.parse_register(NODE_REGISTER))


def test_node_shipped_and_build_packages_pass() -> None:
    assert _node(("react", "MIT", True), ("bundler", "MIT", False), ("colours", "ISC", False)) == []


def test_node_shipped_package_must_be_listed() -> None:
    assert _node(("react", "MIT", True), ("left-pad", "MIT", True)) == [
        "left-pad (node): ships in the bundle, not listed in LICENSES.md"
    ]


def test_node_shipped_package_cannot_use_a_build_tool_exception() -> None:
    register = NODE_REGISTER.replace("| react | MIT |", "| react | ISC |")
    problems = cl.check_node([cl.NodePackage("react", "ISC", True)], cl.parse_register(register))
    assert problems == ["react (node): licence 'ISC' is not permitted"]


def test_node_build_package_with_unaccepted_licence_fails() -> None:
    assert _node(("react", "MIT", True), ("tool", "GPL-3.0", False)) == [
        "tool (node): build-tool licence 'GPL-3.0' is not accepted"
    ]
    assert _node(("react", "MIT", True), ("tool", "CC-BY-4.0", False)) == [
        "tool (node): build-tool licence 'CC-BY-4.0' is not accepted"
    ]


def test_node_package_without_a_licence_fails() -> None:
    assert _node(("react", "MIT", True), ("mystery", None, False)) == [
        "mystery (node): no licence recorded in the lock file"
    ]


def test_node_lock_parsing_reads_names_licences_and_dev_flag() -> None:
    lock = (
        '{"packages": {"": {"name": "portal"}, '
        '"node_modules/react": {"license": "MIT"}, '
        '"node_modules/a/node_modules/@scope/b": {"license": "ISC", "dev": true}}}'
    )
    assert cl.node_packages(lock) == [
        cl.NodePackage("react", "MIT", True),
        cl.NodePackage("@scope/b", "ISC", False),
    ]


def test_repository_register_is_clean() -> None:
    args = ["--lock", str(ROOT / "uv.lock"), "--register", str(ROOT / "LICENSES.md")]
    args += ["--npm-lock", str(ROOT / "apps" / "portal" / "package-lock.json")]
    assert cl.main(args) == 0
