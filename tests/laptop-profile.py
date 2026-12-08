#!/usr/bin/env python3
"""Evaluate MacBook outputs' hardware, lab, voice, and VPNs without activation.

The laptop is whichever system output enables the MacBook FaceTime HD camera,
paired with its `user@host` home output; the machine running the test is irrelevant.
"""

import nixeval

laptops = nixeval.select_systems("c: c.hardware.facetimehd.enable")
assert len(laptops) == 1, f"Expected one MacBook system output, found {laptops}"
system_name = laptops[0]
(home_name,) = [home for system, home in nixeval.output_pairs() if system == system_name]

system = nixeval.system(
    system_name,
    """c: {
      inherit (c.networking) hostName;
      inherit (c.system) stateVersion;
      drivers = c.services.xserver.videoDrivers;
      root = c.fileSystems."/".device;
      boot = c.fileSystems."/boot".device;
      wifi = c.networking.networkmanager.enable;
      niri = c.programs.niri.enable;
      gnome = c.services.desktopManager.gnome.enable;
      fan = c.services.mbpfan.enable;
      power = c.services.power-profiles-daemon.enable;
      tlp = c.services.tlp.enable;
      ssh = { inherit (c.services.openssh) enable settings; };
      steam = c.programs.steam.enable;
      mullvad = c.services.mullvad-vpn.enable;
      netbird = c.services.netbird.clients.default.name;
      tailscale = c.services.tailscale.enable;
      tailscaleFlags = c.services.tailscale.extraSetFlags;
      trim = c.services.fstrim.enable;
      graphicsPackages = map (p: p.pname or p.name) c.hardware.graphics.extraPackages;
      kvm = builtins.elem "kvm" c.users.users.${builtins.head c.services.openssh.settings.AllowUsers}.extraGroups;
    }""",
)
assert system["drivers"] == ["modesetting"], system["drivers"]
assert system["stateVersion"] == "26.05"
assert all(system[key] for key in ["wifi", "niri", "gnome", "fan", "power"])
assert all(system[key].startswith("/dev/disk/by-uuid/") for key in ["root", "boot"])
assert not system["steam"] and not system["tlp"]
assert all(system[key] for key in ["mullvad", "tailscale", "trim", "kvm"])
assert system["netbird"]
assert "intel-vaapi-driver" in system["graphicsPackages"]
assert "--accept-dns=false" in system["tailscaleFlags"]
assert "--accept-routes=false" in system["tailscaleFlags"]
assert "--ssh=false" in system["tailscaleFlags"]
assert system["ssh"]["enable"]
assert not system["ssh"]["settings"]["PasswordAuthentication"]
assert not system["ssh"]["settings"]["KbdInteractiveAuthentication"]
assert system["ssh"]["settings"]["PermitRootLogin"] == "no"

home = nixeval.home(
    home_name,
    """c: {
      packages = map (p: p.pname or p.name) c.home.packages;
      niri = c.xdg.configFile."niri/config.kdl".text;
      autostart = builtins.attrNames c.desktop.autostart;
      voice = c.systemd.user.services.voxtype.Service.ExecStart;
      reInitialized = builtins.hasAttr "initializePiRe" c.home.activation;
      vpnLauncher = builtins.hasAttr "netbird" c.xdg.desktopEntries;
      fontSizes = c.stylix.fonts.sizes;
    }""",
)
packages = home["packages"]
for prefix in ["open-design", "steam"]:
    assert not any(name.startswith(prefix) for name in packages), prefix
for required in ["codex-no-auto-daemon", "opencode-cli", "pi-re", "voxtype", "whisper"]:
    assert any(name.startswith(required) for name in packages), required
assert "scale 2" in home["niri"]
assert "touchpad {" in home["niri"]
assert "voxtype-pi-action" in home["niri"]
assert home["voice"] and home["reInitialized"] and home["vpnLauncher"]
# The laptop starts the same desktop apps and VPN clients as the desktop.
assert set(home["autostart"]) == {
    *("noctalia", "ghostty", "firefox", "vscode", "telegram", "vesktop", "mullvad", "netbird")
}, home["autostart"]
assert "XF86KbdBrightnessUp" in home["niri"]
assert "XF86KbdBrightnessDown" in home["niri"]
assert "Mod+Shift+S" in home["niri"]
assert "Mod+Shift+BackSpace" in home["niri"]
assert home["fontSizes"] == {"desktop": 11, "applications": 12, "terminal": 13, "popups": 11}
print("Laptop hardware, lab, voice, and VPN profile checks passed.")
