#!/usr/bin/env python3
"""Validate generated Niri configs for every home output and fixture monitor setups."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import nixeval


class NiriConfig(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("niri"):
            raise RuntimeError("Managed niri is required for generated-config validation")
        cls.temporary = tempfile.TemporaryDirectory(prefix="niri-config-test-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        cls.outputs = nixeval.apply(
            "homeConfigurations",
            'builtins.mapAttrs (_: h: h.config.xdg.configFile."niri/config.kdl".text)',
        )
        cls.autostart = nixeval.apply(
            "homeConfigurations",
            "builtins.mapAttrs (_: h: h.config.desktop.autostart)",
        )
        # Fixture setups reuse one real output's packages and module context.
        cls.generated = nixeval.evaluate(
            """
  home = flake.homeConfigurations.${builtins.getEnv "CONFIG_TEST_OUTPUT"};
  desk = { touchpad = false; macbook = false; };
  niriFor = monitors: hardware: (import (root + "/home-manager/modules/desktop/niri.nix") {
    inherit (home) pkgs;
    inherit (home) config;
    lib = flake.inputs.nixpkgs.lib;
    aiPackages = flake.inputs.llm-agents.packages.${builtins.currentSystem};
    setup = {
      inherit monitors;
      desktop.touchpad = hardware.touchpad;
      keyboard = { layouts = [ "us" ]; toggle = "grp:caps_toggle"; inherit (hardware) macbook; };
    };
  }).xdg.configFile."niri/config.kdl".text;
in {
  niriAutomatic = niriFor [] desk;
  niriMacbook = niriFor [] { touchpad = true; macbook = true; };
  niriMultiple = niriFor [
    {
      match = "Fixture Portrait";
      mode = "1920x1080@120.000";
      scale = 1;
      transform = "90";
      position = { x = 2560; y = -420; };
      primary = false;
    }
    {
      match = "Fixture Main";
      mode = "2560x1080@74.991";
      scale = 1;
      transform = "normal";
      position = { x = 0; y = 0; };
      primary = true;
    }
  ] desk;
}
""",
            {"CONFIG_TEST_OUTPUT": nixeval.output_names("homeConfigurations")[0]},
        )

    def test_niri_configuration_is_accepted(self):
        configs = {f"output {name}": text for name, text in self.outputs.items()}
        configs.update(self.generated)
        for name, text in configs.items():
            with self.subTest(config=name):
                config = self.root / "config.kdl"
                config.write_text(text)
                result = subprocess.run(
                    ["niri", "validate", "--config", str(config)],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_niri_multiple_outputs_and_primary_startup(self):
        config = self.generated["niriMultiple"]
        portrait = config.split('output "Fixture Portrait" {', 1)[1].split("}", 1)[0]
        main = config.split('output "Fixture Main" {', 1)[1].split("}", 1)[0]
        self.assertIn('mode "1920x1080@120.000"', portrait)
        self.assertIn('transform "90"', portrait)
        self.assertIn("position x=2560 y=-420", portrait)
        self.assertNotIn("focus-at-startup", portrait)
        self.assertIn("scale 1", main)
        self.assertIn("position x=0 y=0", main)
        self.assertIn("focus-at-startup", main)
        self.assertEqual(config.count('open-on-output "Fixture Main"'), 4)
        self.assertNotIn('open-on-output "Fixture Portrait"', config)

    def test_niri_automatic_outputs_have_no_fixed_placement(self):
        config = self.generated["niriAutomatic"]
        self.assertNotIn("\noutput ", config)
        self.assertNotIn("focus-at-startup", config)
        self.assertNotIn("open-on-output", config)
        self.assertIn('workspace "1" {', config)

    def test_macbook_hardware_adds_touchpad_and_missing_keys(self):
        macbook, desktop = self.generated["niriMacbook"], self.generated["niriAutomatic"]
        for line in (
            "touchpad {",
            "natural-scroll",
            "XF86KbdBrightnessUp",
            "XF86KbdBrightnessDown",
        ):
            with self.subTest(line=line):
                self.assertIn(line, macbook)
                self.assertNotIn(line, desktop)
        # MacBook keyboards lack Print Screen and Home, so they get alternatives.
        for bind in ("Mod+Shift+S {", "Mod+Shift+BackSpace {"):
            with self.subTest(bind=bind):
                self.assertIn(bind, macbook)
                self.assertNotIn(bind, desktop)

    def test_autostart_spawns_each_owned_entry_once_in_order(self):
        for output, entries in self.autostart.items():
            with self.subTest(output=output):
                # Both profiles start the shell, terminal, apps and VPN clients.
                self.assertEqual(
                    set(entries),
                    {"noctalia", "ghostty", "firefox", "vscode", "telegram", "vesktop"}
                    | {"mullvad", "netbird"},
                )
                ordered = sorted(entries.items(), key=lambda item: (item[1]["order"], item[0]))
                self.assertEqual([name for name, _ in ordered[:2]], ["noctalia", "ghostty"])
                expected = [
                    "spawn-at-startup " + " ".join(json.dumps(arg) for arg in entry["argv"])
                    for _, entry in ordered
                ]
                spawned = [
                    line.strip()
                    for line in self.outputs[output].splitlines()
                    if line.strip().startswith("spawn-at-startup")
                ]
                self.assertEqual(spawned, expected)

    def test_niri_monitor_shortcuts_and_named_workspaces(self):
        for output, config in self.outputs.items():
            with self.subTest(output=output):
                self.check_monitor_shortcuts(config)

    def check_monitor_shortcuts(self, config):
        for key, direction in (("Left", "left"), ("Right", "right"), ("H", "left"), ("L", "right")):
            self.assertIn(f"Mod+Shift+{key} {{ move-window-to-monitor-{direction}; }}", config)
            self.assertIn(f"Mod+Ctrl+{key} {{ move-column-{direction}; }}", config)
        for key, direction in (("Left", "left"), ("Right", "right")):
            self.assertIn(f"Mod+Alt+{key} {{ focus-monitor-{direction}; }}", config)
            self.assertIn(f"Mod+Shift+Ctrl+{key} {{ move-column-to-monitor-{direction}; }}", config)
        for index in range(1, 5):
            self.assertIn(f'Mod+{index} {{ focus-workspace "{index}"; }}', config)
            self.assertIn(f'Mod+Shift+{index} {{ move-window-to-workspace "{index}"; }}', config)
            self.assertIn(f'Mod+Ctrl+{index} {{ move-column-to-workspace "{index}"; }}', config)


if __name__ == "__main__":
    unittest.main()
