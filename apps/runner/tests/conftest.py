from pathlib import Path

import pytest

from meta_harness_runner.artefacts import DirArtefactStore
from meta_harness_runner.execute import Deps
from meta_harness_runner.fixture import seed_fixture_repo
from meta_harness_runner.testing import Bench, FakeEffects, SubprocessSandbox


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    repo = tmp_path / "repos" / "demo.git"
    seed_fixture_repo(repo)
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    sandbox = SubprocessSandbox()
    effects = FakeEffects()
    artefacts = tmp_path / "artefacts"
    deps = Deps(sandbox, DirArtefactStore(artefacts), effects, jobs, tmp_path / "repos")
    return Bench(deps, sandbox, effects, repo, artefacts)
