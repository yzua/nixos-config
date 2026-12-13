# Daily removal of agent Git worktrees that hold nothing worth keeping, and of
# local branches whose work is already merged.
{
  aiPackages,
  config,
  lib,
  pkgs,
  ...
}:
let
  home = config.home.homeDirectory;
  janitor = pkgs.writeShellScript "worktree-janitor" ''
    export PATH=${lib.makeBinPath [ pkgs.git ]}:$PATH
    exec ${lib.getExe pkgs.python3} ${./worktree-janitor.py} \
      --worktree-root ${lib.escapeShellArg "${home}/.worktrees"} \
      --scan /tmp \
      --herdr ${lib.getExe aiPackages.herdr} \
      --min-idle-days 7 \
      --delete-merged-branches \
      "$@"
  '';
in
{
  home.packages = [
    (pkgs.writeShellScriptBin "worktree-janitor" ''exec ${janitor} "$@"'')
  ];

  systemd.user.services.worktree-janitor = {
    Unit.Description = "Remove idle Git worktrees that hold nothing worth keeping";
    Service = {
      Type = "oneshot";
      ExecStart = "${janitor}";
      Nice = 19;
      IOSchedulingClass = "idle";
    };
  };
  systemd.user.timers.worktree-janitor = {
    Unit.Description = "Daily cleanup of idle Git worktrees";
    Timer = {
      OnCalendar = "daily";
      RandomizedDelaySec = "1h";
      Persistent = true;
    };
    Install.WantedBy = [ "timers.target" ];
  };
}
