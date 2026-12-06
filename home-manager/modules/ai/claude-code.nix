# Install Claude Code and seed editable first-run preferences.

{
  aiPackages,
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
      attribution.commit = "";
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
  home.packages = [ aiPackages.claude-code ];
  home.file = {
    ".claude/CLAUDE.md".source = ./agent-instructions.md;
    ".claude/statusline".source = statusLine;
  };

  # Claude writes user preferences from /config. Keep existing settings and links.
  home.activation.seedClaudeSettings = lib.hm.dag.entryAfter [ "linkGeneration" ] ''
    if [[ ! -e "$HOME/.claude/settings.json" && ! -L "$HOME/.claude/settings.json" ]]; then
      run install -m 600 ${settings} "$HOME/.claude/settings.json"
    fi
  '';
}
