#!/usr/bin/env python3
"""Evaluate Bluetooth pairing/media settings and removed client artifacts."""

import unittest

from nixeval import ROOT, evaluate


class BluetoothContracts(unittest.TestCase):
    def test_bluetooth_pairing_and_media_controls(self):
        result = evaluate(
            """
  lib = flake.inputs.nixpkgs.lib;
  system = lib.nixosSystem {
    system = builtins.currentSystem;
    modules = [ (root + "/modules/nixos/desktop/bluetooth.nix") {
      boot.isContainer = true;
      system.stateVersion = "26.05";
      services.pipewire.enable = true;
    } ];
  };
  config = system.config;
in {
  enabled = config.hardware.bluetooth.enable;
  powered = config.hardware.bluetooth.powerOnBoot;
  pairing = config.services.blueman.enable;
  media = config.services.pipewire.wireplumber.extraConfig
    ."51-bluetooth-media-controls"."monitor.bluez.properties"."bluez5.dummy-avrcp-player";
  proxy = builtins.hasAttr "mpris-proxy" config.systemd.user.services;
  settings = config.hardware.bluetooth.settings;
}
""",
            {},
        )
        for setting in ("enabled", "powered", "pairing", "media"):
            self.assertTrue(result[setting], setting)
        self.assertFalse(result["proxy"], "mpris-proxy conflicts with WirePlumber AVRCP")
        self.assertNotIn("DeviceID", result["settings"].get("General", {}))

    def test_removed_bluetooth_client_is_absent_from_all_outputs(self):
        result = evaluate(
            """
  lib = flake.inputs.nixpkgs.lib;
  hasClientPackage = packages:
    builtins.any (package: lib.hasPrefix "librepods" (lib.getName package)) packages;
in {
  packageExport = builtins.any
    (packages: builtins.hasAttr "librepods-rust" packages)
    (builtins.attrValues flake.packages);
  systems = lib.mapAttrs (_: system: let config = system.config; in {
    package = hasClientPackage config.environment.systemPackages;
    wrapper = builtins.hasAttr "librepods" config.security.wrappers;
    group = builtins.hasAttr "librepods" config.users.groups;
    membership = builtins.any (user: builtins.elem "librepods" user.extraGroups)
      (builtins.attrValues config.users.users);
  }) flake.nixosConfigurations;
  homes = lib.mapAttrs (_: home: let config = home.config; in {
    package = hasClientPackage config.home.packages;
    service = builtins.hasAttr "librepods" config.systemd.user.services;
    indicatorHook = builtins.hasAttr "enableLibrePodsIndicator" config.home.activation;
    launcher = builtins.hasAttr "me.kavishdevar.librepods" config.xdg.desktopEntries;
  }) flake.homeConfigurations;
}
""",
            {},
        )
        self.assertFalse(result["packageExport"])
        for kind in ("systems", "homes"):
            for output, artifacts in result[kind].items():
                for artifact, present in artifacts.items():
                    with self.subTest(kind=kind, output=output, artifact=artifact):
                        self.assertFalse(present)
        for path in (
            "modules/nixos/desktop/librepods.nix",
            "home-manager/modules/desktop-apps/librepods.nix",
            "packages/librepods-rust",
        ):
            self.assertFalse((ROOT / path).exists(), path)


if __name__ == "__main__":
    unittest.main()
