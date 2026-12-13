# Install Claude Code with writable preferences and native Herdr session restore.

{
  aiPackages,
  config,
  lib,
  pkgs,
  ...
}:

let
  statusLine = pkgs.writeShellScript "claude-statusline" ''
    exec ${lib.getExe pkgs.jq} -r '
      def usage($label): if type == "number" then "\($label) \(round)%" else empty end;
      [
        (.model.display_name // "Claude"),
        (.context_window.used_percentage | usage("ctx")),
        (.rate_limits.five_hour.used_percentage | usage("5h")),
        (.rate_limits.seven_day.used_percentage | usage("7d"))
      ] | join(" · ")
    '
  '';
  settings = pkgs.writeText "claude-initial-settings.json" (
    builtins.toJSON {
      attribution = {
        commit = "";
        pr = "";
      };
      showClearContextOnPlanAccept = true;
      statusLine = {
        type = "command";
        # The writable settings can outlive the generation that seeded them.
        command = ''"$HOME/.claude/statusline"'';
      };
    }
  );
in
{
  imports = [ ../writable-files.nix ];

  home.packages = [ aiPackages.claude-code ];
  home.file = {
    ".claude/CLAUDE.md".source = ./agent-instructions.md;
    ".claude/statusline".source = statusLine;
  };

  # /config edits these preferences, so seed them once and leave them to the user.
  home.writableFiles.claude-settings = {
    target = "${config.home.homeDirectory}/.claude/settings.json";
    source = settings;
    policy = "seed-once";
  };

  # Herdr merges its SessionStart hook into the seeded or user-owned settings.
  home.activation.installClaudeHerdrHook = lib.hm.dag.entryAfter [ "writableFiles" ] ''
    if ! run ${lib.getExe aiPackages.herdr} integration install claude; then
      echo "Warning: Claude session restore in Herdr needs its hook. Retry with 'herdr integration install claude' after resolving the error above." >&2
    fi
  '';
}
