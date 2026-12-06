# Install the official FreePi CLI and its locked runtime dependencies.
{
  lib,
  buildNpmPackage,
  fetchurl,
  jq,
  nodejs_24,
}:

buildNpmPackage (finalAttrs: {
  pname = "free-pi-cli";
  version = "0.6.28";
  src = fetchurl {
    url = "https://registry.npmjs.org/free-pi-cli/-/free-pi-cli-${finalAttrs.version}.tgz";
    hash = "sha256-IP31Y6JBYG+VAqJulzRL+vUgBCh56w8NtwiN5/WkFYs=";
  };
  nodejs = nodejs_24;
  npmDepsHash = "sha256-sfjHFzJKVDSCm2J2qp1IqxWa9bJSFMSaFMKGqjSN7/E=";
  npmFlags = [ "--ignore-scripts" ];
  dontNpmBuild = true;
  # The patch also runs in fetchNpmDeps, which has its own build inputs.
  # The prebuilt npm tarball carries monorepo-only workspace dev dependencies.
  postPatch = ''
    ${lib.getExe jq} 'del(.devDependencies, .scripts)' package.json > package.json.tmp
    mv package.json.tmp package.json
  '';
  # Upgrades are managed by Nix rather than the CLI's global npm updater.
  makeWrapperArgs = [ "--set FREEPI_NO_AUTO_UPDATE 1" ];

  meta = {
    description = "Ad-supported Pi-based terminal coding agent";
    homepage = "https://freepi.ai";
    license = lib.licenses.mit;
    mainProgram = "free-pi-cli";
  };
})
