# NixOS + Home Manager

Workstation configuration for a desktop and a MacBook. NixOS manages the system;
standalone Home Manager manages user apps and preferences. The Pi agent profiles
that the Home configuration installs live beside it in `apps/`.

## Daily use

Run commands from the repo root. Use `nix develop` if a tool is missing.

```sh
just check          # evaluate the flake; builds and activates nothing
just status         # active, saved-preview, and desired generations

just home-preview   # build and review user apps and settings
just home-switch    # apply that reviewed build (no sudo)

just preview        # build and review the system
just switch         # apply that reviewed build
```

- Stage new `.nix` files before checking; Git flakes ignore untracked files.
- A switch applies only the saved preview, and only while it still matches the
  flake. Review the preview first.
- `just switch` refuses a hostname mismatch. To rename the running host on
  purpose, run `ALLOW_HOST_RENAME=1 just switch`.
- When moving an app from NixOS to Home Manager, switch Home Manager first.
- Saved previews are kept as per-output GC roots under
  `${XDG_STATE_HOME:-~/.local/state}/nixos/`. A failed build or review leaves the
  previous one in place.

## Choosing an output

Output names come from `setup` and `laptopSetup` in `flake.nix`. On a configured
machine the scripts pick the system output by hostname and the Home output by
`username@hostname`. If nothing matches they refuse to guess; select one yourself:

```sh
nix eval --json --no-write-lock-file .#nixosConfigurations --apply builtins.attrNames
nix eval --json --no-write-lock-file .#homeConfigurations --apply builtins.attrNames
export NIXOS_CONFIG='<system-output>'
export HOME_CONFIG='<home-output>'
```

A selector chooses a configuration, not a remote machine: activation is always
local, and the Home commands require the output's user and home directory to
match yours. Both Home outputs share one
owner, so selecting the other host's output applies its preferences **here**. To
only build another Home output:

```sh
nix build --no-link --no-write-lock-file \
  ".#homeConfigurations.\"${HOME_CONFIG}\".activationPackage"
```

## The two hosts

Both share tools, account preferences, and dependency pins.

| | Desktop | MacBook |
| --- | --- | --- |
| Host module | `hosts/PC` | `hosts/macbook` ([hardware notes](hosts/macbook/README.md)) |
| Home entry point | `home-manager/home.nix` | `home-manager/laptop.nix` |
| Graphics | NVIDIA | Intel, Retina scaling |
| Session | Niri | Niri, GNOME as fallback |
| Only here | gaming, ARTEX, Home SOPS secrets, EasyEffects, peripherals, Room Cam, OpenDesign, Herdr backups, desktop AI apps | touchpad, power management, key-only OpenSSH |

Mullvad, NetBird, and Tailscale are enrolled per device. Desktop apps and VPN UIs
start with Niri; the Android emulator starts only on demand.

## Layout

- `flake.nix`, `flake.lock`: inputs, outputs, and the `setup` facts for each host.
- `hosts/`: hardware and boot settings per host.
- `modules/nixos/`: reusable system modules (`desktop/`, `networking/`), imported
  explicitly by each host; `base.nix` holds what both hosts share.
- `home-manager/`: user apps and preferences. `common.nix` is the shared import
  list; `home.nix` and `laptop.nix` add only their differences. Under `modules/`:
  `desktop/` (GNOME, Niri, Noctalia), `desktop-apps/`, `terminal/` (shell, tmux,
  Git), `ai/` (agent CLIs, Pi profiles, shared skills, voice), and `vscode/`.
- `packages/`: custom package definitions and their sources.
- `apps/`: the Pi agent profiles' source (`pi-base`, `pi-coding`, `pi-home`,
  `pi-re`) and their tests (`apps/tests/`). The Nix modules that install them are
  in `home-manager/modules/ai/`.
- `secrets/`: SOPS-encrypted YAML only; `.sops.yaml` holds the creation rules.
- `justfile`: command menu. `scripts/generation.sh`: build/review policy, status,
  and guarded switches; `scripts/config.sh`: output selection;
  `scripts/saved-preview-build.sh`: saved-preview lifecycle;
  `scripts/test.sh`: the `just test` suite list.
- `tests/`: offline suites for the workflow, configuration, and desktop helpers;
  `tests/nixeval.py` evaluates flake outputs by name.
- `docs/`: local-only guides and research notes, Git-ignored.

## Features

- **Pi profiles.** `pi` is an alias for `pi-coding`. [Pi base](apps/pi-base/README.md)
  owns the shared extensions and the single login/model configuration in
  `~/.pi/agent`. [`pi-re`](apps/pi-re/README.md) adds the reverse-engineering lab
  and [`pi-home`](apps/pi-home/README.md) adds on-demand Samsung TV control; each
  keeps its own history. Close old RE sessions before the first activation, which
  migrates their logins into the shared configuration.
- **Claude Code** on both hosts, with shared instructions and skills:
  [notes](home-manager/modules/ai/claude-code.md).
- **Done check** (`home-manager/modules/ai/done-check`): Stop hooks for Claude
  Code and Codex, and a Pi base extension, that ask for a `State:` line when a
  turn leaves uncommitted or unpushed Git work, plus desktop notifications when
  Claude Code or Codex waits for you.
- **Shared agent skills**: [ownership and install limits](home-manager/modules/ai/skills.md).
- **Voice actions**: [how recording actions are owned](home-manager/modules/ai/voice/action.md).
- **Herdr session backups**: [notes](home-manager/modules/ai/herdr-backup.md).
- **Typing assistance** (IBus Typing Booster). In Niri, **Super+Shift+B** toggles
  it; in GNOME pick **Typing Booster** from the input-source menu. **Tab** opens
  suggestions, **Tab** again selects, **Space** accepts. Nothing is replaced
  automatically, learning is off, and terminals and VS Code-family editors are
  excluded. Log out and back in after the first system activation.
- **ARTEX** (desktop, `home-manager/modules/artex.nix`): runs the local checkout
  in `~/Documents/ada/artex-global` and its PostgreSQL cluster as loopback-only
  user services that start at login.
- **Agent Reach**: a pinned CLI for public and browser-backed platform searches,
  with explicit login handling for X and Reddit.
- **Desktop-only**: headset EQ, RGB and cooler controls, Steam with custom Proton
  runners, TV game streaming, and Room Cam. Their guides are in the local `docs/`.

## Secrets

Plaintext credentials and private keys stay out of Git and the Nix store; only
SOPS-encrypted files are committed. When setting up another machine, copy logins
over verified SSH with private file permissions. Git signing keys, the GitHub CLI
token (keyring-backed, so copying its config is not enough), and API logins each
move separately.

## Development

Tools come from the pinned Nixpkgs through `nix develop`; no npm or pip install.

```sh
just fmt            # format everything (writes files)
just fmt-check      # read-only formatting check
just lint           # all linters; or lint-ts, lint-python, lint-shell, lint-markdown
just test           # offline regression suites
```

- Formatters and linters: nixfmt, statix, and deadnix for Nix; shfmt and
  ShellCheck for Bash; Biome for TypeScript; Ruff for Python; rumdl for Markdown.
- `just test` never activates anything or makes paid model calls. Besides the dev
  shell it needs the managed Niri, tmux, skills CLI, Node.js, Bun, Herdr, and Pi;
  it names the missing one and stops. `PI_BIN` and `PI_WEB_FETCH_DIR` select
  alternate Pi installations.
- Suites that need a prior build, a live session, or a device are listed as manual
  in `scripts/test.sh`, which fails if a suite is in neither list.
- `just test-preview-roots-gc` checks preview retention by running GC in a
  disposable Nix store, never the workstation's.

## License

Licensed under the [WTFPL, version 2](LICENSE).
