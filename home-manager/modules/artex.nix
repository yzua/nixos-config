# Run a local ARTEX checkout (Go backend with embedded UI + project PostgreSQL cluster)
# as user services, with the CLI/browser toolchain its agents expect.
{
  config,
  lib,
  pkgs,
  ...
}:

let
  # Checkout holding ./artex, ./start.sh, ./config.json and ./pgdata.
  projectDir = "${config.home.homeDirectory}/Documents/ada/artex-global";
  # Loopback-only listeners: UI/API, traffic-recording proxy, project PostgreSQL.
  port = 8787;
  proxyPort = 8788;
  postgresPort = 5432;
  pg = pkgs.postgresql_17;
  # Point the CLI at the Nix-built Chrome instead of a Playwright download.
  chrome = "${pkgs.google-chrome}/bin/google-chrome-stable";
in
{
  # Recon tools the container image bundles; the host build needs them on PATH.
  home.packages = [
    pg
    pkgs.bind.dnsutils
    pkgs.inetutils
    pkgs.unzip
    pkgs.wget
    pkgs.whois
  ];

  # Global playwright-cli config (ships from @playwright/cli in ~/.local).
  home.file.".playwright/cli.config.json".text = builtins.toJSON {
    browser = {
      browserName = "chromium";
      launchOptions = {
        executablePath = chrome;
        headless = true;
      };
    };
  };

  systemd.user.services.artex-postgres = {
    Unit = {
      Description = "ARTEX PostgreSQL cluster (${projectDir}/pgdata)";
      After = [ "network.target" ];
    };
    Service = {
      Type = "simple";
      ExecStart = "${pg}/bin/postgres -D ${lib.escapeShellArg "${projectDir}/pgdata"} -p ${toString postgresPort} -c listen_addresses=127.0.0.1 -c unix_socket_directories=/tmp";
      ExecStop = "${pg}/bin/pg_ctl -D ${lib.escapeShellArg "${projectDir}/pgdata"} stop -m fast";
      Restart = "on-failure";
      RestartSec = 3;
      TimeoutStopSec = 30;
    };
    Install.WantedBy = [ "default.target" ];
  };

  systemd.user.services.artex = {
    Unit = {
      Description = "ARTEX autonomous pentest platform (loopback ${toString port})";
      After = [ "artex-postgres.service" ];
      Requires = [ "artex-postgres.service" ];
    };
    Service = {
      Type = "simple";
      WorkingDirectory = projectDir;
      # pg_isready exits 2 on first refusal; wait for the cluster instead of
      # relying on systemd's restart counter to paper over the startup race.
      ExecStartPre = "/bin/sh -c 'for _ in $(seq 1 60); do ${pg}/bin/pg_isready -h 127.0.0.1 -p ${toString postgresPort} -q && exit 0; sleep 1; done; exit 1'";
      # start.sh is the supervisor: it forwards SIGTERM and honours exit code 75.
      ExecStart = "${projectDir}/start.sh -addr 127.0.0.1:${toString port} -proxy 127.0.0.1:${toString proxyPort}";
      Environment = [
        "PATH=${config.home.homeDirectory}/.local/bin:${config.home.homeDirectory}/.nix-profile/bin:/run/current-system/sw/bin:/usr/bin:/bin"
      ];
      Restart = "on-failure";
      RestartSec = 5;
      KillMode = "mixed";
      TimeoutStopSec = 30;
    };
    Install.WantedBy = [ "default.target" ];
  };
}
