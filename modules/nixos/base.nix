# Shared NixOS basics: identity, network, account, locale, Nix features, and tools.

{
  pkgs,
  setup,
  configRevision,
  ...
}:

{
  networking.hostName = setup.hostName;
  networking.networkmanager.enable = true;
  time.timeZone = setup.timeZone;
  i18n.defaultLocale = setup.locale;
  # Compressed RAM swap, used before any disk swap.
  zramSwap.enable = true;

  # Zsh is this account's login shell; expose system package completions to it.
  programs.zsh.enable = true;
  environment.pathsToLink = [ "/share/zsh" ];
  # Hosts add their own groups; the lists merge.
  users.users.${setup.username} = {
    isNormalUser = true;
    description = setup.username;
    shell = pkgs.zsh;
    extraGroups = [
      "networkmanager"
      "wheel"
    ];
  };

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
