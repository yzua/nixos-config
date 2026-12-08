# Desktop-only graphical apps and hardware controls; shared apps come from common.nix.

{ pkgs, ... }:

{
  imports = [
    ./easyeffects.nix
    ./peripherals.nix
    ./room-camera.nix
    ./yubikey.nix
  ];

  # These apps need no extra settings.
  home.packages = [
    pkgs.obs-studio
    pkgs.sqlitebrowser
  ];
}
