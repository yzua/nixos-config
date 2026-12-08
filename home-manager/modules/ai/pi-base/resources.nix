# Public immutable base resources; profiles select policy, never rebuild common extensions.
{
  aiPackages,
  pkgs,
  setup,
}:
let
  bundle = import ./extension-resources.nix { inherit aiPackages pkgs setup; };
  directory = "${bundle}/lib/pi-config";
  extensionNames = [
    "ask-user-question.ts"
    "network-diagnostics.ts"
    "codex-lb-session.ts"
    "upstream-retry.ts"
    "exit-on-quit.ts"
    "our-free-model.ts"
    "freepi-provider.ts"
    "opencode-cli"
    "prompt-snippets"
    "web-fetch"
    "web-search"
    "interactive-subagents"
  ];
  entryPoints = {
    interactive-subagents = "/pi-extension/subagents/index.ts";
  };
  pi = pkgs.lib.getExe aiPackages.pi;
  commonSkills = [ (import ./chrome-skill.nix { inherit pkgs; }).directory ];
  # Herdr manages its coding reporter itself. Explicit-load roots use its pinned copy.
  commonExtensions = [
    "${aiPackages.herdr}/share/herdr/integrations/pi/herdr-agent-state.ts"
  ]
  ++ map (
    name:
    "${directory}/${name}${
      entryPoints.${name} or (if pkgs.lib.hasSuffix ".ts" name then "" else "/index.ts")
    }"
  ) extensionNames;
  instructions = ./AGENTS.md;
in
{
  inherit
    bundle
    directory
    extensionNames
    commonSkills
    pi
    commonExtensions
    instructions
    ;
  # Profiles build their launcher spec here so shared policy lists exist once.
  profileSpec = import ./profile-spec.nix {
    inherit (pkgs) lib;
    inherit pi commonExtensions commonSkills;
    baseInstructions = instructions;
  };
  # The single profile launcher (launcher.py) reads this one generated file.
  specFile = spec: pkgs.writeText "${spec.profile}-spec.json" (builtins.toJSON spec);
  launcher = ./launcher.py;
}
