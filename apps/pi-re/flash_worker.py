"""Shared pieces of pi-re's fixed-model Flash child runs (host mode, NOT a sandbox).

Runtime RE jobs (subagent.py) and named research turns (research.py) both start
one owned launcher/Pi child, cap its JSONL events and stderr into private files,
and classify the bounded result. Only their policies (prompt, tools, resume and
storage budgets) differ.
"""

import contextlib
import fcntl
import json
import math
import os
import signal
import subprocess
import time
from pathlib import Path

from private_fs import open_private, private_directory, require_private, safe_path
from process import owned_group, relay

PROVIDER = "zai"
MODEL = "glm-5.3-flash"
RESULT_BYTES = 16 * 1024
PROMPT_BYTES = 64 * 1024
LINE_BYTES = 256 * 1024
LOG_BYTES = 2 * 1024 * 1024
STDERR_BYTES = 256 * 1024
TEXT_BYTES = 64 * 1024
SESSION_ENV = (
    "PI_SESSION_FILE",
    "PI_SESSION_ID",
    "PI_PROVIDER",
    "PI_MODEL",
    "PI_REASONING_LEVEL",
    "PI_CODING_AGENT_SESSION_DIR",
    "PI_RE_CHILD_SESSION_DIR",
)


def caller_paths(env):
    home = Path(env["HOME"])
    data = Path(env.get("XDG_DATA_HOME") or home / ".local/share")
    state = Path(env.get("XDG_STATE_HOME") or home / ".local/state")
    if not all(p.is_absolute() for p in (home, data, state)):
        raise ValueError("Caller RE paths must be absolute")
    return home / ".pi/agent", state / "pi-re"


@contextlib.contextmanager
def lease_slot(directory, count, busy):
    """Kernel-held capacity leases, not PID files: crashes release them; never kill owners."""
    for number in range(count):
        with open_private(directory / f"slot-{number}.lock") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            yield lock
            return
    raise ValueError(busy)


def clip(text, limit):
    return text.encode("utf-8", errors="replace")[:limit].decode("utf-8", errors="ignore")


def text_content(content):
    if isinstance(content, str):
        return clip(content, TEXT_BYTES)
    parts = []
    remaining = TEXT_BYTES
    if isinstance(content, list):
        for block in content:
            if (
                isinstance(block, dict)
                and block.get("type") == "text"
                and isinstance(block.get("text"), str)
            ):
                piece = clip(block["text"], remaining)
                parts.append(piece)
                remaining -= len(piece.encode("utf-8"))
                if remaining <= 0:
                    break
    return clip("\n".join(parts), TEXT_BYTES)


class Events:
    """Bounded LF-only JSONL parser. Completed messages replace delta previews."""

    def __init__(self, tools):
        self.buffer = bytearray()
        self.dropping = False
        self.partial = False
        self.final = ""
        self.preview = ""
        self.stop_reason = None
        self.error = ""
        self.assistants = 0
        self.run_messages = 0
        self.model_mismatch = False
        self.tools = tools
        self.tool_bytes = 0
        self.usage = {
            "input": 0,
            "output": 0,
            "cacheRead": 0,
            "cacheWrite": 0,
            "totalTokens": 0,
            "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": 0},
        }

    def feed(self, chunk):
        # Oversized records are discarded through LF, never accumulated without bound.
        for part in chunk.split(b"\n")[:-1]:
            self.segment(part, True)
        self.segment(chunk.rsplit(b"\n", 1)[-1], False)

    def segment(self, part, complete):
        if not self.dropping:
            if len(self.buffer) + len(part) > LINE_BYTES:
                self.buffer.clear()
                self.dropping = True
                self.partial = True
            else:
                self.buffer.extend(part)
        if complete:
            if not self.dropping:
                self.line(bytes(self.buffer))
            self.buffer.clear()
            self.dropping = False

    def finish(self):
        if self.buffer and not self.dropping:
            self.line(bytes(self.buffer))
        self.buffer.clear()

    def message(self, message):
        if not isinstance(message, dict):
            self.partial = True
            return
        role = message.get("role")
        if role == "assistant":
            self.assistants += 1
            self.run_messages += 1
            self.final = text_content(message.get("content"))
            self.preview = ""
            self.stop_reason = message.get("stopReason")
            self.error = clip(str(message.get("errorMessage") or ""), 2048)
            if (
                message.get("model", MODEL) != MODEL
                or message.get("provider", PROVIDER) != PROVIDER
            ):
                self.model_mismatch = True
            usage = message.get("usage")
            if isinstance(usage, dict):
                for key in self.usage:
                    value = usage.get(key)
                    if key == "cost":
                        if isinstance(value, dict):
                            for cost_key in self.usage["cost"]:
                                amount = value.get(cost_key)
                                if (
                                    isinstance(amount, (int, float))
                                    and not isinstance(amount, bool)
                                    and math.isfinite(amount)
                                    and amount >= 0
                                ):
                                    self.usage["cost"][cost_key] = min(
                                        1e15, self.usage["cost"][cost_key] + amount
                                    )
                    elif (
                        isinstance(value, (int, float))
                        and not isinstance(value, bool)
                        and math.isfinite(value)
                        and value >= 0
                    ):
                        self.usage[key] = min(1e15, self.usage[key] + value)
        elif role == "toolResult":
            self.tool_text(message.get("content"))

    def tool_text(self, content):
        data = (text_content(content) + "\n").encode("utf-8")
        remaining = TEXT_BYTES - self.tool_bytes
        self.tools.write(data[:remaining])
        self.tool_bytes += min(len(data), remaining)
        if len(data) > remaining:
            self.partial = True

    def line(self, data):
        if not data.strip():
            return
        try:
            event = json.loads(data)
        except (ValueError, UnicodeError, RecursionError):
            self.partial = True
            return
        if not isinstance(event, dict):
            self.partial = True
            return
        kind = event.get("type")
        if kind == "agent_start":
            self.run_messages = 0
        elif kind in ("message_end", "tool_result_end"):
            self.message(event.get("message"))
        elif kind == "agent_end" and not self.run_messages:
            messages = event.get("messages")
            if isinstance(messages, list):
                for message in messages:
                    self.message(message)
        elif kind == "tool_execution_end":
            result = event.get("result")
            if isinstance(result, dict):
                self.tool_text(result.get("content"))
        elif kind == "message_update":
            delta = event.get("assistantMessageEvent")
            if isinstance(delta, dict):
                if delta.get("type") == "text_delta" and isinstance(delta.get("delta"), str):
                    self.preview = clip(self.preview + delta["delta"], TEXT_BYTES)
                elif delta.get("type") == "error":
                    self.stop_reason = delta.get("reason", "error")
                    error = delta.get("error")
                    self.error = clip(
                        str(error.get("errorMessage") or "Provider stream error")
                        if isinstance(error, dict)
                        else "Provider stream error",
                        2048,
                    )
        elif kind == "auto_retry_end" and event.get("success") is False:
            self.stop_reason = "error"
            self.error = clip(str(event.get("finalError") or "Retries exhausted"), 2048)


def bounded_summary(summary):
    """Cap the entire serialized result, including JSON escaping and metadata."""
    summary["resultTruncated"] = False
    while len(json.dumps(summary, ensure_ascii=False).encode("utf-8")) > RESULT_BYTES:
        summary["resultTruncated"] = True
        text = summary["result"]
        if not text:
            raise ValueError("RE artifact metadata exceeds result budget")
        summary["result"] = clip(text, max(0, len(text.encode("utf-8")) - 1024))
    return summary


def validate_sessions(directory):
    """Only publish a session artifact root with private, safe native files beneath it."""
    count = 0
    for root, directories, files in os.walk(directory, followlinks=False):
        private_directory(Path(root))
        for name in directories:
            private_directory(Path(root) / name)
        for name in files:
            require_private(safe_path(Path(root) / name).lstat())
        count += len(directories) + len(files)
        if count > 1024:
            raise ValueError("Native RE session artifact catalog exceeds 1024 entries")


def child_environment(config_path, sessions, env):
    result = dict(env)
    for name in list(result):
        if name in SESSION_ENV or name.startswith(("HERDR_", "TMUX", "PI_SUBAGENT")):
            del result[name]
    result.update(
        PI_RE_CONFIG=str(config_path),
        PI_RE_CHILD="1",
        PI_RE_CHILD_SESSION_DIR=str(sessions),
        PI_CODING_AGENT_SESSION_DIR=str(sessions),
        PI_OFFLINE="1",
    )
    return result


class ChildLogs:
    """Capped private event/stderr logs; events also feed the bounded parser."""

    def __init__(self, files, events):
        self.files = files
        self.events = events
        self.counts = {"events": 0, "stderr": 0}
        self.truncated = {"events": False, "stderr": False}

    def record(self, stream, data):
        name = "events" if stream == "stdout" else "stderr"
        remaining = (LOG_BYTES if name == "events" else STDERR_BYTES) - self.counts[name]
        self.files[name].write(data[:remaining])
        self.counts[name] += min(remaining, len(data))
        self.truncated[name] |= len(data) > remaining
        if name == "events":
            self.events.feed(data)

    def finish(self, status, returncode):
        """Flush the parser, then refine a completed ("ok") run into ok/partial/error."""
        events = self.events
        events.finish()
        if status != "ok":
            return status
        if (
            events.model_mismatch
            or returncode != 0
            or not events.assistants
            or events.stop_reason in ("error", "aborted", "pending", "deferred")
        ):
            return "error"
        if (
            events.partial
            or any(self.truncated.values())
            or events.stop_reason in ("length", "toolUse")
        ):
            return "partial"
        return "ok"


def run_child(command, *, cwd, env, logs, deadline, pass_fds=(), on_start=None, budget=None):
    """Run one owned child group until it exits, `deadline` (monotonic) passes, the
    helper is cancelled/orphaned, or `budget()` returns a reason.

    Returns (status, returncode); status "unavailable" means launch or I/O failed.
    """
    cancelled = False

    def cancel(_signum, _frame):
        nonlocal cancelled
        cancelled = True

    old_signals = {sig: signal.signal(sig, cancel) for sig in (signal.SIGTERM, signal.SIGINT)}
    parent_pid = os.getppid()

    def interrupt():
        if cancelled or os.getppid() != parent_pid:
            return "cancelled"
        if time.monotonic() >= deadline:
            return "timeout"
        return budget() if budget is not None else None

    proc = None
    try:
        with owned_group(
            command,
            grace=0.75,
            helper_pid=os.getpid(),
            cwd=cwd,
            env=env,
            pass_fds=pass_fds,
        ) as proc:
            if on_start is not None:
                on_start(proc)
            status = relay(proc, logs.record, deadline=deadline, interrupt=interrupt) or "ok"
    except (OSError, subprocess.SubprocessError):
        status = "unavailable"
    finally:
        for sig, handler in old_signals.items():
            signal.signal(sig, handler)
    return status, None if proc is None else proc.returncode
