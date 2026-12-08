# VS Code with Nix-managed extensions and editor preferences.

{
  config,
  lib,
  pkgs,
  setup,
  ...
}:

let
  extensions = pkgs.vscode-extensions;
  settings = (pkgs.formats.json { }).generate "vscode-settings" (
    (import ./settings.nix { inherit pkgs; }) // setup.desktop.editorSettings
  );
in
{
  imports = [
    ../desktop/autostart.nix
    ../writable-files.nix
  ];

  desktop.autostart.vscode.argv = [ (lib.getExe config.programs.vscode.package) ];

  # Home Manager's userSettings option links settings.json into the read-only
  # store. Extensions write to that file, so reset a writable Nix baseline.
  home.writableFiles.vscode-settings = {
    target = "${config.xdg.configHome}/Code/User/settings.json";
    source = settings;
    policy = "reset-with-backup";
  };

  programs.vscode = {
    enable = true;
    # VS Code cannot install/update extensions in a Nix-managed directory.
    mutableExtensionsDir = false;

    profiles.default = {
      # Use Nixpkgs' pinned VSIXes instead of maintaining Marketplace hashes.
      extensions = [
        # Nix and project environments.
        extensions.jnoortheen.nix-ide
        extensions.mkhl.direnv

        # Python, Go, Rust, and Zig.
        extensions.ms-python.python
        extensions.ms-python.debugpy
        extensions.detachhead.basedpyright
        extensions.charliermarsh.ruff
        extensions.golang.go
        extensions.rust-lang.rust-analyzer
        extensions.vadimcn.vscode-lldb
        extensions.ziglang.vscode-zig

        # Web development: built-in JS/TS plus formatting and language tooling.
        extensions.biomejs.biome
        extensions.yoavbls.pretty-ts-errors
        extensions.svelte.svelte-vscode
        extensions.bradlc.vscode-tailwindcss
        extensions.ecmel.vscode-html-css
        extensions.pranaygp.vscode-css-peek
        extensions.vitest.explorer

        # Shell, data formats, and documentation.
        extensions.timonwong.shellcheck
        extensions.foxundermoon.shell-format
        extensions.redhat.vscode-yaml
        extensions.tamasfe.even-better-toml
        extensions.mikestead.dotenv
        extensions.davidanson.vscode-markdownlint
        extensions.yzhang.markdown-all-in-one

        # Git, navigation, and familiar appearance.
        extensions.editorconfig.editorconfig
        extensions.eamodio.gitlens
        extensions.usernamehw.errorlens
        extensions.gruntfuggly.todo-tree
        extensions.christian-kohler.path-intellisense
        extensions.jdinhlife.gruvbox
        extensions.vscode-icons-team.vscode-icons
      ];
    };
  };
}
