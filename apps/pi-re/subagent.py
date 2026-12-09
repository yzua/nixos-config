#!/usr/bin/env python3
"""Owned, bounded Flash jobs for pi-re (host mode, NOT a sandbox).

CLI: --config generated.json --state-dir <caller RE state> --cwd <absolute>
Task arrives on stdin. Only a fresh native session is supported; no resume API.
The launcher must honor PI_RE_CHILD_SESSION_DIR and disable delegation for children.
No auth/settings files are inspected, copied or changed by this helper.
"""

import argparse
import contextlib
import json
import os
import sys
import time
import uuid
from pathlib import Path

from flash_worker import (
    MODEL,
    PROMPT_BYTES,
    PROVIDER,
    ChildLogs,
    Events,
    bounded_summary,
    caller_paths,
    child_environment,
    clip,
    lease_slot,
    run_child,
    validate_sessions,
)
from private_fs import open_private, private_directory, verify_private_descriptor

DEADLINE_SECONDS = 180


def run_job(config_path, state_dir, cwd, task, *, deadline=DEADLINE_SECONDS, env=None):
    env = dict(os.environ if env is None else env)
    started = time.monotonic()
    if not 0 < deadline <= DEADLINE_SECONDS:
        raise ValueError("Deadline must be finite and no more than 180 seconds")
    if env.get("PI_RE_CHILD") == "1":
        raise ValueError("RE children cannot delegate")
    agent, expected_state = caller_paths(env)
    if (
        env.get("PI_PROFILE") != "pi-re"
        or state_dir != expected_state
        or env.get("PI_CODING_AGENT_DIR") != str(agent)
    ):
        raise ValueError("Helper requires the caller's RE profile and exact RE state directory")
    if not cwd.is_absolute() or not cwd.is_dir():
        raise ValueError("cwd must be an existing absolute directory")
    if not task.strip() or "\x00" in task or len(task.encode("utf-8")) > PROMPT_BYTES:
        raise ValueError("Task must be nonempty UTF-8 text of at most 64 KiB without NUL")
    # Only read the generated public runtime configuration, never profile/auth files.
    if env.get("PI_RE_CONFIG") and env["PI_RE_CONFIG"] != str(config_path):
        raise ValueError("Foreign runtime configuration overrides are not supported")
    if not config_path.is_absolute() or config_path.stat().st_size > 1024 * 1024:
        raise ValueError("Invalid generated RE configuration")
    config = json.loads(config_path.read_text())
    python = Path(config["python"])
    resources = Path(config["resources"])
    launcher = resources / "launcher.py"
    if not python.is_absolute() or not resources.is_absolute() or not launcher.is_file():
        raise ValueError("Require absolute configured Python and reviewed launcher resource")
    private_directory(state_dir)
    root = state_dir / "subagents"
    private_directory(root)
    with lease_slot(root, 2, "At most two RE children may run concurrently"):
        jobs = root / "jobs"
        private_directory(jobs)
        jobid = str(uuid.uuid4())
        job = jobs / jobid
        job.mkdir(mode=0o700)
        sessions = job / "sessions"
        private_directory(sessions)
        artifacts = {
            "prompt": job / "prompt.txt",
            "events": job / "events.jsonl",
            "stderr": job / "stderr.txt",
            "tools": job / "tool-text.txt",
            "result": job / "result.txt",
            "summary": job / "summary.json",
            "sessions": sessions,
        }
        with contextlib.ExitStack() as stack:
            files = {
                name: stack.enter_context(open_private(path, exclusive=True))
                for name, path in artifacts.items()
                if name != "sessions"
            }
            files["prompt"].write(task.encode("utf-8"))
            files["prompt"].flush()
            events = Events(files["tools"])
            logs = ChildLogs(files, events)
            # No shell, ambient agents, session controls or user-selectable model/resources.
            # Prefix prevents Pi's @file or /template prompt syntax from interpreting
            # caller text as a foreign file/resource selector, even after `--`.
            prompt = (
                "Delegated RE task (use only the stated authorization and owned resources):\n\n"
                + task
            )
            command = [
                str(python),
                str(launcher),
                "--provider",
                PROVIDER,
                "--model",
                MODEL,
                "--thinking",
                "high",
                "--print",
                "--mode",
                "json",
                "--",
                prompt,
            ]
            status, returncode = run_child(
                command,
                cwd=cwd,
                env=child_environment(config_path, sessions, env),
                logs=logs,
                deadline=started + deadline,
            )
            startup_error = ""
            if status == "unavailable":
                status = "error"
                startup_error = "Unable to launch or read the configured RE child"
            status = logs.finish(status, returncode)
            validate_sessions(sessions)
            result = events.final or events.preview
            files["result"].write(result.encode("utf-8"))
            summary = bounded_summary(
                {
                    "jobid": jobid,
                    "status": status,
                    "provider": PROVIDER,
                    "model": MODEL,
                    "thinking": "high",
                    "executionMode": "host-not-sandbox",
                    "exitCode": returncode,
                    "durationSeconds": round(time.monotonic() - started, 3),
                    "stopReason": clip(events.stop_reason, 64)
                    if isinstance(events.stop_reason, str)
                    else None,
                    "error": "Unexpected child model/provider"
                    if events.model_mismatch
                    else startup_error or events.error,
                    "result": result,
                    "logTruncated": logs.truncated,
                    "parsePartial": events.partial,
                    "usage": events.usage,
                    "artifacts": {name: str(path) for name, path in artifacts.items()},
                }
            )
            files["summary"].write(json.dumps(summary, ensure_ascii=False).encode("utf-8"))
            for name, stream in files.items():
                stream.flush()
                verify_private_descriptor(stream.fileno(), artifacts[name])
            private_directory(sessions)
            return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--cwd", type=Path, required=True)
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(PROMPT_BYTES + 1)
        if len(raw) > PROMPT_BYTES:
            raise ValueError("Task exceeds 64 KiB")
        summary = run_job(args.config, args.state_dir, args.cwd, raw.decode("utf-8"))
        print(json.dumps(summary, ensure_ascii=False))
        return 0 if summary["status"] in ("ok", "partial") else 1
    except (ValueError, OSError, KeyError, TypeError) as error:
        # No raw provider logs, task or configuration contents in blocked diagnostics.
        print(
            json.dumps(
                {
                    "jobid": None,
                    "status": "blocked",
                    "provider": PROVIDER,
                    "model": MODEL,
                    "executionMode": "host-not-sandbox",
                    "error": clip(str(error), 2048),
                    "artifacts": {},
                }
            )
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
