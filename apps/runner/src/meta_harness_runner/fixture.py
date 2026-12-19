"""A small fixture repository for trials and tests: a bare repository with one
commit on `main`. Seeding is a no-op when the repository exists."""

import os
import subprocess
import tempfile
from pathlib import Path

FILES = {
    "README.md": "# Permits\n\nA tiny service used to try the lane end to end.\n",
    "permits/__init__.py": "",
    "permits/fees.py": (
        "def renewal_fee(months: int) -> int:\n"
        '    """The fee, in whole currency units, for a renewal of this length."""\n'
        "    return 10 * months\n"
    ),
    "tests/__init__.py": "",
    "tests/test_fees.py": (
        "import unittest\n\n"
        "from permits.fees import renewal_fee\n\n\n"
        "class RenewalFee(unittest.TestCase):\n"
        "    def test_fee_grows_with_length(self) -> None:\n"
        "        self.assertEqual(renewal_fee(3), 30)\n"
    ),
}


def seed_fixture_repo(bare: Path) -> None:
    if (bare / "HEAD").exists():
        return
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "fixture",
        "GIT_AUTHOR_EMAIL": "fixture@localhost",
        "GIT_COMMITTER_NAME": "fixture",
        "GIT_COMMITTER_EMAIL": "fixture@localhost",
    }

    def git(*args: str, cwd: Path) -> None:
        subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)

    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch) / "work"
        work.mkdir()
        for name, content in FILES.items():
            path = work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        git("init", "--quiet", "--initial-branch=main", cwd=work)
        git("add", "--all", cwd=work)
        git("commit", "--quiet", "-m", "Initial fixture", cwd=work)
        bare.parent.mkdir(parents=True, exist_ok=True)
        git("clone", "--quiet", "--bare", str(work), str(bare), cwd=work)
