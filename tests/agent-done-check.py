#!/usr/bin/env python3
"""Check when the shared done-check hook asks an agent to report Git state."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "home-manager/modules/ai/done-check/done-check.py"


class DoneCheck(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="agent-done-check-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.env = dict(
            os.environ,
            XDG_STATE_HOME=str(self.root / "state"),
            GIT_CONFIG_GLOBAL="/dev/null",
            GIT_CONFIG_SYSTEM="/dev/null",
        )
        for args in (
            ["init", "-q", "-b", "main"],
            [
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@example.invalid",
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "base",
            ],
        ):
            subprocess.run(["git", "-C", str(self.repo), *args], check=True, env=self.env)

    def transcript(self, start, text=""):
        path = self.root / "transcript.jsonl"
        rows = [{"type": "session", "timestamp": start.isoformat().replace("+00:00", "Z")}]
        if text:
            rows.append(
                {"message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}
            )
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return str(path)

    def run_hook(self, agent="claude", **event):
        event.setdefault("cwd", str(self.repo))
        event.setdefault("session_id", "s1")
        result = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), agent],
            input=json.dumps(event),
            capture_output=True,
            text=True,
            env=self.env,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_clean_tree_and_non_repository_are_silent(self):
        self.assertEqual(self.run_hook(), "")
        self.assertEqual(self.run_hook(cwd=str(self.root)), "")

    def test_dirty_tree_blocks_once_then_stays_silent_until_it_changes(self):
        (self.repo / "a.txt").write_text("1")
        first = json.loads(self.run_hook())
        self.assertEqual(first["decision"], "block")
        self.assertIn("1 uncommitted file(s)", first["reason"])
        self.assertIn("do not commit or push", first["reason"])
        self.assertEqual(self.run_hook(), "")
        (self.repo / "b.txt").write_text("2")
        self.assertIn("2 uncommitted", self.run_hook())

    def test_reported_state_and_active_stop_hook_are_silent(self):
        (self.repo / "a.txt").write_text("1")
        self.assertEqual(self.run_hook(stop_hook_active=True), "")
        self.assertEqual(
            self.run_hook(last_assistant_message="Done.\n\n**State:** not committed."), ""
        )

    def test_state_line_is_read_from_the_transcript(self):
        (self.repo / "a.txt").write_text("1")
        now = datetime.now(timezone.utc) - timedelta(minutes=5)
        path = self.transcript(now, "Changed a.txt.\nState: uncommitted, not pushed.")
        self.assertEqual(self.run_hook(transcript_path=path), "")

    def test_changes_older_than_the_session_are_not_the_agents_to_report(self):
        (self.repo / "a.txt").write_text("1")
        path = self.transcript(datetime.now(timezone.utc) + timedelta(minutes=5))
        self.assertEqual(self.run_hook(transcript_path=path), "")

    def test_pi_gets_plain_text(self):
        (self.repo / "a.txt").write_text("1")
        output = self.run_hook(agent="pi")
        self.assertTrue(output.startswith("Git state in "), output)


if __name__ == "__main__":
    unittest.main(verbosity=2)
