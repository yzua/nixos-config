# Agent hooks: report unreported Git state before ending a turn, and notify the desktop when an agent waits.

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
  # Claude Code pipes the event on stdin; Codex passes it as the last argument.
  agentNotify = pkgs.writeShellScriptBin "agent-notify" ''
    export PATH=${
      lib.makeBinPath [
        pkgs.jq
        pkgs.libnotify
        pkgs.coreutils
      ]
    }:$PATH
    agent="''${1:-agent}"
    if [ "$agent" = codex ]; then event="''${2:-{\}}"; else event="$(cat)"; fi
    body="$(printf '%s' "$event" | jq -r '
      (.message // ."last-assistant-message" // "Waiting for you") | tostring | .[0:240]' 2>/dev/null)"
    where="$(printf '%s' "$event" | jq -r '(.cwd // "") | split("/") | last // ""' 2>/dev/null)"
    case "$agent" in claude) name="Claude Code" ;; codex) name="Codex" ;; *) name="$agent" ;; esac
    notify-send --app-name="$name" "$name''${where:+ · $where}" "''${body:-Waiting for you}" || true
  '';
  # The profile path stays the same across generations, so hook trust survives rebuilds.
  command = agent: "${config.home.profileDirectory}/bin/agent-done-check ${agent}";
  merge = pkgs.writeShellScript "install-agent-done-check-hook" ''
    set -eu
    file="$1" path="$2" command="$3" matcher="''${4:-}"
    ${pkgs.coreutils}/bin/mkdir -p "$(${pkgs.coreutils}/bin/dirname "$file")"
    [ -s "$file" ] || echo '{}' > "$file"
    temporary="$(${pkgs.coreutils}/bin/mktemp "$file.XXXXXX")"
    trap '${pkgs.coreutils}/bin/rm -f "$temporary"' EXIT
    ${lib.getExe pkgs.jq} --arg command "$command" --arg matcher "$matcher" --arg name "''${command##*/}" --argjson path "$path" '
      setpath($path;
        ((getpath($path) // [])
          | map(select(any(.hooks[]?; (.command // "") | contains($name | split(" ")[0])) | not)))
        + [({hooks: [{type: "command", command: $command, timeout: 15}]}
            + (if $matcher == "" then {} else {matcher: $matcher} end))])
    ' "$file" > "$temporary"
    ${pkgs.coreutils}/bin/chmod --reference="$file" "$temporary"
    ${pkgs.coreutils}/bin/mv -f "$temporary" "$file"
    trap - EXIT
  '';
in
{
  home.packages = [
    doneCheck
    agentNotify
  ];

  # Both files are user-owned and also edited by Herdr, so merge one entry instead of replacing them.
  home.activation.installAgentDoneCheckHooks = lib.hm.dag.entryAfter [ "writableFiles" ] ''
    run ${merge} "$HOME/.claude/settings.json" '["hooks","Stop"]' ${lib.escapeShellArg (command "claude")}
    run ${merge} "$HOME/.codex/hooks.json" '["hooks","Stop"]' ${lib.escapeShellArg (command "codex")}
    run ${merge} "$HOME/.claude/settings.json" '["hooks","Notification"]' \
      ${lib.escapeShellArg "${config.home.profileDirectory}/bin/agent-notify claude"} 'permission_prompt|idle_prompt'
    # Codex has no waiting event; its notify program runs when a turn completes.
    if [ -f "$HOME/.codex/config.toml" ] && ! ${pkgs.gnugrep}/bin/grep -q '^notify[[:space:]]*=' "$HOME/.codex/config.toml"; then
      run ${pkgs.gnused}/bin/sed -i '1i notify = ["${config.home.profileDirectory}/bin/agent-notify", "codex"]' "$HOME/.codex/config.toml"
    fi
  '';
}
