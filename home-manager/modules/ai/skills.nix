# Prepare pinned and local skills before activation; skills.sh owns writable installed copies.

{
  aiPackages,
  lib,
  pkgs,
  ...
}:

let
  skillSources = [
    {
      owner = "mattpocock";
      repo = "skills";
      rev = "c55ee46073ed923f86ce59a5eb3b6d895095d1b7";
      hash = "sha256-L3CpIT2DeI+fUFl9fcygojtQo2DzEen69rMD1XqR1vM=";
      subdir = "";
      skill = [
        "code-review"
        "codebase-design"
        "diagnosing-bugs"
        "domain-modeling"
        "grilling"
        "handoff"
        "pr"
        "prototype"
        "research"
        "resolving-merge-conflicts"
        "tdd"
        "wizard"
        "writing-for-agents"
      ];
    }
    (import ./pi-base/chrome-skill.nix { inherit pkgs; }).source
    {
      owner = "multica-ai";
      repo = "andrej-karpathy-skills";
      rev = "2c606141936f1eeef17fa3043a72095b4765b9c2";
      hash = "sha256-4z/wRdYH7UXRzF8RJU0sw8xbpx0BW/7CBv5sVEC2knY=";
      subdir = "/skills/karpathy-guidelines";
      skill = "karpathy-guidelines";
    }
    {
      owner = "unclebob";
      repo = "ub-mode";
      rev = "57a8bdd28e45ed41900ace0bafa2ff76dd9ed70f";
      hash = "sha256-9NhuidH8rNH8euqBrZwMNwapKmKYYpsKO4hP8XK0JG0=";
      subdir = "";
      skill = "ub-mode";
    }
    {
      owner = "nextlevelbuilder";
      repo = "ui-ux-pro-max-skill";
      rev = "477bcb28c9812b385cb51a4605ddf30d7b2266e2";
      hash = "sha256-vh9T4eqvexVzF9NqsASvTHrA43JSUkuEVQU17mERMSU=";
      subdir = "/.claude/skills";
      skill = [
        "ui-ux-pro-max"
        # app-design routes token and Tailwind/shadcn work to these two.
        "design-system"
        "ui-styling"
      ];
      repairUiSearch = true;
    }
    {
      # Only the skill; the plugin's own agents and Stop hooks are not installed.
      owner = "trailofbits";
      repo = "skills";
      rev = "149d7b21f4067765b82e67029730b42d228ef4b4";
      hash = "sha256-8NBnk9sFW1IMkd+qmTvLKweh3CkeJaALEZBLs3GaxlM=";
      subdir = "/plugins/fp-check/skills";
      skill = "fp-check";
    }
  ];
  officecliRev = "ffa8a0afbe2e9686abd636368e3da38c50f22131";
  # The repository root is the skill; install its instructions, not the 90 MB of sources.
  officecliSkill = pkgs.runCommand "officecli-skill" { } ''
    install -Dm644 ${
      pkgs.fetchFromGitHub {
        owner = "iOfficeAI";
        repo = "OfficeCLI";
        rev = officecliRev;
        hash = "sha256-p+jwcgtRQJKSVWPxBO8F92xIAlLlDZxZ4fLwzJiZwZU=";
      }
    }/SKILL.md "$out/SKILL.md"
  '';
  sourceManifest = pkgs.writeText "agent-skills-sources.json" (
    builtins.toJSON (
      (map (source: {
        path = "${
          pkgs.fetchFromGitHub {
            inherit (source)
              owner
              repo
              rev
              hash
              ;
          }
        }${source.subdir}";
        url = "https://github.com/${source.owner}/${source.repo}/tree/${source.rev}${source.subdir}";
        inherit (source) skill;
        repairUiSearch = source.repairUiSearch or false;
      }) skillSources)
      ++ [
        (import ./impeccable-skill.nix { inherit pkgs; })
        {
          path = officecliSkill;
          url = "https://github.com/iOfficeAI/OfficeCLI/tree/${officecliRev}";
          skill = "officecli";
        }
        {
          path = ./skills/app-design;
          url = "repo:home-manager/modules/ai/skills/app-design";
          skill = "app-design";
        }
        {
          path = ./skills/skill-audit;
          url = "repo:home-manager/modules/ai/skills/skill-audit";
          skill = "skill-audit";
        }
      ]
    )
  );
  preparedSkills = pkgs.runCommand "prepared-agent-skills" { } ''
    ${lib.getExe pkgs.python3} -B ${./skills.py} prepare ${sourceManifest} "$out"
  '';
in
{
  # Home Manager removes its old skill links during linkGeneration. Remote
  # fetching and text repair have already succeeded in the preview build.
  # skills.sh retains its mutable copies and link policy; skills dropped here are removed.
  home.activation.installAgentSkills = lib.hm.dag.entryAfter [ "linkGeneration" ] ''
    ${lib.getExe pkgs.python3} -B ${./skills.py} install \
      ${lib.escapeShellArg (toString preparedSkills)} ${lib.escapeShellArg (lib.getExe aiPackages.skills)}
  '';
}
