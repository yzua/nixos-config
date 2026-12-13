# Always-on T3 Code server, so the phone app can reach agents on this machine.
#
# The server owns ~/.t3 (an ownership lock), so the T3 Code desktop app cannot open
# the same data while it runs; use http://127.0.0.1:3773 in a browser on this
# machine instead. Tailscale Serve publishes the port to the tailnet over HTTPS
# (one-time `tailscale serve --bg 3773`); pairing tokens from `t3 pair` gate access.
# Nix owns the binary, so `t3 service install` and `t3 update` are not used.
{
  aiPackages,
  config,
  ...
}:
{
  systemd.user.services.t3code = {
    Unit = {
      Description = "T3 Code server for desktop browser and phone access";
      After = [ "network-online.target" ];
    };
    Service = {
      ExecStart = "${aiPackages.t3code}/bin/t3 serve --no-browser --port 3773 ${config.home.homeDirectory}";
      # Agents (claude, codex, pi), Git and their helpers come from the user profile.
      Environment = [
        "PATH=${config.home.profileDirectory}/bin:/run/wrappers/bin:/run/current-system/sw/bin"
      ];
      Restart = "on-failure";
      RestartSec = 10;
      # Let in-flight agent turns settle before a stop or restart.
      TimeoutStopSec = 30;
    };
    Install.WantedBy = [ "default.target" ];
  };
}
