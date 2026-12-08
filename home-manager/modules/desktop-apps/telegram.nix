# Install Telegram Desktop and start it at login.

{ lib, pkgs, ... }:

{
  imports = [ ../desktop/autostart.nix ];

  home.packages = [ pkgs.telegram-desktop ];
  desktop.autostart.telegram.argv = [ (lib.getExe' pkgs.telegram-desktop "Telegram") ];
}
