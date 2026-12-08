# Declare the login autostart list that app modules contribute to and Niri spawns.

{ lib, ... }:

{
  options.desktop.autostart = lib.mkOption {
    default = { };
    description = ''
      Commands the desktop session starts at login, keyed by owning app.
      Entries start in ascending `order`, then by name.
    '';
    type = lib.types.attrsOf (
      lib.types.submodule {
        options = {
          argv = lib.mkOption {
            type = lib.types.nonEmptyListOf lib.types.str;
            description = "Program and arguments, without shell parsing.";
          };
          order = lib.mkOption {
            type = lib.types.int;
            default = 1000;
          };
        };
      }
    );
  };
}
