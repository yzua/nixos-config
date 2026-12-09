# Pinned Chrome DevTools CLI/MCP commands, patched to use the Nix-provided Chrome.

{ pkgs }:

let
  # Only the manifest and lockfile are inputs, so module edits never rebuild it.
  src = pkgs.lib.fileset.toSource {
    root = ./.;
    fileset = pkgs.lib.fileset.unions [
      ./package.json
      ./pnpm-lock.yaml
    ];
  };
in
pkgs.stdenvNoCC.mkDerivation (finalAttrs: {
  pname = "chrome-devtools-mcp";
  version = (builtins.fromJSON (builtins.readFile ./package.json)).dependencies.chrome-devtools-mcp;
  inherit src;

  pnpmDeps = pkgs.fetchPnpmDeps {
    inherit (finalAttrs) pname version src;
    inherit (pkgs) pnpm;
    fetcherVersion = 4;
    hash = "sha256-8QVwmFC06YFrtuK27DUTrgQgtNZRWQWEbvrepWcPdnE=";
  };

  nativeBuildInputs = [
    pkgs.makeWrapper
    pkgs.nodejs
    pkgs.pnpm
    pkgs.pnpmConfigHook
  ];

  dontBuild = true;
  installPhase = ''
    runHook preInstall
    substituteInPlace node_modules/chrome-devtools-mcp/build/src/config/mcp-options.js \
      --replace-fail "args.channel = 'stable';" \
      "args.executablePath = '${pkgs.google-chrome}/bin/google-chrome-stable';"
    mkdir -p "$out/bin" "$out/lib/${finalAttrs.pname}"
    cp -r node_modules "$out/lib/${finalAttrs.pname}/"
    for bin in "$out/lib/${finalAttrs.pname}/node_modules/.bin/"*; do
      [ -f "$bin" ] || continue
      makeWrapper "$bin" "$out/bin/$(basename "$bin")" \
        --prefix PATH : "${pkgs.nodejs}/bin" \
        --set-default CHROME_DEVTOOLS_MCP_NO_UPDATE_CHECKS 1
    done
    test -x "$out/bin/chrome-devtools"
    test -x "$out/bin/chrome-devtools-mcp"
    runHook postInstall
  '';
})
