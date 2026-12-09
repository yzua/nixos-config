# User-level gaming apps, overlays, and opt-in Proton fullscreen mouse capture.

{
  config,
  lib,
  pkgs,
  ...
}:

let
  slssteam = pkgs.callPackage ../../packages/slssteam { };
  accelaConfig = pkgs.writeText "accela-initial.conf" ''
    [General]
    auto_skip_single_choice=true
    library_mode=true
    max_downloads=16
    sls_config_management=true
    slssteam_mode=true
    use_steamless=true
  '';
  steamMouseGrab = pkgs.writeShellScriptBin "steam-mouse-grab" ''
    exec ${lib.getExe pkgs.python3} ${./steam-mouse-grab.py} "$@"
  '';
in
{
  imports = [ ./writable-files.nix ];

  programs.mangohud.enable = true;
  stylix.targets.mangohud.enable = true;

  # ACCELA updates game-specific entries, so seed writable configs rather than
  # linking them into the read-only store. Never replace an existing user config.
  home.writableFiles = {
    slssteam-config = {
      target = "${config.xdg.configHome}/SLSsteam/config.yaml";
      source = "${slssteam}/share/SLSsteam/config.yaml";
      policy = "seed-once";
    };
    accela-config = {
      target = "${config.xdg.configHome}/Tachibana Labs/ACCELA.conf";
      source = accelaConfig;
      policy = "seed-once";
    };
  };

  xdg.mimeApps.defaultApplications."x-scheme-handler/accela" = [ "accela.desktop" ];
  xdg.mimeApps.associations.added."x-scheme-handler/accela" = [ "accela.desktop" ];

  home.packages = [
    (pkgs.callPackage ../../packages/accela { })
    steamMouseGrab
    (pkgs.lutris.override {
      steamSupport = false;
      extraPkgs = p: [ p.mangohud ];
    })
  ];
}
