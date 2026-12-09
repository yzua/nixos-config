# Personal Pi profile: base tools, separate history and on-demand Samsung TV control.
{
  aiPackages,
  pkgs,
  setup,
  ...
}:
let
  base = import ./pi-base/resources.nix { inherit aiPackages pkgs setup; };
  instructions = pkgs.writeText "pi-home-instructions.md" (
    builtins.readFile base.instructions + "\n" + builtins.readFile ../../../apps/pi-home/AGENTS.md
  );
  # nixpkgs' samsungtvws omits yarl, which its aiohttp transport imports.
  tvPackages = pkgs.python3.withPackages (ps: [
    ps.samsungtvws
    ps.yarl
  ]);
  # Fail the build, not the first TV command, when a transport dependency goes missing.
  tvPython = pkgs.runCommand "pi-home-tv-python" { } ''
    ${tvPackages}/bin/python3 -c "import samsungtvws"
    ln -s ${tvPackages} "$out"
  '';
  tvConfig = pkgs.writeText "pi-home-tv.json" (builtins.toJSON setup.pi.home.samsung);
  spec = base.specFile (
    base.profileSpec.explicit {
      profile = "pi-home";
      instructions = [ instructions ];
      skills = base.commonSkills ++ [ ../../../apps/pi-home/skills/samsung-tv ];
      # On demand only: no TV connection at profile startup.
      subcommands.tv.exec = [
        "${tvPython}/bin/python3"
        ../../../apps/pi-home/tv.py
        tvConfig
      ];
      moreHelp = [ "pi-home tv --help  (on-demand Samsung control; no startup connection)" ];
    }
  );
in
{
  imports = [ ./pi-base ];
  home.packages = [
    (pkgs.writeShellScriptBin "pi-home" ''
      exec ${pkgs.python3}/bin/python3 ${../../../apps/pi-base/launcher.py} ${spec} "$@"
    '')
  ];
}
