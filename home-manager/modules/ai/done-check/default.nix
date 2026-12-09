# Remind Claude Code, Codex and Pi to report unreported Git state before ending a turn.

{
  config,
  lib,
  pkgs,
  ...
}:

let
  doneCheck = pkgs.writeShellScriptBin "agent-done-check" ''
    export PATH=${lib.makeBinPath [ pkgs.git ]}:$PATH
    exec ${pkgs.python3}/bin/python3 -I ${./done-check.py} "$@"
  '';
  # The profile path stays the same across generations, so hook trust survives rebuilds.
  command = agent: "${config.home.profileDirectory}/bin/agent-done-check ${agent}";
  merge = pkgs.writeShellScript "install-agent-done-check-hook" ''
    set -eu
    file="$1" path="$2" command="$3"
    ${pkgs.coreutils}/bin/mkdir -p "$(${pkgs.coreutils}/bin/dirname "$file")"
    [ -s "$file" ] || echo '{}' > "$file"
    temporary="$(${pkgs.coreutils}/bin/mktemp "$file.XXXXXX")"
    trap '${pkgs.coreutils}/bin/rm -f "$temporary"' EXIT
    ${lib.getExe pkgs.jq} --arg command "$command" --argjson path "$path" '
      setpath($path;
        ((getpath($path) // [])
          | map(select(any(.hooks[]?; (.command // "") | contains("agent-done-check")) | not)))
        + [{hooks: [{type: "command", command: $command, timeout: 15}]}])
    ' "$file" > "$temporary"
    ${pkgs.coreutils}/bin/chmod --reference="$file" "$temporary"
    ${pkgs.coreutils}/bin/mv -f "$temporary" "$file"
    trap - EXIT
  '';
in
{
  home.packages = [ doneCheck ];

  # Both files are user-owned and also edited by Herdr, so merge one entry instead of replacing them.
  home.activation.installAgentDoneCheckHooks = lib.hm.dag.entryAfter [ "writableFiles" ] ''
    run ${merge} "$HOME/.claude/settings.json" '["hooks","Stop"]' ${lib.escapeShellArg (command "claude")}
    run ${merge} "$HOME/.codex/hooks.json" '["hooks","Stop"]' ${lib.escapeShellArg (command "codex")}
  '';
}
