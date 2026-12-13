#!/usr/bin/env python3
"""Remove linked Git worktrees that hold nothing worth keeping.

A worktree is removed only when every check passes: not locked, no rebase or
merge in progress, no changed or untracked files (tracked files deleted by
/tmp aging count as nothing to keep), no ignored files beyond regenerable build
output, its HEAD reachable from a remote ref or kept on its branch, no process
or Herdr pane inside it, and idle for --min-idle-days. Removing a worktree
never deletes its branch.

With --delete-merged-branches, a local branch is deleted only when its work is
already in the remote default branch (merged, squash-merged or rebased), it is
not checked out anywhere, and it has been idle for --min-idle-days. Each
deletion prints the old commit, so `git branch NAME COMMIT` restores it.
"""

import argparse
import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REGENERABLE = {
    "node_modules",
    "result",
    ".direnv",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "target",
    ".next",
    ".turbo",
    ".cache",
    "coverage",
    ".nyc_output",
    ".pnpm-store",
    ".terraform",
}
IN_PROGRESS = (
    "rebase-merge",
    "rebase-apply",
    "MERGE_HEAD",
    "CHERRY_PICK_HEAD",
    "REVERT_HEAD",
    "BISECT_LOG",
)


def git(*args, cwd):
    return subprocess.run(
        ["git", "--no-optional-locks", *args], cwd=cwd, capture_output=True, text=True
    )


def list_worktrees(repo):
    """Linked worktrees of repo (the main worktree excluded)."""
    worktrees, current = [], None
    for line in git("worktree", "list", "--porcelain", cwd=repo).stdout.splitlines():
        if line.startswith("worktree "):
            current = {"path": line[len("worktree ") :]}
            worktrees.append(current)
        elif current is not None and line:
            key, _, value = line.partition(" ")
            current[key] = value or True
    return worktrees[1:]


def in_use_paths(herdr):
    paths = set()
    for link in glob.glob("/proc/[0-9]*/cwd"):
        try:
            paths.add(os.readlink(link))
        except OSError:
            pass
    if herdr:
        result = subprocess.run([herdr, "pane", "list"], capture_output=True, text=True)
        try:
            for pane in json.loads(result.stdout)["result"]["panes"]:
                paths.update(filter(None, (pane.get("cwd"), pane.get("foreground_cwd"))))
        except (ValueError, KeyError, TypeError):
            # Unknown pane state: treat every worktree as possibly in use.
            return None
    return paths


def keep_reasons(worktree, in_use, min_idle_days, now):
    """Every reason to keep the worktree; an empty list means safe to remove."""
    path = worktree["path"]
    reasons = []
    if worktree.get("locked"):
        reasons.append("locked")
    if worktree.get("prunable") or not os.path.isdir(path):
        return ["missing"]
    if in_use is None or any(p == path or p.startswith(path + "/") for p in in_use):
        reasons.append("in-use")
    gitdir = git("rev-parse", "--absolute-git-dir", cwd=path).stdout.strip()
    if not gitdir:
        return reasons + ["unreadable"]
    reasons += [
        f"in-progress:{op}" for op in IN_PROGRESS if os.path.exists(os.path.join(gitdir, op))
    ]
    # The reflog is rewritten by git gc, so only index and HEAD mark activity.
    stamps = [
        os.path.getmtime(os.path.join(gitdir, f))
        for f in ("index", "HEAD")
        if os.path.exists(os.path.join(gitdir, f))
    ]
    if not stamps or (now - max(stamps)) / 86400 < min_idle_days:
        reasons.append("recent")
    status = git(
        "status", "--porcelain=v1", "--ignored=matching", "--untracked-files=normal", cwd=path
    )
    if status.returncode != 0:
        return reasons + ["status-error"]
    lines = status.stdout.splitlines()
    if any(not line.startswith("!! ") and line[:2] != " D" for line in lines):
        reasons.append("changes")
    ignored = [line[3:] for line in lines if line.startswith("!! ")]
    if any(not set(entry.rstrip("/").split("/")) & REGENERABLE for entry in ignored):
        reasons.append("local-files")
    head = git("rev-parse", "HEAD", cwd=path).stdout.strip()
    on_remote = git(
        "for-each-ref", "--contains", head, "--count=1", "refs/remotes", cwd=path
    ).stdout.strip()
    if not head or (not on_remote and not worktree.get("branch")):
        reasons.append("unpushed-detached")
    return reasons


def missing_tracked_only(path):
    lines = git("status", "--porcelain=v1", cwd=path).stdout.splitlines()
    return bool(lines) and all(line[:2] == " D" for line in lines)


def repos_owning(pattern_root, pattern):
    """Main repositories owning the linked worktrees whose .git file matches."""
    repos = set()
    # glob.glob checks the literal ".git" with lexists, so worktree directories
    # are never listed and /tmp aging timestamps stay untouched.
    for gitfile in map(Path, glob.glob(os.path.join(pattern_root, pattern))):
        if not gitfile.is_file():
            continue
        common = git(
            "rev-parse", "--path-format=absolute", "--git-common-dir", cwd=gitfile.parent
        ).stdout.strip()
        if common:
            repos.add(str(Path(common).parent))
    return repos


def default_branch(repo):
    """The remote default branch ref, or None when the repo has no usable remote."""
    for ref in (
        "refs/remotes/origin/HEAD",
        "refs/remotes/origin/main",
        "refs/remotes/origin/master",
    ):
        if git("rev-parse", "--verify", "-q", ref, cwd=repo).returncode == 0:
            return ref
    return None


def last_update(repo, ref, committed):
    """Latest of the tip's commit time and the branch's last reflog entry."""
    reflog = git("reflog", "show", "--date=unix", "--format=%gd", "-1", ref, cwd=repo).stdout
    stamp = reflog.strip().rpartition("@{")[2].rstrip("}")
    return max(committed, int(stamp) if stamp.isdigit() else 0)


def is_merged(repo, base, tip, base_tree):
    if git("merge-base", "--is-ancestor", tip, base, cwd=repo).returncode == 0:
        return True
    # Squash merge: merging the branch into the base changes nothing.
    merged = git("merge-tree", "--write-tree", base, tip, cwd=repo)
    if merged.returncode == 0 and merged.stdout.split("\n", 1)[0] == base_tree:
        return True
    # Rebase merge: every commit has an equivalent patch in the base.
    cherry = git("cherry", base, tip, cwd=repo)
    lines = cherry.stdout.splitlines()
    return (
        cherry.returncode == 0 and bool(lines) and not any(line.startswith("+") for line in lines)
    )


def merged_branches(repo, min_idle_days, now):
    """(name, commit) of idle local branches whose work is already in the default branch."""
    base = default_branch(repo)
    if not base:
        return []
    base_name = git("rev-parse", "--abbrev-ref", base, cwd=repo).stdout.strip().partition("/")[2]
    base_tree = git("rev-parse", f"{base}^{{tree}}", cwd=repo).stdout.strip()
    refs = git(
        "for-each-ref",
        "--format=%(refname:short)%00%(objectname)%00%(worktreepath)%00%(committerdate:unix)",
        "refs/heads",
        cwd=repo,
    ).stdout
    found = []
    for line in refs.splitlines():
        name, tip, worktree, committed = line.split("\0")
        if name in (base_name, "main", "master") or worktree:
            continue
        idle = (now - last_update(repo, f"refs/heads/{name}", int(committed or 0))) / 86400
        if idle >= min_idle_days and is_merged(repo, base, tip, base_tree):
            found.append((name, tip))
    return found


def delete_merged_branches(repo, min_idle_days, now, dry_run):
    deleted = failed = 0
    for name, tip in merged_branches(repo, min_idle_days, now):
        if dry_run:
            print(f"would delete branch {name} in {repo} (was {tip})")
            deleted += 1
            continue
        # Deletes only if the branch still points at the checked commit.
        result = git("update-ref", "-d", f"refs/heads/{name}", tip, cwd=repo)
        if result.returncode == 0:
            print(f"deleted branch {name} in {repo} (was {tip})")
            deleted += 1
        else:
            print(f"failed branch {name} in {repo}: {result.stderr.strip()}", file=sys.stderr)
            failed += 1
    return deleted, failed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--repo", action="append", default=[], help="main checkout to clean (repeatable)"
    )
    parser.add_argument(
        "--worktree-root", help="clean repos owning worktrees under ROOT/<repo>/<task>"
    )
    parser.add_argument(
        "--scan",
        action="append",
        default=[],
        help="clean repos owning worktrees directly under DIR (repeatable)",
    )
    parser.add_argument("--min-idle-days", type=float, default=7)
    parser.add_argument("--herdr", help="herdr binary, to skip worktrees open in a pane")
    parser.add_argument(
        "--delete-merged-branches",
        action="store_true",
        help="also delete idle local branches already in the remote default branch",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    repos = {r for r in args.repo if os.path.isdir(os.path.join(r, ".git"))}
    if args.worktree_root and os.path.isdir(args.worktree_root):
        repos |= repos_owning(args.worktree_root, "*/*/.git")
    for directory in args.scan:
        if os.path.isdir(directory):
            repos |= repos_owning(directory, "*/.git")
    in_use = in_use_paths(args.herdr)
    now = time.time()
    removed = kept = failed = 0
    for repo in sorted(repos):
        for worktree in list_worktrees(repo):
            reasons = keep_reasons(worktree, in_use, args.min_idle_days, now)
            if reasons:
                kept += 1
                continue
            path = worktree["path"]
            if args.dry_run:
                print(f"would remove {path}")
                removed += 1
                continue
            force = ["--force"] if missing_tracked_only(path) else []
            result = subprocess.run(
                ["git", "worktree", "remove", *force, path],
                cwd=repo,
                capture_output=True,
                text=True,
            )
            if result.returncode == 0:
                print(f"removed {path}")
                removed += 1
            else:
                print(f"failed {path}: {result.stderr.strip()}", file=sys.stderr)
                failed += 1
    print(
        f"{'would remove' if args.dry_run else 'removed'} {removed}, kept {kept}, failed {failed}"
    )
    if args.delete_merged_branches:
        branches = 0
        for repo in sorted(repos):
            done, bad = delete_merged_branches(repo, args.min_idle_days, now, args.dry_run)
            branches += done
            failed += bad
        print(f"{'would delete' if args.dry_run else 'deleted'} {branches} merged branches")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
