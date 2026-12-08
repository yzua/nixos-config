# Personal Pi profile: base tools, separate history and on-demand Samsung TV control.
{
  aiPackages,
  pkgs,
  setup,
  ...
}:
let
  base = import ../pi-base/resources.nix { inherit aiPackages pkgs setup; };
  instructions = pkgs.writeText "pi-home-instructions.md" (
    builtins.readFile base.instructions + "\n" + builtins.readFile ./AGENTS.md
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
  runtime = pkgs.writeText "pi-home-runtime.json" (
    builtins.toJSON {
      inherit (base) pi commonExtensions;
      profile = "pi-home";
      agentDir = ".pi/agent";
      sessions = "pi-home/sessions";
      instructions = [ instructions ];
      skills = base.commonSkills ++ [ ./skills/samsung-tv ];
      tvPython = "${tvPython}/bin/python3";
      tvScript = ./tv.py;
      inherit tvConfig;
    }
  );
in
{
  imports = [ ../pi-base ];
  home.packages = [
    (pkgs.writeShellScriptBin "pi-home" ''
      exec ${pkgs.python3}/bin/python3 ${../pi-base/launcher.py} ${runtime} "$@"
    '')
  ];
}
