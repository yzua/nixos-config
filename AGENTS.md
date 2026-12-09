# Repository guidance

NixOS plus standalone Home Manager for a desktop and a laptop. `README.md` covers
daily commands, output selection, and the layout.

## Workflow

- Stage new `.nix` files before evaluating or previewing; Git flakes ignore
  untracked files. Start each `.nix` file with a short `#` purpose header.
- After changing NixOS or Home Manager config, run `just check` and the relevant
  preview (`just preview`, `just home-preview`). Get approval before a preview
  that needs a substantial local build. Report validation failures; never
  activate to test.
- `just check` and `just status` only evaluate. `just fmt-check` and `just lint`
  are read-only and run from `nix develop`; `just fmt` writes files.
- Review the saved preview before `just switch` or `just home-switch` (no sudo for
  Home Manager). Unqualified `nixos-rebuild` uses `/etc/nixos`, not this flake.
- When moving apps or settings from NixOS to Home Manager, preview and switch Home
  Manager **first**, then NixOS, so apps do not disappear between activations.
- `NIXOS_CONFIG` / `HOME_CONFIG` select a configuration, not an activation target:
  activation is local, and Home commands require the caller's user and home.
- Workflow changes start in `justfile` and `scripts/generation.sh` (selected-output
  facts, build/review policy, status, guarded activation). It sources
  `scripts/config.sh` (output selection) and `scripts/saved-preview-build.sh`
  (saved-preview lifecycle and freshness). Test with `bash tests/workflow.sh`,
  which mocks Nix and activation.
- Before changing Firefox profiles, GNOME input sources, MIME defaults, SOPS
  secrets, audio, gaming, or Tor, read the feature module. Firefox profile paths
  do not migrate browser data. `just home-preview` reports managed-file conflicts
  and declared GNOME input sources, not arbitrary dconf changes.

## Where things go

- `flake.nix`: inputs, outputs, tooling, and the copy-sensitive `setup` block. Add
  new fixed host, account, locale, input, display, GPU, or Git values to `setup`
  and pass them to the modules that use them.
- `hosts/<host>/`: generated hardware and storage facts
  (`hardware-configuration.nix`; keep its warning header and contents intact) and
  boot configuration.
- `modules/nixos/`: reusable system features, imported explicitly by each host.
- `home-manager/`: `home.nix` (desktop) and `laptop.nix` both import `common.nix`,
  the explicit shared import list, and add only their own modules. App modules add
  their login launch to `desktop.autostart`, which Niri reads.
- `apps/`: source of the Pi profiles (`pi-base`, `pi-coding`, `pi-home`, `pi-re`)
  with their suites in `apps/tests/`. The Nix modules that package and install
  them stay in `home-manager/modules/ai/` and reference `apps/` by path.
- `tests/`: workflow, configuration, and desktop-helper suites. Run one directly
  (`python3 -B tests/<suite>.py`) or all with `just test`. `scripts/test.sh` fails
  on any suite in either test folder that it does not list as automatic or
  manual, so register new suites there.
- NixOS owns system services and intentionally system-wide packages; Home Manager
  owns user apps and preferences. Give each setting one owner.
- Prefer direct option definitions and feature-named modules. Add an enable
  option, role hierarchy, or host inventory only for real shared behavior.
- Keep reusable content portable: derive identities, home and device paths, and
  output names from `setup`, the selected configuration, or the caller. If
  selection is ambiguous, ask for `NIXOS_CONFIG` / `HOME_CONFIG` rather than guess.

## Feature rules

- Voice recording: route mutations through `home-manager/modules/ai/voice/action.sh`
  so shortcuts respect shared action ownership. Verify with
  `python3 -B tests/voice-action.py`.
- Shared skills: read `home-manager/modules/ai/skills.md` before changing
  preparation or installation, keep skills.sh ownership of mutable copies, and
  verify with `python3 -B tests/skills.py`.

## Safety constraints

- Packages: check the configured trusted caches first. For a substantial local
  build, prefer a maintained prebuilt Nixpkgs variant or an official binary
  packaged through Nix, explain the tradeoff, and get approval. Add no untrusted
  caches or unverified binaries silently.
- State versions: preserve `setup.stateVersion` and the independently declared
  `laptopSetup.stateVersion`. Change them only in a deliberate, reviewed state
  migration.
- Secrets: keep plaintext credentials, tokens, passwords, and private keys out of
  Git and Nix store paths. SOPS-encrypted files may be committed. Discuss secret
  management before introducing a new approach.
- Dependencies: update `flake.lock` and inputs only in a separately reviewed
  change with build previews. On a fixed-output hash mismatch, verify the intended
  upstream artifact before accepting a new hash.
- Activation guards: the NixOS hostname must match the running host unless a
  rename is explicitly approved (`ALLOW_HOST_RENAME=1 just switch`); the Home Manager user and home must match the
  caller. Switch only the saved, still-current preview build. `check` and `status`
  must never activate.
