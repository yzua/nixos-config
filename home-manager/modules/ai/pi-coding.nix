# Preserve the native coding profile and history; pi remains its resume-aware alias.
{
  aiPackages,
  lib,
  pkgs,
  setup,
  ...
}:
let
  base = import ./pi-base/resources.nix { inherit aiPackages pkgs setup; };
  spec = base.specFile (base.profileSpec.native { profile = "pi-coding"; });
  coding = pkgs.writeShellScript "pi-coding-launch" ''
    exec ${pkgs.python3}/bin/python3 ${../../../apps/pi-base/launcher.py} ${spec} "$@"
  '';
  wrapper =
    name:
    lib.hiPrio (
      pkgs.writeShellScriptBin name ''
        exec ${pkgs.python3}/bin/python3 ${../../../apps/pi-base/resume-dispatch.py} ${coding} -- "$@"
      ''
    );
in
{
  imports = [ ./pi-base ];
  home.packages = [
    (wrapper "pi")
    (wrapper "pi-coding")
  ];
  home.file = {
    ".pi/agent/prompts".source = ../../../apps/pi-coding/prompts;
  };
}
