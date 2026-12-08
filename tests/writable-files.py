#!/usr/bin/env python3
"""Run the shared writable-file activation against a disposable home and check its callers."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = """
let
  root = builtins.toPath (builtins.getEnv "CONFIG_TEST_REPO");
  flake = builtins.getFlake (toString root);
  env = builtins.getEnv;
  home = flake.inputs.home-manager.lib.homeManagerConfiguration {
    pkgs = flake.inputs.nixpkgs.legacyPackages.${builtins.currentSystem};
    modules = [
      (root + "/home-manager/modules/writable-files.nix")
      {
        home.username = "fixture";
        home.homeDirectory = env "FIXTURE_HOME";
        home.stateVersion = "26.05";
        xdg.stateHome = env "FIXTURE_STATE";
        home.writableFiles = {
          reset = {
            target = env "FIXTURE_RESET";
            source = env "FIXTURE_BASELINE";
            policy = "reset-with-backup";
          };
          seed = {
            target = env "FIXTURE_SEED";
            source = env "FIXTURE_BASELINE";
            policy = "seed-once";
            mode = "640";
          };
        };
      }
    ];
  };
in home.config.home.activation.writableFiles
"""
# Every caller's declaration, read from the real outputs rather than a chosen host.
CALLERS = """
let
  flake = builtins.getFlake (builtins.getEnv "CONFIG_TEST_REPO");
in builtins.mapAttrs (_: home: {
  inherit (home.config.home) homeDirectory;
  inherit (home.config.xdg) configHome;
  files = builtins.mapAttrs (_: file: { inherit (file) target policy mode; })
    home.config.home.writableFiles;
}) flake.homeConfigurations
"""


def evaluate(expression, environment=None):
    result = subprocess.run(
        ["nix", "eval", "--impure", "--offline", "--no-write-lock-file", "--json"]
        + ["--expr", expression],
        cwd=ROOT,
        env=dict(os.environ, CONFIG_TEST_REPO=str(ROOT), **(environment or {})),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr)
    return json.loads(result.stdout)


class WritableFileActivation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory(prefix="writable-files-test-")
        cls.addClassCleanup(temporary.cleanup)
        cls.fixture = Path(temporary.name) / "fixture root"
        root = cls.fixture
        cls.activation = evaluate(
            FIXTURE,
            {
                "FIXTURE_HOME": str(root / "home"),
                "FIXTURE_STATE": str(root / "state"),
                "FIXTURE_RESET": str(root / "home/config/app/settings.json"),
                "FIXTURE_SEED": str(root / "home/config/other app/seeded.conf"),
                "FIXTURE_BASELINE": str(root / "baseline.json"),
            },
        )

    def setUp(self):
        self.root = self.fixture
        self.root.mkdir()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(self.root)], check=True))
        self.reset = self.root / "home/config/app/settings.json"
        self.seed = self.root / "home/config/other app/seeded.conf"
        self.backups = self.root / "state/nixos"
        self.baseline = self.root / "baseline.json"
        self.baseline.write_text('{"fixture": true}\n')

    def run_activation(self, **environment):
        env = {key: value for key, value in os.environ.items() if key != "DRY_RUN"}
        env.update(environment)
        return subprocess.run(
            ["bash", "-euo", "pipefail", "-c", self.activation["data"]],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )

    def existing(self, path, content="user-edited\n"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def test_runs_after_previous_links_are_removed(self):
        self.assertIn("linkGeneration", self.activation["after"])

    def test_first_install_is_regular_file_with_declared_mode(self):
        result = self.run_activation()
        self.assertEqual(result.returncode, 0, result.stderr)
        for path, mode in ((self.reset, 0o600), (self.seed, 0o640)):
            with self.subTest(path=path.name):
                self.assertFalse(path.is_symlink())
                self.assertEqual(path.read_bytes(), self.baseline.read_bytes())
                self.assertEqual(path.stat().st_mode & 0o777, mode)
        self.assertFalse(self.backups.exists())
        self.assertEqual(list(self.reset.parent.glob(".*")), [], "No temporary files remain")

    def test_identical_reset_target_keeps_inode_and_restores_mode(self):
        self.existing(self.reset, self.baseline.read_text())
        self.reset.chmod(0o644)
        before = self.reset.stat()
        result = self.run_activation()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.reset.stat().st_ino, before.st_ino)
        self.assertEqual(self.reset.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(self.reset.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.backups.exists())

    def test_modified_reset_target_is_backed_up_but_seeded_file_is_kept(self):
        self.existing(self.reset)
        self.existing(self.seed, "user-owned\n")
        self.seed.chmod(0o644)
        result = self.run_activation()
        self.assertEqual(result.returncode, 0, result.stderr)
        backups = list(self.backups.glob("reset.*/settings.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), "user-edited\n")
        self.assertEqual(self.reset.read_bytes(), self.baseline.read_bytes())
        self.assertEqual(self.seed.read_text(), "user-owned\n")
        self.assertEqual(self.seed.stat().st_mode & 0o777, 0o644)

    def test_unsafe_reset_targets_are_refused_without_mutation(self):
        self.reset.parent.mkdir(parents=True)
        for kind in ("symlink", "directory"):
            with self.subTest(kind=kind):
                if kind == "symlink":
                    self.reset.symlink_to(self.baseline)
                else:
                    self.reset.mkdir()
                before = self.baseline.read_bytes()
                result = self.run_activation()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("not a regular file", result.stderr)
                self.assertEqual(self.baseline.read_bytes(), before)
                self.assertFalse(self.backups.exists())
                if kind == "symlink":
                    self.reset.unlink()
                else:
                    self.reset.rmdir()

    def test_occupied_seed_paths_are_left_alone(self):
        self.seed.parent.mkdir(parents=True)
        for kind in ("dangling symlink", "directory"):
            with self.subTest(kind=kind):
                if kind == "directory":
                    self.seed.mkdir()
                else:
                    self.seed.symlink_to(self.root / "missing")
                result = self.run_activation()
                self.assertEqual(result.returncode, 0, result.stderr)
                if kind == "directory":
                    self.assertTrue(self.seed.is_dir())
                    self.seed.rmdir()
                else:
                    self.assertTrue(self.seed.is_symlink())
                    self.seed.unlink()

    def test_dry_run_never_writes_or_creates_directories(self):
        self.existing(self.reset, self.baseline.read_text())
        self.reset.chmod(0o644)
        result = self.run_activation(DRY_RUN="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Would install writable seed", result.stdout)
        self.assertEqual(self.reset.stat().st_mode & 0o777, 0o644)
        self.assertFalse(self.seed.parent.exists())
        self.assertFalse(self.backups.exists())

    def test_replacement_failure_keeps_existing_file(self):
        self.existing(self.reset)
        bindir = self.root / "bin"
        bindir.mkdir()
        failure = bindir / "mv"
        failure.write_text("#!/usr/bin/env bash\nexit 1\n")
        failure.chmod(0o755)
        result = self.run_activation(PATH=f"{bindir}:{os.environ['PATH']}")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.reset.read_text(), "user-edited\n")
        self.assertEqual(list(self.reset.parent.glob(".*")), [])


class WritableFileCallers(unittest.TestCase):
    def test_each_output_declares_paths_from_its_own_home(self):
        outputs = evaluate(CALLERS)
        self.assertTrue(outputs)
        for name, output in outputs.items():
            home, config = output["homeDirectory"], output["configHome"]
            files = output["files"]
            with self.subTest(output=name):
                self.assertEqual(
                    files["vscode-settings"],
                    {
                        "target": f"{config}/Code/User/settings.json",
                        "policy": "reset-with-backup",
                        "mode": "600",
                    },
                )
                self.assertEqual(
                    files["claude-settings"],
                    {
                        "target": f"{home}/.claude/settings.json",
                        "policy": "seed-once",
                        "mode": "600",
                    },
                )
                gaming = {
                    "slssteam-config": f"{config}/SLSsteam/config.yaml",
                    "accela-config": f"{config}/Tachibana Labs/ACCELA.conf",
                }
                # Gaming is per output; when present, both configs stay user-owned seeds.
                present = gaming.keys() & files.keys()
                self.assertIn(present, (set(), set(gaming)))
                for key in present:
                    self.assertEqual(
                        files[key], {"target": gaming[key], "policy": "seed-once", "mode": "600"}
                    )
                self.assertEqual(
                    files.keys() - gaming.keys(), {"vscode-settings", "claude-settings"}
                )


if __name__ == "__main__":
    unittest.main()
