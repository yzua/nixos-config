#!/usr/bin/env python3
"""Ask an agent to report unreported Git state before it ends a turn.

Reads one hook JSON object on stdin (cwd, session_id, transcript_path,
stop_hook_active, last_assistant_message). Prints a block decision for Claude
Code and Codex, or the plain reminder for Pi; prints nothing to let the turn end.
It never commits, pushes or changes the repository.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

STATE_LINE = re.compile(r"^[\s>*_`-]*State\b[*_`]*\s*:", re.MULTILINE)


def git(cwd, *args):
    try:
        result = subprocess.run(
            ["git", "-C", cwd, *args], capture_output=True, text=True, timeout=8
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.rstrip("\n") if result.returncode == 0 else None


def transcript_lines(path):
    try:
        with open(path, "rb") as handle:
            first = handle.readline().decode("utf-8", "replace")
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - 400_000))
            tail = handle.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return "", []
    return first, tail


def started_at(first_line):
    """Session start from the transcript's first record, if it carries one."""
    match = re.search(r'"timestamp"\s*:\s*"([^"]+)"', first_line)
    if not match:
        return None
    try:
        return datetime.fromisoformat(match[1].replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def last_assistant_text(tail):
    for line in reversed(tail):
        if '"assistant"' not in line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        texts = []

        def walk(node):
            if isinstance(node, dict):
                if isinstance(node.get("text"), str):
                    texts.append(node["text"])
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(record)
        if texts:
            return "\n".join(texts)
    return ""


def changed_since(top, status, start):
    """True when the session itself touched the work tree or made a commit."""
    if start is None:
        return True
    head_time = git(top, "log", "-1", "--format=%ct")
    if head_time and float(head_time) >= start:
        return True
    for row in status.splitlines():
        path = row[3:].split(" -> ")[-1].strip('"')
        try:
            if os.lstat(os.path.join(top, path)).st_mtime >= start:
                return True
        except OSError:
            return True  # A deletion has no mtime to compare.
    return False


def main():
    agent = sys.argv[1] if len(sys.argv) > 1 else "claude"
    try:
        event = json.load(sys.stdin)
    except ValueError:
        event = {}
    if not isinstance(event, dict) or event.get("stop_hook_active"):
        return
    cwd = event.get("cwd") or os.getcwd()
    top = git(cwd, "rev-parse", "--show-toplevel")
    if not top:
        return
    status = git(top, "status", "--porcelain") or ""
    ahead = git(top, "rev-list", "--count", "@{upstream}..HEAD")
    unpushed = int(ahead) if ahead and ahead.isdigit() else 0
    if not status and not unpushed:
        return

    head = git(top, "rev-parse", "HEAD") or ""
    fingerprint = hashlib.sha256(f"{top}\n{head}\n{status}\n{unpushed}".encode()).hexdigest()
    state_home = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    session = re.sub(r"[^A-Za-z0-9_.-]", "_", str(event.get("session_id") or "unknown"))[:120]
    marker = Path(state_home) / "agent-done-check" / f"{agent}-{session}"
    try:
        if marker.read_text() == fingerprint:
            return  # Already reported, or asked about, this exact state.
    except OSError:
        pass
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(fingerprint)
    except OSError:
        return  # Without a marker the reminder could repeat forever.

    first, tail = transcript_lines(event.get("transcript_path") or "")
    if not changed_since(top, status, started_at(first)):
        return
    message = event.get("last_assistant_message")
    if not isinstance(message, str) or not message:
        message = last_assistant_text(tail)
    if STATE_LINE.search(message):
        return

    branch = git(top, "rev-parse", "--abbrev-ref", "HEAD") or "?"
    parts = []
    if status:
        parts.append(f"{len(status.splitlines())} uncommitted file(s)")
    if unpushed:
        parts.append(f"{unpushed} commit(s) not pushed")
    reason = (
        f"Git state in {top} on {branch}: {', '.join(parts)}. "
        "End your reply with a `State:` line that says what is committed, pushed and "
        "activated, and the next step. Report only: do not commit or push unless I asked."
    )
    if agent == "pi":
        print(reason)
    else:
        print(json.dumps({"decision": "block", "reason": reason}))


if __name__ == "__main__":
    main()
