# Open the NetBird VPN client from the desktop launcher.

{ pkgs, ... }:

{
  xdg.desktopEntries.netbird = {
    name = "NetBird";
    comment = "Manage the NetBird VPN connection";
    # The user manager can retain its old groups across a desktop logout.
    # Use the same WebKit renderer setting as the NixOS launcher.
    exec = ''/run/wrappers/bin/sg netbird -c "WEBKIT_DISABLE_DMABUF_RENDERER=1 /run/current-system/sw/bin/netbird-ui"'';
    icon = "${pkgs.netbird-ui}/share/icons/hicolor/256x256/apps/netbird.png";
    categories = [ "Network" ];
    terminal = false;
  };
}
