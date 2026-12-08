# Standalone desktop home: the shared profile plus desktop-only apps and workloads.

{
  imports = [
    ./common.nix
    ./modules/ai
    ./modules/artex.nix
    ./modules/desktop-apps
    ./modules/gaming.nix
    ./modules/secrets.nix
  ];

  services.artex.enable = true;
}
