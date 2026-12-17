# Run a second Claude Code, `claude-glm`, on the Z.ai GLM Coding Plan in its own config directory.

{
  aiPackages,
  config,
  lib,
  pkgs,
  ...
}:

let
  home = config.home.homeDirectory;
  configDir = "${home}/.claude-glm";
  # The plan serves only GLM-5.4, GLM-5.3 and GLM-5.3-Flash (docs.z.ai/devpack/faq, error 1113).
  models = {
    opus = "glm-5.4";
    sonnet = "glm-5.4";
    haiku = "glm-5.3-flash";
  };
  names = {
    "glm-5.4" = "GLM-5.4";
    "glm-5.3-flash" = "GLM-5.3-Flash";
  };
  environment = {
    CLAUDE_CONFIG_DIR = configDir;
    ANTHROPIC_BASE_URL = "https://api.z.ai/api/anthropic";
    API_TIMEOUT_MS = "3000000";
    # Unrecognized model IDs default to a 200K window; GLM-5.4 serves 1M. The [1m]
    # suffix is avoided because Claude Code documents stripping it only for cloud providers.
    CLAUDE_CODE_MAX_CONTEXT_TOKENS = "1000000";
    CLAUDE_CODE_AUTO_COMPACT_WINDOW = "1000000";
    # Keep update checks, telemetry and error reports away from Anthropic in this profile.
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC = "1";
    DISABLE_TELEMETRY = "1";
  }
  // lib.concatMapAttrs (alias: model: {
    "ANTHROPIC_DEFAULT_${lib.toUpper alias}_MODEL" = model;
    "ANTHROPIC_DEFAULT_${lib.toUpper alias}_MODEL_NAME" = names.${model};
  }) models;
  launcher = pkgs.writeShellScriptBin "claude-glm" ''
    set -eu
    # Pi already stores the plan key; read it at launch so it never enters the Nix store.
    auth="${home}/.pi/agent/auth.json"
    key="$(${lib.getExe pkgs.jq} -r '.zai.key // empty' "$auth" 2>/dev/null || true)"
    if [ -z "$key" ]; then
      echo "claude-glm: no Z.ai key in $auth (.zai.key); add it with Pi's /login or that file." >&2
      exit 1
    fi
    ${lib.concatStrings (
      lib.mapAttrsToList (name: value: "export ${name}=${lib.escapeShellArg value}\n") environment
    )}
    export ANTHROPIC_AUTH_TOKEN="$key"
    unset ANTHROPIC_API_KEY ANTHROPIC_MODEL
    exec ${aiPackages.claude-code}/bin/claude "$@"
  '';
  hook =
    command: matcher:
    {
      hooks = [
        {
          type = "command";
          inherit command;
          timeout = 15;
        }
      ];
    }
    // lib.optionalAttrs (matcher != null) { inherit matcher; };
  bin = "${config.home.profileDirectory}/bin";
  settings = pkgs.writeText "claude-glm-initial-settings.json" (
    builtins.toJSON {
      attribution = {
        commit = "";
        pr = "";
      };
      model = "opus";
      showClearContextOnPlanAccept = true;
      statusLine = {
        type = "command";
        command = ''"$HOME/.claude/statusline"'';
      };
      # Same done-check and desktop notice as the main profile. No Herdr hook: Herdr
      # restores with plain `claude`, which would look in the wrong config directory.
      hooks = {
        Stop = [ (hook "${bin}/agent-done-check claude" null) ];
        Notification = [ (hook "${bin}/agent-notify claude" "permission_prompt|idle_prompt") ];
      };
    }
  );
in
{
  imports = [ ../writable-files.nix ];

  home.packages = [ launcher ];
  home.file = {
    ".claude-glm/CLAUDE.md".source = ./agent-instructions.md;
    # Reuse the installer-owned skill links rather than installing a second set.
    ".claude-glm/skills".source = config.lib.file.mkOutOfStoreSymlink "${home}/.claude/skills";
  };

  home.writableFiles.claude-glm-settings = {
    target = "${configDir}/settings.json";
    source = settings;
    policy = "seed-once";
  };
}
