"""Offline Nix evaluation helpers and flake-output fixtures shared by config tests.

Fixtures name outputs explicitly. Names come from the flake's own outputs, never
from the machine running the test, so every suite checks the same configurations
on every host.
"""

import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Expressions passed to evaluate() continue this `let` with `root` and `flake` bound.
PREAMBLE = """
let
  root = builtins.toPath (builtins.getEnv "CONFIG_TEST_REPO");
  flake = builtins.getFlake (toString root);
"""
_OUTPUT_NAME = re.compile(r"[a-zA-Z0-9_.@-]+")


def _run(arguments, environment=None, timeout=300):
    result = subprocess.run(
        ["nix", "eval", "--offline", "--no-write-lock-file", "--json", *arguments],
        cwd=ROOT,
        env=dict(os.environ, CONFIG_TEST_REPO=str(ROOT), **(environment or {})),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr)
    return json.loads(result.stdout)


def evaluate(expression, environment=None, timeout=300):
    """Evaluate an impure expression that continues PREAMBLE's `let ... in`."""
    return _run(["--impure", "--expr", PREAMBLE + expression], environment, timeout)


def apply(reference, function, timeout=300):
    """Apply a Nix function to a flake attribute such as `homeConfigurations`."""
    return _run([f".#{reference}", "--apply", function], timeout=timeout)


def output_names(group):
    """Sorted names of `nixosConfigurations` or `homeConfigurations`."""
    return sorted(apply(group, "builtins.attrNames"))


def _reference(group, name):
    if not _OUTPUT_NAME.fullmatch(name):
        raise ValueError(f"Invalid output name: {name!r}")
    return f'{group}."{name}".config'


def system(name, function):
    """Apply a function to one named NixOS output's `config`."""
    return apply(_reference("nixosConfigurations", name), function)


def home(name, function):
    """Apply a function to one named Home Manager output's `config`."""
    return apply(_reference("homeConfigurations", name), function)


def output_pairs():
    """(system, home) names where the home is `user@<system's evaluated hostName>`."""
    hosts = apply("nixosConfigurations", "builtins.mapAttrs (_: s: s.config.networking.hostName)")
    homes = output_names("homeConfigurations")
    return [
        (system_name, home_name)
        for system_name, host in sorted(hosts.items())
        for home_name in homes
        if home_name.partition("@")[2] == host
    ]


def select_systems(predicate):
    """Names of NixOS outputs whose `config` satisfies a Nix predicate."""
    return sorted(
        apply(
            "nixosConfigurations",
            f"systems: builtins.filter (n: ({predicate}) systems.${{n}}.config)"
            " (builtins.attrNames systems)",
        )
    )
