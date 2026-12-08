#!/usr/bin/env python3
"""Run the generated Git hooks against a disposable repository and fake scanner."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from nixeval import evaluate


class GitHooks(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="git-hooks-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / "repo"
        self.bin = self.root / "tools/bin"
        self.bin.mkdir(parents=True)
        self.log = self.root / "calls"
        self.env = dict(
            os.environ,
            GIT_CONFIG_GLOBAL="/dev/null",
            GIT_CONFIG_SYSTEM="/dev/null",
            GIT_CONFIG_NOSYSTEM="1",
            CONFIG_TEST_CALLS=str(self.log),
        )
        subprocess.run(["git", "init", "-q", str(self.repo)], env=self.env, check=True)
        scanner = self.bin / "gitleaks"
        scanner.write_text("""#!/usr/bin/env bash
printf 'scan\\n' >> "$CONFIG_TEST_CALLS"
exit "${CONFIG_TEST_SCAN_EXIT:-0}"
""")
        scanner.chmod(0o755)
        self.hooks = evaluate(
            """
  git = import (root + "/home-manager/modules/terminal/git.nix") {
    config.xdg.configHome = "/fixture/config";
    setup.gitIdentity = { name = "fixture"; email = "fixture@example.invalid";
      githubEmail = "github@example.invalid"; signingKey = "/fixture/key.pub"; };
    pkgs = {
      writeShellScript = _: text: text;
      gitleaks = builtins.getEnv "CONFIG_TEST_TOOLS";
    };
  };
in git.programs.git.hooks
""",
            {"CONFIG_TEST_TOOLS": str(self.root / "tools")},
        )
        for name in self.hooks:
            local = self.repo / ".git/hooks" / name
            local.write_text('#!/usr/bin/env bash\nprintf "local\\n" >> "$CONFIG_TEST_CALLS"\n')
            local.chmod(0o755)

    def run_hook(self, name, *arguments, **environment):
        return subprocess.run(
            ["bash", "-c", self.hooks[name], "hook", *arguments],
            cwd=self.repo,
            env=dict(self.env, **environment),
            capture_output=True,
            text=True,
            timeout=10,
        )

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_precommit_scans_only_opted_in_repos_then_delegates(self):
        self.assertEqual(self.run_hook("pre-commit").returncode, 0)
        self.assertEqual(self.calls(), ["local"])
        self.log.unlink()
        (self.repo / ".gitleaks.toml").write_text("# fixture\n")
        self.assertEqual(self.run_hook("pre-commit").returncode, 0)
        self.assertEqual(self.calls(), ["scan", "local"])

    def test_scan_failure_blocks_repository_hook(self):
        (self.repo / ".gitleaks.toml").write_text("# fixture\n")
        self.assertNotEqual(self.run_hook("pre-commit", CONFIG_TEST_SCAN_EXIT="1").returncode, 0)
        self.assertEqual(self.calls(), ["scan"])

    def test_other_client_hooks_forward_arguments_stdin_and_status(self):
        self.assertIn("pre-push", self.hooks)
        self.assertNotIn("reference-transaction", self.hooks)
        local = self.repo / ".git/hooks/pre-push"
        local.write_text(
            '#!/usr/bin/env bash\nprintf "%s|%s\\n" "$*" "$(cat)" >> "$CONFIG_TEST_CALLS"\n'
            'exit "${CONFIG_TEST_HOOK_EXIT:-0}"\n'
        )
        result = subprocess.run(
            ["bash", "-c", self.hooks["pre-push"], "hook", "origin", "url"],
            cwd=self.repo,
            env=self.env,
            input="refs/heads/main",
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), ["origin url|refs/heads/main"])
        self.assertNotEqual(self.run_hook("pre-push", CONFIG_TEST_HOOK_EXIT="1").returncode, 0)
        local.unlink()
        self.assertEqual(self.run_hook("post-checkout").returncode, 0)

    def test_commit_subject_validation_and_repository_delegation(self):
        message = self.root / "message"
        for subject, accepted in [
            ("feat: fixture", True),
            ("fix(scope)!: fixture", True),
            ("Merge branch 'fixture'", True),
            ("Initial commit", True),
            ("unstructured subject", False),
            ("", False),
        ]:
            with self.subTest(subject=subject):
                self.log.unlink(missing_ok=True)
                message.write_text(subject + "\n")
                result = self.run_hook("commit-msg", str(message))
                self.assertEqual(result.returncode == 0, accepted, result.stderr)
                self.assertEqual(self.calls(), ["local"] if accepted else [])


if __name__ == "__main__":
    unittest.main()
