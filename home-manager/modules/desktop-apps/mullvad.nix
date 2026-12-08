# Start the Mullvad VPN GUI that the NixOS VPN service supplies at login.

{ lib, pkgs, ... }:

{
  imports = [ ../desktop/autostart.nix ];

  # The app comes from the active system, not this profile.
  desktop.autostart.mullvad.argv = [
    (lib.getExe' pkgs.glib "gio")
    "launch"
    "/run/current-system/sw/share/applications/mullvad-vpn.desktop"
  ];
}
