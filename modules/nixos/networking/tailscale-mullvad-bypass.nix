# Let Tailscale reach its control plane, relays and peers while Mullvad is connected.

{
  config,
  lib,
  pkgs,
  ...
}:

let
  # tailscaled marks its own sockets (0x80000/0xff0000) so they route via the main
  # table, i.e. around Mullvad's tunnel, where Mullvad's firewall drops them. Mullvad's
  # split-tunnel marks exclude that underlay traffic and the tailnet interface itself.
  # Priority must stay between -200 and 0.
  # https://mullvad.net/en/help/split-tunneling-with-linux-advanced
  marks = "ct mark set 0x00000f41 meta mark set 0x6d6f6c65";
  rules = pkgs.writeText "tailscale-mullvad-bypass.nft" ''
    table inet tailscale_mullvad_bypass
    delete table inet tailscale_mullvad_bypass
    table inet tailscale_mullvad_bypass {
      chain output {
        type route hook output priority -100; policy accept;
        meta mark & 0x00ff0000 == 0x00080000 oifname != "lo" counter ${marks}
        oifname "${config.services.tailscale.interfaceName}" counter ${marks}
      }
      chain input {
        type filter hook input priority -100; policy accept;
        iifname "${config.services.tailscale.interfaceName}" counter ${marks}
      }
    }
  '';
  enabled = config.services.tailscale.enable && config.services.mullvad-vpn.enable;
in
{
  assertions = [
    {
      assertion = enabled;
      message = "Tailscale/Mullvad bypass requires services.tailscale.enable and services.mullvad-vpn.enable.";
    }
  ];

  systemd.services.tailscale-mullvad-bypass = lib.mkIf enabled {
    description = "Exclude Tailscale traffic from Mullvad's VPN tunnel";
    before = [ "tailscaled.service" ];
    requiredBy = [ "tailscaled.service" ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = "${pkgs.nftables}/bin/nft -f ${rules}";
      ExecStop = "${pkgs.nftables}/bin/nft delete table inet tailscale_mullvad_bypass";
    };
  };
}
