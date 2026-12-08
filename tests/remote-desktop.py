#!/usr/bin/env python3
"""Check every output's streaming role: Sunshine hosts and Moonlight clients."""

import json
import re
import shlex
import subprocess

import nixeval

host_count = client_count = 0
for system_name in nixeval.output_names("nixosConfigurations"):
    system_ref = f'nixosConfigurations."{system_name}"'
    host = nixeval.system(
        system_name,
        """c: if !c.services.sunshine.enable then null else {
          sunshine = {
            inherit (c.services.sunshine) enable autoStart openFirewall capSysAdmin settings applications;
            cudaDisabled = builtins.elem "-DSUNSHINE_ENABLE_CUDA=OFF" c.services.sunshine.package.cmakeFlags;
          };
          firewall = {
            inherit (c.networking.firewall) enable allInterfaces extraCommands extraInputRules trustedInterfaces;
            nftables = c.networking.nftables.enable;
          };
          wrapper = builtins.hasAttr "sunshine" c.security.wrappers;
          uinput = c.hardware.uinput.enable;
          publishing = with c.services.avahi.settings.publish;
            !disable-publishing || !disable-user-service-publishing;
          service = c.systemd.user.services.sunshine;
        }""",
    )
    if host is None:
        continue
    host_count += 1
    sunshine = host["sunshine"]
    assert sunshine["enable"] and sunshine["autoStart"]
    assert not sunshine["openFirewall"] and not sunshine["capSysAdmin"]
    assert not host["wrapper"] and host["uinput"]
    assert not host["publishing"] and not sunshine["cudaDisabled"]
    settings = sunshine["settings"]
    assert settings["capture"] == "wlr"
    assert settings["encoder"] == "nvenc"
    assert settings["origin_web_ui_allowed"] == "pc"
    assert settings["upnp"] == "disabled"
    assert settings["address_family"] == "ipv4"
    assert settings["lan_encryption_mode"] == settings["wan_encryption_mode"] == 2
    assert settings["controller"] == "enabled"
    assert settings["gamepad"] == "x360"
    apps = sunshine["applications"]["apps"]
    assert len(apps) == 2
    assert set(apps[0]) == {"name"}
    assert set(apps[1]) == {"name", "prep-cmd", "detached"}
    assert len(apps[1]["prep-cmd"]) == 1
    assert set(apps[1]["prep-cmd"][0]) == {"do", "undo"}
    assert len(apps[1]["detached"]) == 1
    assert apps[1]["detached"][0].endswith("/bin/steam -bigpicture")
    assert host["service"]["serviceConfig"]["UMask"] == "0077"
    assert host["service"]["unitConfig"]["ConditionUser"]
    firewall = host["firewall"]
    assert firewall["enable"] and firewall["trustedInterfaces"] == ["lo"]
    assert not firewall["nftables"] and not firewall["extraInputRules"]
    for interface in firewall["allInterfaces"].values():
        for protocol, protected in [
            ("TCP", {47984, 47989, 47990, 48010}),
            ("UDP", {47998, 47999, 48000}),
        ]:
            assert not protected & set(interface[f"allowed{protocol}Ports"])
            for port_range in interface[f"allowed{protocol}PortRanges"]:
                assert not any(port_range["from"] <= p <= port_range["to"] for p in protected)
    remote = nixeval.apply(system_ref + "._module.specialArgs.setup.remoteDesktop", "x: x")
    streaming_rules = [
        shlex.split(line)
        for line in firewall["extraCommands"].splitlines()
        if "-j nixos-fw-accept" in line or "-j ACCEPT" in line
    ]
    clients = {remote["clientAddress"], remote["tv"]["clientAddress"]}
    assert len(clients) == 2
    assert apps[0]["name"] == remote["appName"]
    assert apps[1]["name"] == remote["tv"]["appName"]
    monitors = nixeval.apply(system_ref + "._module.specialArgs.setup.monitors", "x: x")
    primary = next(monitor for monitor in monitors if monitor["primary"])
    for action, mode in [("do", remote["tv"]["mode"]), ("undo", primary["mode"])]:
        # Sunshine uses Boost.Process, not a shell: POSIX single quotes are not
        # understood. Only pass a bare script path; shell quoting belongs inside.
        command = apps[1]["prep-cmd"][0][action]
        assert re.fullmatch(r"/nix/store/[a-z0-9]+-sunshine-tv-mode-[^\s/]+", command), (
            "Sunshine prep commands must be bare wrapper paths, not shell-quoted argv"
        )
        context = nixeval.apply(
            system_ref + ".config.services.sunshine.applications.apps",
            f'apps: builtins.getContext ((builtins.head ((builtins.elemAt apps 1).prep-cmd))."{action}")',
        )
        derivations = json.loads(
            subprocess.check_output(["nix", "derivation", "show", *context], text=True)
        )
        # Nix 2.34+ wraps the derivation map in a versioned object.
        derivations = derivations.get("derivations", derivations)
        assert len(derivations) == 1
        derivation = next(iter(derivations.values()))
        script = (derivation.get("structuredAttrs") or derivation["env"])["text"]
        lines = [line for line in script.splitlines() if line and not line.startswith("#!")]
        assert len(lines) == 1
        argv = shlex.split(lines[0])
        assert argv[0] == "exec" and argv[1].endswith("/bin/niri")
        assert argv[2:] == ["msg", "output", primary["match"], "mode", mode]
    assert len(streaming_rules) == 2 * len(clients)
    expected = {
        (client + "/32", protocol, ports)
        for client in clients
        for protocol, ports in [
            ("tcp", "47984,47989,48010"),
            ("udp", "47998:48000"),
        ]
    }
    actual = set()
    for rule in streaming_rules:
        assert rule[:3] == ["iptables", "-A", "nixos-fw"]
        assert rule[rule.index("-i") + 1] == remote["hostInterface"]
        actual.add(
            (
                rule[rule.index("-s") + 1],
                rule[rule.index("-p") + 1],
                rule[rule.index("--dports") + 1],
            )
        )
        assert rule[rule.index("-d") + 1] == remote["hostAddress"]
        assert rule[rule.index("--dports") + 1] in {"47984,47989,48010", "47998:48000"}
        assert rule[-2:] == ["-j", "nixos-fw-accept"]
    assert actual == expected
    print(f"{system_name}: restricted encrypted Sunshine LAN policy checks passed.")

for home_name in nixeval.output_names("homeConfigurations"):
    client = nixeval.home(
        home_name,
        """c: if !(builtins.hasAttr "pc-desktop" c.xdg.desktopEntries) then null else {
          packages = map (p: p.pname or p.name) c.home.packages;
          launcher = { inherit (c.xdg.desktopEntries.pc-desktop) exec terminal; };
        }""",
    )
    if client is None:
        continue
    client_count += 1
    assert "moonlight-qt" in client["packages"]
    assert any(name.startswith("pc-desktop") for name in client["packages"])
    assert not client["launcher"]["terminal"]
    assert client["launcher"]["exec"].endswith("/bin/pc-desktop")
    print(f"{home_name}: Moonlight client launcher checks passed.")

# Both roles must exist somewhere, or the role detection itself regressed.
assert host_count and client_count, f"Roles missing: {host_count} hosts, {client_count} clients"
