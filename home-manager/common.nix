# Modules and account settings shared by every Home Manager entry point.
# Each entry point imports this file and lists only its own additions.

{ pkgs, setup, ... }:

{
  imports = [
    ./modules/ai/cli.nix
    ./modules/ai/pi-re.nix
    ./modules/ai/voice
    ./modules/desktop
    ./modules/desktop-apps/firefox.nix
    ./modules/desktop-apps/keepassxc.nix
    ./modules/desktop-apps/mullvad.nix
    ./modules/desktop-apps/netbird.nix
    ./modules/desktop-apps/telegram.nix
    ./modules/desktop-apps/vesktop.nix
    ./modules/mime.nix
    ./modules/terminal
    ./modules/theme.nix
    ./modules/vscode
  ];

  home.username = setup.username;
  home.homeDirectory = setup.homeDirectory;
  home.stateVersion = setup.stateVersion.home;
  programs.home-manager.enable = true;

  # These apps need no extra settings.
  home.packages = [
    pkgs.google-chrome
    pkgs.localsend
    pkgs.qbittorrent
  ];
}
