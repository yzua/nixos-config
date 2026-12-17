# Mullvad VPN daemon and GUI, without an automatic connection or setuid bypass.

{
  config,
  lib,
  pkgs,
  ...
}:
let
  mullvad = "${config.services.mullvad-vpn.package}/bin/mullvad";
  # Cloudflare, reached through the tunnel. Mullvad's own resolver SERVFAILs on a
  # few hosts whose authoritative chain it can't follow (e.g. chat.z.ai's Alibaba
  # GTM via initaa.com), which breaks them in every browser; Cloudflare resolves
  # them. Split-DNS for netbird/tailscale internal domains is unaffected.
  customDns = [
    "1.1.1.1"
    "1.0.0.1"
  ];
in
{
  services.mullvad-vpn = {
    enable = true;
    gui.enable = true;
    enableExcludeWrapper = false;
  };

  # Reassert the custom DNS on each boot so it is declarative, not just daemon state.
  systemd.services.mullvad-custom-dns = {
    description = "Set Mullvad custom DNS (Cloudflare, routed through the tunnel)";
    after = [ "mullvad-daemon.service" ];
    wants = [ "mullvad-daemon.service" ];
    wantedBy = [ "multi-user.target" ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      # The daemon's RPC socket may not be ready the instant the unit starts; retry.
      ExecStart = pkgs.writeShellScript "mullvad-custom-dns" ''
        for _ in $(seq 1 30); do
          if ${mullvad} dns set custom ${lib.escapeShellArgs customDns}; then
            exit 0
          fi
          sleep 2
        done
        echo "mullvad-custom-dns: daemon never accepted the DNS setting" >&2
        exit 1
      '';
    };
  };
}
