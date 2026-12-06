# Mullvad VPN daemon and GUI, without an automatic connection or setuid bypass.

{
  services.mullvad-vpn = {
    enable = true;
    gui.enable = true;
    enableExcludeWrapper = false;
  };
}
