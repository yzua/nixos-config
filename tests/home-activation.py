#!/usr/bin/env python3
"""Run Home Manager activation hooks against isolated fixture homes and tools."""

import ast
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from nixeval import evaluate


class GnomeIndicators(unittest.TestCase):
    def test_indicator_preserves_extensions_and_is_idempotent(self):
        hook = evaluate(
            """
  pkgs = flake.inputs.nixpkgs.legacyPackages.${builtins.currentSystem};
  lib = pkgs.lib // { hm.dag.entryAfter = _: script: script; };
  setup.keyboard.layouts = [];
in (import (root + "/home-manager/modules/desktop/gnome.nix") { inherit lib pkgs setup; })
  .home.activation.enableGnomeAppIndicator
""",
            {},
        )
        script = hook.split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
        with tempfile.TemporaryDirectory(prefix="indicator-test-") as directory:
            root = Path(directory)
            state = root / "extensions.json"
            gsettings = root / "gsettings"
            gsettings.write_text(
                "#!/usr/bin/env python3\n"
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "p = Path(os.environ['EXTENSION_FIXTURE'])\n"
                "if sys.argv[1] == 'get': print(json.loads(p.read_text())['value'])\n"
                "else:\n"
                " data = json.loads(p.read_text())\n"
                " data['value'] = sys.argv[-1]; data['writes'] += 1\n"
                " p.write_text(json.dumps(data))\n"
            )
            gsettings.chmod(0o700)
            for initial in ("['existing-theme@example.test']", "@as []"):
                with self.subTest(initial=initial):
                    state.write_text(json.dumps({"value": initial, "writes": 0}))
                    for _ in range(2):
                        subprocess.run(
                            ["python3", "-c", script, str(gsettings), "indicator@example.test"],
                            env=dict(os.environ, EXTENSION_FIXTURE=str(state)),
                            check=True,
                            timeout=10,
                        )
                    result = json.loads(state.read_text())
                    self.assertEqual(result["writes"], 1)
                    enabled = ast.literal_eval(result["value"])
                    expected = ast.literal_eval(initial.removeprefix("@as "))
                    self.assertEqual(enabled, expected + ["indicator@example.test"])


class ClaudeSettings(unittest.TestCase):
    def test_activation_registers_herdr_for_fresh_and_existing_settings(self):
        module = evaluate(
            """
  packages = flake.inputs.nixpkgs.legacyPackages.${builtins.currentSystem};
  pkgs = packages // { writeText = builtins.toFile; };
  lib = packages.lib // { hm.dag.entryAfter = after: data: { inherit after data; }; };
  aiPackages = flake.inputs.llm-agents.packages.${builtins.currentSystem};
  config.home.homeDirectory = "/fixture-home";
  claude = import (root + "/home-manager/modules/ai/claude-code.nix") {
    inherit pkgs lib aiPackages config;
  };
in {
  hook = claude.home.activation.installClaudeHerdrHook;
  seed = claude.home.writableFiles.claude-settings.source;
}
""",
            {},
        )
        # The shared writable-file activation seeds first; tests/writable-files.py covers it.
        self.assertEqual(module["hook"]["after"], ["writableFiles"])
        activation = module["hook"]["data"]
        with tempfile.TemporaryDirectory(prefix="claude-herdr-test-") as directory:
            settings = Path(directory) / ".claude/settings.json"
            settings.parent.mkdir()
            env = {"HOME": directory, "PATH": os.environ["PATH"]}
            other_hook = {"hooks": [{"type": "command", "command": "echo user-hook"}]}
            for existing in (False, True):
                with self.subTest(existing=existing):
                    if not existing:
                        shutil.copyfile(module["seed"], settings)
                    else:
                        settings.write_text(
                            json.dumps(
                                {
                                    "model": "user-model",
                                    "hooks": {"SessionStart": [other_hook]},
                                }
                            )
                        )
                    for _ in range(2):
                        subprocess.run(
                            ["bash", "-eu", "-c", 'run() { "$@"; }\n' + activation],
                            env=env,
                            check=True,
                            capture_output=True,
                            timeout=10,
                        )
                    data = json.loads(settings.read_text())
                    events = data["hooks"]["SessionStart"]
                    if existing:
                        self.assertEqual(data["model"], "user-model")
                        self.assertIn(other_hook, events)
                    else:
                        self.assertIn("statusLine", data)
                    commands = [h["command"] for e in events for h in e["hooks"]]
                    self.assertEqual(sum("herdr-agent-state.sh" in cmd for cmd in commands), 1)
                    self.assertTrue((settings.parent / "hooks/herdr-agent-state.sh").is_file())


class PiInitialization(unittest.TestCase):
    def test_generated_policy_and_activation_preserve_once_only_settings(self):
        with tempfile.TemporaryDirectory(prefix="pi-policy-test-") as directory:
            root = Path(directory)
            home = root / "home with spaces"
            state = root / "state with spaces"
            activation = evaluate(
                """
  packages = flake.inputs.nixpkgs.legacyPackages.${builtins.currentSystem};
  lib = packages.lib // { hm.dag.entryAfter = after: data: { inherit after data; }; };
  pkgs = packages // { writeText = name: text: builtins.toFile name text; };
  config = {
    home.homeDirectory = builtins.getEnv "CONFIG_TEST_HOME";
    xdg.stateHome = builtins.getEnv "CONFIG_TEST_STATE";
  };
in (import (root + "/home-manager/modules/ai/pi-base") {
  inherit pkgs lib config;
  aiPackages = {};
  setup = {};
})
  .home.activation.initializePi
""",
                {"CONFIG_TEST_HOME": str(home), "CONFIG_TEST_STATE": str(state)},
            )
            self.assertEqual(activation["after"], ["linkGeneration"])
            arguments = shlex.split(activation["data"])
            policy_path = Path(arguments[arguments.index("--defaults") + 1])
            policy = json.loads(policy_path.read_text())
            self.assertEqual(set(policy), {"settings", "model"})
            self.assertEqual(policy["settings"]["defaultModel"], policy["model"]["metadata"]["id"])
            self.assertEqual(policy["model"]["api"], "openai-responses")
            self.assertEqual(policy["model"]["metadata"]["id"], "gpt-6.1-sol")
            self.assertEqual(policy["model"]["metadata"]["name"], "GPT-6.1 Sol")
            self.assertTrue(policy["model"]["metadata"]["reasoning"])
            self.assertEqual(
                policy["model"]["metadata"]["thinkingLevelMap"],
                {
                    "off": None,
                    "minimal": None,
                    **{level: level for level in ("low", "medium", "high", "xhigh", "max")},
                },
            )
            env = {key: value for key, value in os.environ.items() if key != "DRY_RUN"}
            result = subprocess.run(
                ["bash", "-e", "-c", activation["data"]],
                env=dict(env, DRY_RUN="1"),
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(home.exists())
            self.assertFalse(state.exists())
            result = subprocess.run(
                ["bash", "-e", "-c", activation["data"]],
                env=env,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            settings_path = home / ".pi/agent/settings.json"
            self.assertEqual(json.loads(settings_path.read_text()), policy["settings"])
            self.assertTrue((state / "pi-config/initialized-v1.json").is_file())
            settings_path.write_text('{"defaultModel": "caller-selected"}\n')
            result = subprocess.run(
                ["bash", "-e", "-c", activation["data"]],
                env=env,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                json.loads(settings_path.read_text()), {"defaultModel": "caller-selected"}
            )


class SkillsActivation(unittest.TestCase):
    def test_activation_keeps_order_and_uses_only_local_installer(self):
        with tempfile.TemporaryDirectory(prefix="skills-activation-test-") as directory:
            root = Path(directory)
            activation = evaluate(
                """
  packages = flake.inputs.nixpkgs.legacyPackages.${builtins.currentSystem};
  lib = packages.lib // { hm.dag.entryAfter = after: data: { inherit after data; }; };
  pkgs = packages // { runCommand = _: _: _: builtins.getEnv "CONFIG_TEST_BUNDLE"; };
  aiPackages.skills = { type = "derivation"; name = "skills";
    outPath = builtins.getEnv "CONFIG_TEST_CLI"; meta.mainProgram = "skills"; };
in (import (root + "/home-manager/modules/ai/skills.nix") { inherit lib pkgs aiPackages; })
  .home.activation.installAgentSkills
""",
                {
                    "CONFIG_TEST_BUNDLE": str(root / "nonexistent bundle"),
                    "CONFIG_TEST_CLI": str(root / "nonexistent-cli"),
                },
            )
            self.assertEqual(activation["after"], ["linkGeneration"])
            result = subprocess.run(
                ["bash", "-e", "-c", activation["data"]],
                env=dict(os.environ, HOME=str(root), DRY_RUN="1"),
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Would sync prepared", result.stdout)
            self.assertEqual(list(root.iterdir()), [])
            self.assertNotIn("git", activation["data"])
            self.assertNotIn("https://", activation["data"])
            bundle = root / "nonexistent bundle"
            source = bundle / "source-0"
            source.mkdir(parents=True)
            (source / "SKILL.md").write_text("fixture")
            (bundle / "manifest.json").write_text(
                json.dumps([{"directory": "source-0", "skill": "fixture", "url": "fixture"}])
            )
            cli = root / "nonexistent-cli/bin/skills"
            cli.parent.mkdir(parents=True)
            cli.write_text(
                f"#!{sys.executable}\nimport json, os, sys\nfrom pathlib import Path\n"
                "Path(os.environ['ACTIVATION_LOG']).write_text(json.dumps(sys.argv[1:]))\n"
            )
            cli.chmod(0o700)
            log = root / "installer-arguments"
            environment = {key: value for key, value in os.environ.items() if key != "DRY_RUN"}
            environment.update(HOME=str(root), ACTIVATION_LOG=str(log))
            result = subprocess.run(
                ["bash", "-e", "-c", activation["data"]],
                env=environment,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            arguments = json.loads(log.read_text())
            self.assertEqual(arguments[0], "add")
            self.assertFalse(Path(arguments[1]).exists(), "Writable staging must be cleaned")
            self.assertEqual(
                arguments[2:],
                ["--global", "--agent", "claude-code", "codex", "pi"]
                + ["--skill", "fixture", "--yes"],
            )


if __name__ == "__main__":
    unittest.main()
