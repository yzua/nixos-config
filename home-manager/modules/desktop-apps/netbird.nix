# Open the NetBird VPN client from the desktop launcher and at login.

{
  config,
  lib,
  pkgs,
  ...
}:

{
  imports = [ ../desktop/autostart.nix ];

  # Reuse the launcher below, including its daemon-control group handling.
  desktop.autostart.netbird.argv = [
    (lib.getExe' pkgs.glib "gio")
    "launch"
    "${config.home.profileDirectory}/share/applications/netbird.desktop"
  ];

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
