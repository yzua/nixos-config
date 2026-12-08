# Standalone MacBook home: the shared profile plus the desktop-streaming client.

{ lib, ... }:

{
  imports = [
    ./common.nix
    ./modules/desktop-apps/pc-desktop.nix
  ];

  # No gaming overlay or first-activation test secret on the laptop.
  stylix.targets.mangohud.enable = lib.mkForce false;
}
