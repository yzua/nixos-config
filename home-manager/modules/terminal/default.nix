# Install everyday CLI tools and import terminal, shell, and Git configuration.

{ pkgs, ... }:

{
  imports = [
    ./ghostty.nix
    ./git.nix
    ./shell.nix
    ./tmux.nix
  ];

  # Everyday CLI tools without shell-managed packages.
  home.packages = [
    pkgs.ast-grep
    pkgs.bat
    pkgs.bc
    pkgs.btop
    pkgs.choose
    pkgs.fd
    pkgs.file
    pkgs.ffmpeg
    pkgs.fx
    pkgs.gcx
    pkgs.gh
    pkgs.hcloud
    pkgs.htmlq
    pkgs.imagemagick
    pkgs.jq
    pkgs.kubectl
    pkgs.lazydocker
    pkgs.lazygit
    pkgs.microfetch
    pkgs.mitmproxy
    pkgs.nixfmt
    pkgs.nmap
    pkgs.nodejs
    pkgs.nvd
    pkgs.openssl
    pkgs.openssl.dev
    pkgs.pnpm
    pkgs.ripgrep
    pkgs.ruff
    pkgs.sd
    pkgs.shellcheck
    pkgs.shfmt
    pkgs.sops
    pkgs.tokei
    pkgs.tree
    pkgs.uv
    pkgs.vulnix
    pkgs.wireshark-cli
    pkgs.wl-clipboard
    pkgs.yq
    pkgs.yt-dlp
  ];

  # Opt out of gh usage telemetry; extensions have separate settings.
  home.sessionVariables.GH_TELEMETRY = "false";
}
