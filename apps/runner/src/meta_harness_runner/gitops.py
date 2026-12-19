"""Git, as the runner uses it: outside the sandbox, with the repository data
kept out of the workspace.

The workspace the harness sees is a plain directory of files. The git
directory sits beside it, so nothing the agent writes (hooks, config) is ever
run by git, and no remote or credential is visible in the sandbox.
"""

import os
import subprocess
from pathlib import Path

from meta_harness_contract import DiffStats


class GitError(Exception):
    pass


class Checkout:
    def __init__(self, git_dir: Path, work_tree: Path, config: Path) -> None:
        self._git_dir = git_dir
        self._work_tree = work_tree
        self._env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(config.parent),
            "GIT_CONFIG_GLOBAL": str(config),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "runner",
            "GIT_AUTHOR_EMAIL": "runner@localhost",
            "GIT_COMMITTER_NAME": "runner",
            "GIT_COMMITTER_EMAIL": "runner@localhost",
        }

    @staticmethod
    def write_config(config: Path) -> None:
        """Runner-wide git settings: no hooks, and work trees owned by the
        sandbox user are accepted."""
        config.write_text("[core]\n\thooksPath = /dev/null\n[safe]\n\tdirectory = *\n")

    def _git(self, *args: str, scoped: bool = True, raw: bool = False) -> str:
        scope = [f"--git-dir={self._git_dir}", f"--work-tree={self._work_tree}"] if scoped else []
        done = subprocess.run(
            ["git", *scope, *args], capture_output=True, text=True, env=self._env, timeout=600
        )
        if done.returncode != 0:
            raise GitError(f"git {args[0]} failed: {done.stderr.strip()[-500:]}")
        return done.stdout if raw else done.stdout.strip()

    def clone(self, url: str, base_ref: str, branch: str) -> str:
        """Clone at the base ref, start the branch, and return the base commit."""
        self._git(
            "clone", "--quiet", "--branch", base_ref,
            f"--separate-git-dir={self._git_dir}", url, str(self._work_tree),
            scoped=False,
        )  # fmt: skip
        (self._work_tree / ".git").unlink()  # the pointer file; the sandbox sees no git at all
        self._git("remote", "remove", "origin")
        self._git("checkout", "--quiet", "-b", branch)
        return self._git("rev-parse", "HEAD")

    def changed_paths(self) -> list[str]:
        out = self._git("status", "--porcelain", "--untracked-files=all", "-z", raw=True)
        return [entry[3:] for entry in out.split("\0") if entry]

    def commit_all(self, message: str) -> str | None:
        """Commit everything in the work tree. None when nothing changed."""
        self._git("add", "--all")
        if not self._git("status", "--porcelain"):
            return None
        self._git("commit", "--quiet", "-m", message)
        return self._git("rev-parse", "HEAD")

    def diff_stats(self, base: str) -> DiffStats:
        files = insertions = deletions = 0
        for line in self._git("diff", "--numstat", base, "HEAD").splitlines():
            added, removed, _ = line.split("\t", 2)
            files += 1
            insertions += int(added) if added.isdigit() else 0
            deletions += int(removed) if removed.isdigit() else 0
        return DiffStats(files=files, insertions=insertions, deletions=deletions)

    def push(self, url: str, branch: str) -> None:
        # The branch belongs to this run; a later attempt replaces an earlier one.
        self._git("push", "--quiet", "--force", url, f"{branch}:refs/heads/{branch}")
