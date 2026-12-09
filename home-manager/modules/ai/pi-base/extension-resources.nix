# Build immutable Pi extensions once; each profile explicitly selects what it loads.
{
  pkgs,
  setup,
}:
let
  searchConfig = pkgs.writeText "pi-web-search-config.json" (builtins.toJSON setup.pi.webSearch);
in
pkgs.buildNpmPackage {
  pname = "pi-personal-extensions";
  version = "local";
  src = ../../../../apps/pi-base/extensions/web-fetch;
  npmDepsHash = "sha256-Rbdj6jd25Urxr1wJj1Vl7mefv1IKu5zQhHgt6dOEqaU=";
  npmFlags = [ "--ignore-scripts" ];
  dontNpmBuild = true;
  installPhase = ''
    runHook preInstall
    resources="$out/lib/pi-config"
    mkdir -p "$resources/web-fetch" "$resources/prompt-snippets"
    cp -r node_modules "$resources/web-fetch/"
    cp index.ts package.json "$resources/web-fetch/"
    cp ${../../../../apps/pi-base/extensions/ask-user-question.ts} "$resources/ask-user-question.ts"
    cp ${../../../../apps/pi-base/extensions/network-diagnostics.ts} "$resources/network-diagnostics.ts"
    cp ${../../../../apps/pi-base/extensions/codex-lb-session.ts} "$resources/codex-lb-session.ts"
    cp ${../../../../apps/pi-base/extensions/upstream-retry.ts} "$resources/upstream-retry.ts"
    cp ${../../../../apps/pi-base/extensions/exit-on-quit.ts} "$resources/exit-on-quit.ts"
    cp ${../../../../apps/pi-base/extensions/done-check.ts} "$resources/done-check.ts"
    cp ${../../../../apps/pi-base/extensions/our-free-model.ts} "$resources/our-free-model.ts"
    cp -r ${../../../../apps/pi-base/extensions/prompt-snippets}/. "$resources/prompt-snippets/"
    cp -r ${../../../../apps/pi-base/extensions/interactive-subagents} "$resources/interactive-subagents"
    cp -r ${../../../../apps/pi-base/extensions/web-search} "$resources/web-search"
    chmod u+w "$resources/web-search"
    cp ${searchConfig} "$resources/web-search/config.json"
    runHook postInstall
  '';
}
