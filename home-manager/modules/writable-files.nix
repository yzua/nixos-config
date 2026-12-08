# Install writable copies of Nix-built files that apps edit in place.

{ config, lib, ... }:

let
  inherit (lib) mkOption types;
  backupRoot = "${config.xdg.stateHome}/nixos";
  # One shell function keeps refusal, dry-run, backup and atomic replacement identical.
  installer = ''
    installWritableFile() {
      local name="$1" policy="$2" mode="$3" source="$4" target="$5"
      local directory backupDir tmp
      if [[ -L "$target" || ( -e "$target" && ! -f "$target" ) ]]; then
        # A seeded file belongs to the user once anything occupies its path.
        if [[ "$policy" == seed-once ]]; then
          return 0
        fi
        echo "Writable $name path is not a regular file: $target" >&2
        exit 1
      fi
      if [[ -f "$target" ]]; then
        if [[ "$policy" == seed-once ]]; then
          return 0
        fi
        if cmp -s "$source" "$target"; then
          if [[ ! -v DRY_RUN ]]; then
            chmod "$mode" "$target"
          fi
          return 0
        fi
      fi
      if [[ -v DRY_RUN ]]; then
        echo "Would install writable $name at $target"
        return 0
      fi
      directory="$(dirname "$target")"
      mkdir -p "$directory"
      if [[ -f "$target" ]]; then
        mkdir -p ${lib.escapeShellArg backupRoot}
        backupDir="$(mktemp -d ${lib.escapeShellArg backupRoot}/"$name.XXXXXXXX")"
        cp -p "$target" "$backupDir/''${target##*/}"
        echo "Backed up previous $name to $backupDir/''${target##*/}"
      fi
      tmp="$(mktemp "$directory/.''${target##*/}.XXXXXXXX")"
      cp "$source" "$tmp"
      chmod "$mode" "$tmp"
      if ! mv -f "$tmp" "$target"; then
        rm -f "$tmp"
        echo "Could not replace writable $name at $target" >&2
        exit 1
      fi
    }
  '';
in
{
  options.home.writableFiles = mkOption {
    default = { };
    description = ''
      Files installed as private regular files instead of read-only store links.
      `seed-once` never touches an occupied path; `reset-with-backup` replaces a
      differing file after copying it under the XDG state directory, and refuses
      symlinks or other non-regular paths.
    '';
    type = types.attrsOf (
      types.submodule {
        options = {
          target = mkOption {
            type = types.strMatching "/.+";
            description = "Absolute path of the writable copy, resolved at evaluation time.";
          };
          source = mkOption {
            type = types.path;
            description = "Nix-built file copied to the target.";
          };
          policy = mkOption {
            type = types.enum [
              "seed-once"
              "reset-with-backup"
            ];
          };
          mode = mkOption {
            type = types.strMatching "[0-7]{3,4}";
            default = "600";
          };
        };
      }
    );
  };

  # After linkGeneration, so a previous generation's managed symlink is already gone.
  config.home.activation.writableFiles = lib.hm.dag.entryAfter [ "linkGeneration" ] (
    installer
    + lib.concatStrings (
      lib.mapAttrsToList (name: file: ''
        installWritableFile ${
          lib.escapeShellArgs [
            name
            file.policy
            file.mode
            # Interpolate so a local path literal is copied into the store.
            "${file.source}"
            file.target
          ]
        }
      '') config.home.writableFiles
    )
  );
}
