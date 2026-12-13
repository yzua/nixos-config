#!/usr/bin/env python3
"""Check the worktree janitor removes only worktrees that hold nothing worth keeping."""

import contextlib
import importlib.util
import io
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "home-manager/modules/ai/worktree-janitor.py"
spec = importlib.util.spec_from_file_location("worktree_janitor", SOURCE)
janitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(janitor)

ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}
OLD = time.time() - 30 * 86400


def run(*args, cwd):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Janitor(unittest.TestCase):
    def setUp(self):
        self.saved_env = os.environ.copy()
        os.environ.update(ENV)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self.saved_env)))
        temporary = tempfile.TemporaryDirectory(prefix="worktree-janitor-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        remote = self.root / "remote.git"
        run("git", "init", "-q", "--bare", "-b", "main", str(remote), cwd=self.root)
        self.repo = self.root / "repo"
        run("git", "clone", "-q", str(remote), str(self.repo), cwd=self.root)
        (self.repo / ".gitignore").write_text(".env\nnode_modules/\n")
        (self.repo / "tracked.txt").write_text("base\n")
        run("git", "add", ".", cwd=self.repo)
        run("git", "commit", "-qm", "base", cwd=self.repo)
        run("git", "push", "-q", "origin", "main", cwd=self.repo)
        self.trees = self.root / "trees"

    def worktree(self, name, *, branch=True, push=False, age=True):
        path = self.trees / name
        if branch:
            run("git", "worktree", "add", "-q", "-b", name, str(path), "main", cwd=self.repo)
            if push:
                run("git", "push", "-q", "origin", name, cwd=path)
        else:
            run("git", "worktree", "add", "-q", "--detach", str(path), "main", cwd=self.repo)
        if age:
            self.age(path)
        return path

    def age(self, path):
        gitdir = Path(run("git", "rev-parse", "--absolute-git-dir", cwd=path))
        run("git", "status", "-s", cwd=path)  # settle the index before aging it
        for name in ("index", "HEAD"):
            os.utime(gitdir / name, (OLD, OLD))

    def commit(self, path, name):
        (path / name).write_text("work\n")
        run("git", "add", name, cwd=path)
        run("git", "commit", "-qm", name, cwd=path)

    def clean(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return janitor.main(["--repo", str(self.repo), "--min-idle-days", "7"])

    def test_removes_only_worktrees_with_nothing_to_keep(self):
        pushed = self.worktree("pushed", push=True)
        branch_only = self.worktree("branch-only")
        self.commit(branch_only, "local.txt")
        self.age(branch_only)
        aged_out = self.worktree("aged-out", push=True)
        (aged_out / "tracked.txt").unlink()
        build_output = self.worktree("build-output")
        (build_output / "node_modules").mkdir()
        (build_output / "node_modules" / "x.js").write_text("")

        modified = self.worktree("modified")
        (modified / "tracked.txt").write_text("edit\n")
        untracked = self.worktree("untracked")
        (untracked / "new.txt").write_text("new\n")
        secret = self.worktree("secret")
        (secret / ".env").write_text("TOKEN=1\n")
        detached = self.worktree("detached", branch=False, age=False)
        self.commit(detached, "orphan.txt")
        self.age(detached)
        recent = self.worktree("recent", age=False)
        locked = self.worktree("locked")
        run("git", "worktree", "lock", str(locked), cwd=self.repo)

        self.assertEqual(self.clean(), 0)

        for gone in (pushed, branch_only, aged_out, build_output):
            self.assertFalse(gone.exists(), gone.name)
        for kept in (modified, untracked, secret, detached, recent, locked):
            self.assertTrue(kept.exists(), kept.name)
        # Removing a worktree never deletes its branch or its local commits.
        self.assertIn(
            "local.txt", run("git", "show", "--stat", "--format=", "branch-only", cwd=self.repo)
        )

    def test_unknown_pane_state_keeps_everything(self):
        path = self.worktree("pushed", push=True)
        worktree = next(w for w in janitor.list_worktrees(self.repo) if w["path"] == str(path))
        self.assertIn("in-use", janitor.keep_reasons(worktree, None, 7, time.time()))
        self.assertIn("in-use", janitor.keep_reasons(worktree, {str(path / "sub")}, 7, time.time()))

    def test_dry_run_removes_nothing(self):
        path = self.worktree("pushed", push=True)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            janitor.main(["--repo", str(self.repo), "--dry-run"])
        self.assertTrue(path.exists())
        self.assertIn(f"would remove {path}", out.getvalue())

    def branch(self, name, files):
        run("git", "switch", "-q", "-c", name, "main", cwd=self.repo)
        for file in files:
            self.commit(self.repo, file)
        run("git", "switch", "-q", "main", cwd=self.repo)

    def test_deletes_only_idle_branches_already_merged(self):
        self.branch("fast-forward", ["ff.txt"])
        self.branch("squashed", ["s1.txt", "s2.txt"])
        self.branch("rebased", ["r.txt"])
        self.branch("unmerged", ["u.txt"])
        self.branch("checked-out", ["c.txt"])
        run("git", "merge", "-q", "--ff-only", "fast-forward", cwd=self.repo)
        self.commit(self.repo, "main-only.txt")
        run("git", "merge", "-q", "--squash", "squashed", cwd=self.repo)
        run("git", "commit", "-qm", "squash", cwd=self.repo)
        run("git", "cherry-pick", "rebased", cwd=self.repo)
        run("git", "merge", "-q", "--no-ff", "-m", "merge", "checked-out", cwd=self.repo)
        run("git", "push", "-q", "origin", "main", cwd=self.repo)
        run("git", "worktree", "add", "-q", str(self.trees / "c"), "checked-out", cwd=self.repo)
        tips = {b: run("git", "rev-parse", b, cwd=self.repo) for b in ("squashed", "unmerged")}

        later = time.time() + 30 * 86400
        self.assertEqual(janitor.merged_branches(self.repo, 7, time.time()), [])
        self.assertEqual(
            sorted(n for n, _ in janitor.merged_branches(self.repo, 7, later)),
            ["fast-forward", "rebased", "squashed"],
        )
        with contextlib.redirect_stdout(io.StringIO()) as out:
            janitor.delete_merged_branches(self.repo, 7, later, dry_run=False)
        branches = run("git", "branch", "--format=%(refname:short)", cwd=self.repo).split()
        self.assertEqual(sorted(branches), ["checked-out", "main", "unmerged"])
        self.assertIn(f"(was {tips['squashed']})", out.getvalue())
        self.assertEqual(run("git", "rev-parse", "unmerged", cwd=self.repo), tips["unmerged"])

    def test_branch_moved_since_check_is_kept(self):
        self.branch("moved", ["m.txt"])
        run("git", "merge", "-q", "--ff-only", "moved", cwd=self.repo)
        run("git", "push", "-q", "origin", "main", cwd=self.repo)
        later = time.time() + 30 * 86400
        [(name, tip)] = janitor.merged_branches(self.repo, 7, later)
        run("git", "switch", "-q", "moved", cwd=self.repo)
        self.commit(self.repo, "new.txt")
        run("git", "switch", "-q", "main", cwd=self.repo)
        original = janitor.merged_branches
        janitor.merged_branches = lambda *_: [(name, tip)]
        self.addCleanup(setattr, janitor, "merged_branches", original)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(janitor.delete_merged_branches(self.repo, 7, later, False), (0, 1))
        self.assertIn("moved", run("git", "branch", cwd=self.repo))

    def test_discovers_repos_from_worktree_root_and_scan(self):
        nested = self.root / "wt" / "repo" / "task"
        nested.parent.mkdir(parents=True)
        run("git", "worktree", "add", "-q", "-b", "nested", str(nested), "main", cwd=self.repo)
        flat = self.root / "scan" / "task"
        flat.parent.mkdir()
        run("git", "worktree", "add", "-q", "-b", "flat", str(flat), "main", cwd=self.repo)
        expected = {str(self.repo)}
        self.assertEqual(janitor.repos_owning(self.root / "wt", "*/*/.git"), expected)
        self.assertEqual(janitor.repos_owning(self.root / "scan", "*/.git"), expected)


if __name__ == "__main__":
    unittest.main()
