# Install pinned Chrome DevTools CLI/MCP commands with NixOS browser discovery.

{ pkgs, ... }:

{
  home.packages = [ (import ./package.nix { inherit pkgs; }) ];
}
