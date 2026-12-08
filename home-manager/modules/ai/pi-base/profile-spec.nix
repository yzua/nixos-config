# One Pi profile spec per launcher: shared explicit-load flags, tools, env scrubbing and child policy.
{
  lib,
  pi,
  commonExtensions,
  commonSkills,
  baseInstructions,
}:
let
  builtinTools = [
    "read"
    "bash"
    "edit"
    "write"
  ];
  webTools = [
    "ask_user_question"
    "web_search"
    "web_fetch"
  ];
  spawningTools = [
    "subagent"
    "subagent_message"
    "subagents_list"
  ];
  # Suppress ambient discovery; every resource is then passed explicitly.
  explicitLoadFlags = [
    "--no-approve"
    "--no-context-files"
    "--no-skills"
    "--no-extensions"
    "--no-prompt-templates"
    "--no-themes"
    "--offline"
    "--no-mcp"
  ];
  # The child launcher owns approval and per-tool extension suppression itself.
  childFlags = lib.subtractLists [ "--no-approve" "--no-extensions" ] explicitLoadFlags;
  # Explicit-load profile names; a launch from one clears its session/offline identity.
  explicitProfiles = [
    "pi-re"
    "pi-home"
    "pi-base"
  ];
  # Domain helper identity that must not survive a profile transition.
  environment = {
    scrubPrefixes = [ "PI_RE_" ];
    inherit explicitProfiles;
    domainStates = [ "pi-re" ];
    domainConfig = [ "PI_RE_CONFIG" ];
  };
  # Interactive workers run the native Pi directly, so the runner unsets domain helper identity.
  childScrubEnv = [
    "PI_RE_CONFIG"
    "PI_RE_CHILD"
    "PI_RE_CHILD_SESSION_DIR"
    "PI_RE_RESEARCH"
    "PI_RE_RESEARCH_ROOT"
  ];
  rootArguments = {
    value = [
      "--model"
      "--provider"
      "--thinking"
      "--mode"
      "--session"
    ];
    bool = [
      "--print"
      "-p"
      "--continue"
      "-c"
      "--resume"
      "-r"
      "--verbose"
    ];
    modes = [
      "text"
      "json"
    ];
  };
in
{
  inherit builtinTools webTools spawningTools;

  # Native discovery: the launcher only normalizes cross-profile environment.
  native =
    { profile }:
    {
      inherit profile pi environment;
      discovery = "native";
      agentDir = ".pi/agent";
    };

  # Explicit-load roots. Paths are absolute store paths; `sessions` is relative to XDG state.
  explicit =
    {
      profile,
      mcp ? false,
      tools ? builtinTools ++ webTools ++ spawningTools,
      extensions ? commonExtensions,
      instructions ? [ baseInstructions ],
      skills ? commonSkills,
      child ? { },
      subcommands ? { },
      help ? [
        "${profile} [prompt] [--model MODEL] [--provider PROVIDER] [--thinking LEVEL] [--print] [--mode text|json] [--continue|--resume] [--session FILE]"
        "Shared login/settings; separate sessions; explicit base resources."
      ],
      moreHelp ? [ ],
      extra ? { },
    }:
    {
      inherit
        profile
        pi
        environment
        tools
        extensions
        instructions
        skills
        subcommands
        ;
      help = help ++ moreHelp;
      discovery = "explicit";
      agentDir = ".pi/agent";
      sessions = "${profile}/sessions";
      arguments = rootArguments // {
        load = if mcp then lib.remove "--no-mcp" explicitLoadFlags else explicitLoadFlags;
      };
      child = {
        sessions = "${profile}/interactive-subagents/sessions";
        inherit instructions skills;
        extensions = commonExtensions;
        tools =
          builtinTools
          ++ [
            "grep"
            "find"
            "ls"
          ]
          ++ webTools
          ++ spawningTools
          ++ [ "ask_question" ];
        # Already loaded by the profile's extension list, not per granted tool.
        extensionTools = webTools ++ spawningTools;
        flags = childFlags;
        scrubEnv = childScrubEnv;
      }
      // child;
    }
    // extra;
}
