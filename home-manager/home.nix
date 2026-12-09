# Standalone desktop home: the shared profile plus desktop-only apps and workloads.

{
  imports = [
    ./common.nix
    ./modules/ai/pc-apps.nix
    ./modules/artex.nix
    ./modules/desktop-apps/pc-only.nix
    ./modules/gaming.nix
    ./modules/secrets.nix
  ];
}
