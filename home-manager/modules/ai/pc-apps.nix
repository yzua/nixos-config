# Desktop-only AI applications and larger workloads beyond the shared coding tools.

{ aiPackages, ... }:

{
  imports = [
    ./herdr-backup.nix
    ./worktree-janitor.nix
    ./open-design.nix
    ./t3code.nix
  ];

  # Settings, logins, and session data remain writable and outside Nix.
  home.packages = with aiPackages; [
    antigravity-cli
    chatgpt
    ctx
    t3code # `t3` CLI: pairing and thread scripts for the server in t3code.nix
    t3code-desktop
    zcode
  ];
}
