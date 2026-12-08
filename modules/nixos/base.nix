# Shared NixOS basics: locale, Nix features, and system-wide tools.

{
  pkgs,
  setup,
  configRevision,
  ...
}:

{
  i18n.defaultLocale = setup.locale;

  programs.nix-ld.enable = true;

  nixpkgs.config.allowUnfree = true;
  nix.settings.experimental-features = [
    "nix-command"
    "flakes"
  ];
  # Kernel-command-line edits at the boot menu would grant a root shell.
  boot.loader.systemd-boot.editor = false;

  # Keep a month of rollback generations; older ones and unreachable paths go.
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 30d";
  };
  # Hard-link identical store files on a timer rather than during every build.
  nix.optimise.automatic = true;

  # Kill runaway user sessions' heaviest cgroups under sustained memory
  # pressure instead of freezing the desktop.
  systemd.oomd.enableUserSlices = true;
  # `nixos-version --configuration-revision` reports the generation's commit.
  system.configurationRevision = configRevision;
  # Watch drive health and warn before a disk fails.
  services.smartd.enable = true;
  environment.systemPackages = [
    pkgs.git
    pkgs.just
  ];
}
