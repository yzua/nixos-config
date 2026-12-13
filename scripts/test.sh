#!/usr/bin/env bash
# Run the explicitly offline regression suites, never activation or live lab checks.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# Config and desktop suites live in tests/; Pi application suites in apps/tests/.
# Suites needing a prior build, a live session/device/namespace, or an argument
# are deliberately manual; every other *.py in those two folders must run below.
# easyeffects/peripherals read built home/system generations (run after previews);
# open-design takes a package path; netbird-mullvad-routing needs a network
# namespace; pi-herdr-{focus,live,re} need a live session; pi-re-{loader,rea-*}
# are opt-in managed-tool checks.
manual_suites=(
  easyeffects peripherals open-design netbird-mullvad-routing
  pi-herdr-focus pi-herdr-live pi-herdr-re
  pi-re-loader pi-re-rea-integration pi-re-rea-workflows
)
# Imported helpers and fakes, not suites.
helpers=(nixeval pi_test_support voice-action.fake)

for tool in python3 just bun node nix git tmux herdr niri skills; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    printf 'Missing regression prerequisite: %s. Run from nix develop with the managed apps available.\n' "$tool" >&2
    exit 1
  fi
done
python3 -B apps/tests/pi_test_support.py

ran=()
bash tests/workflow.sh
node --test apps/tests/pi-subagents-unit.test.mjs
node --test apps/tests/pi-subagents-recall.test.mjs
bun test apps/tests/pi-network-diagnostics.test.ts
run_suites() {
  local dir="$1" suite
  shift
  for suite in "$@"; do
    printf '\n== %s ==\n' "$suite"
    python3 -B "$dir/$suite.py"
    ran+=("$suite")
  done
}

run_suites tests \
  audio-startup lighting-startup typing-booster room-camera hand-motion netbird-mullvad \
  steam-mouse-grab herdr-backup worktree-janitor voice-action skills skill-audit agent-done-check
run_suites apps/tests \
  pi-config pi-profiles pi-home-tv pi-test-support pi-subagents pi-extensions pi-web-search \
  pi-herdr pi-codex-cache pi-upstream-retry pi-our-free-model pi-resume-dispatch pi-herdr-reporting \
  pi-re-private-fs pi-re-process pi-re-config pi-re-rea pi-re-android pi-re-runtime pi-re-traffic \
  pi-re-subagent pi-re-research pi-re-browser pi-re-lab

# Configuration suites evaluate every flake output by name, independent of this host.
run_suites tests \
  writable-files git-hooks network-contracts bluetooth home-activation niri-config xdg-open \
  tmux-config laptop-profile remote-desktop

# A new suite must be added to a list above, so "manual" never means "forgotten".
unlisted=()
for file in tests/*.py apps/tests/*.py; do
  suite="$(basename "$file" .py)"
  if [[ " ${ran[*]} ${manual_suites[*]} ${helpers[*]} " != *" $suite "* ]]; then
    unlisted+=("$suite")
  fi
done
if ((${#unlisted[@]})); then
  printf '\nUnlisted test suites (run them or declare them manual in scripts/test.sh): %s\n' "${unlisted[*]}" >&2
  exit 1
fi
