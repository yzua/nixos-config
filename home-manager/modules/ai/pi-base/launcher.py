#!/usr/bin/env python3
"""Launch any Pi profile from its generated spec: one login/settings path, explicit loadouts.

The spec (see profile-spec.nix) declares argument policy, root tools/resources,
child policy, environment scrubbing and profile subcommands. Domain entry points
(pi-re/launcher.py) reuse these functions and add only their own loadout rules.
"""

import json
import os
import sys
from pathlib import Path


def checked_args(args, sessions, spec):
    """Allow only the spec's user flags; resource and approval overrides stay closed."""
    policy = spec["arguments"]
    profile = spec["profile"]
    result = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--":
            return result + args[index:]
        if not arg.startswith("-") or arg in policy["bool"]:
            result.append(arg)
        elif arg in policy["value"]:
            index += 1
            if index == len(args):
                raise ValueError(f"Missing value for {arg}")
            value = args[index]
            if arg == "--mode" and value not in policy["modes"]:
                raise ValueError(f"{profile} supports interactive/text/JSON mode, not RPC mode")
            if arg == "--session":
                path = Path(value).expanduser()
                if path.is_symlink() or not path.is_file():
                    raise ValueError(f"Select an existing {profile} session file")
                path = path.resolve()
                if not path.is_relative_to(Path(sessions).resolve()):
                    raise ValueError(f"Foreign sessions cannot be opened in the {profile} profile")
                value = str(path)
            result.extend((arg, value))
        else:
            raise ValueError(f"Unsupported {profile} argument: {arg}; use -- before prompt text")
        index += 1
    return result


def load_arguments(spec, sessions):
    """The pinned Pi with ambient discovery suppressed and a private session root."""
    return [spec["pi"], *spec["arguments"]["load"], "--session-dir", str(sessions)]


def pi_arguments(spec, args):
    if spec["discovery"] == "native":
        return [spec["pi"], *args]  # Native discovery, trust, sessions and full argv semantics.
    sessions = Path(spec["sessions"])
    result = [*load_arguments(spec, sessions), "--tools", ",".join(spec["tools"])]
    for extension in spec["extensions"]:
        path = Path(extension)
        if not path.is_absolute() or not path.exists():
            raise ValueError("An immutable base extension is missing")
        result.extend(("--extension", str(path)))
    for instructions in spec["instructions"]:
        result.extend(("--append-system-prompt", str(instructions)))
    for skill in spec["skills"]:
        result.extend(("--skill", str(skill)))
    return result + checked_args(args, sessions, spec)


def private_session_directory(path):
    for item in (path, *path.parents):
        if item.is_symlink():
            raise ValueError("Profile session paths must not contain symlinks")
    for directory in (path.parent, path):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not directory.is_dir() or directory.stat().st_uid != os.getuid():
            raise ValueError("Profile sessions must belong to the caller")
        os.chmod(directory, 0o700)


def state_home(environment):
    home = Path(environment["HOME"])
    state = Path(environment.get("XDG_STATE_HOME") or home / ".local/state")
    if not home.is_absolute() or not state.is_absolute():
        raise ValueError("HOME and XDG_STATE_HOME must be absolute")
    return home, state


def resolve(spec, environment):
    """Anchor the spec's caller-relative agent and session paths."""
    home, state = state_home(environment)
    result = dict(spec, agentDir=str(home / spec["agentDir"]))
    if "sessions" in spec:
        result["sessions"] = str(state / spec["sessions"])
    return result


def child_policy(spec, agent, state):
    """Saved by interactive subagents and replayed on resume; see profile-policy.ts."""
    child = spec["child"]
    return {
        "profile": spec["profile"],
        "pi": spec["pi"],
        "agentDir": str(agent),
        "sessions": str(Path(state) / child["sessions"]),
        "instructions": child["instructions"],
        "skills": child["skills"],
        "extensions": child["extensions"],
        "tools": child["tools"],
        "extensionTools": child["extensionTools"],
        "flags": child["flags"],
        "scrubEnv": child["scrubEnv"],
    }


def root_identity(spec, agent, state):
    """Environment every explicit-load root exports to its extensions and children."""
    return {
        "PI_CODING_AGENT_DIR": str(agent),
        "PI_PROFILE": spec["profile"],
        "PI_BASE_CHILD_POLICY": json.dumps(child_policy(spec, agent, state)),
    }


def profile_environment(spec, environment):
    result = dict(environment)
    policy = spec["environment"]
    previous = result.get("PI_PROFILE")
    _, state = state_home(result)
    inherited_sessions = result.get("PI_CODING_AGENT_SESSION_DIR")
    domain_sessions = inherited_sessions and any(
        Path(inherited_sessions).is_relative_to(state / name) for name in policy["domainStates"]
    )
    explicit_previous = previous in policy["explicitProfiles"]
    if explicit_previous or domain_sessions:
        result.pop("PI_CODING_AGENT_SESSION_DIR", None)
        result.pop("PI_OFFLINE", None)
    # Domain helper identity must not survive a transition to coding/base/personal.
    for key in list(result):
        if key.startswith(tuple(policy["scrubPrefixes"])):
            del result[key]
    agent = spec["agentDir"]
    result.pop("PI_BASE_CHILD_POLICY", None)
    if spec["discovery"] == "native":
        if not (
            explicit_previous
            or domain_sessions
            or any(key in environment for key in policy["domainConfig"])
        ):
            # Preserve deliberate native coding/role-profile overrides, including test fixtures.
            agent = environment.get("PI_CODING_AGENT_DIR") or agent
        result["PI_CODING_AGENT_DIR"] = agent
        result["PI_PROFILE"] = spec["profile"]
        return result
    result.update(root_identity(spec, agent, state))
    return result


def subcommand(spec, args, tokens, handlers=None):
    """Run a declared profile subcommand; return False for an ordinary Pi launch."""
    if spec["discovery"] == "native" or not args:
        return False
    if args[0] in ("help", "--help", "-h"):
        print("\n".join(spec["help"]))
        return True
    entry = spec["subcommands"].get(args[0])
    if entry is None:
        return False
    if "handler" in entry:
        (handlers or {})[entry["handler"]](args)
        return True
    command = [part.format(**tokens) for part in entry["exec"]]
    command.extend(args if entry.get("keepName") else args[1:])
    os.execv(command[0], command)
    return True  # Reached only when exec is replaced in tests.


def main():
    spec_path = sys.argv[1]
    spec = resolve(json.loads(Path(spec_path).read_text()), os.environ)
    args = sys.argv[2:]
    _, state = state_home(os.environ)
    if subcommand(spec, args, {"spec": spec_path, "state": state / spec["profile"]}):
        return
    if spec["discovery"] != "native":
        os.umask(0o077)
        private_session_directory(Path(spec["sessions"]))
    # Identical lexical paths also mean identical native auth/settings lock paths.
    environment = profile_environment(spec, os.environ)
    command = pi_arguments(spec, args)
    os.execve(command[0], command, environment)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        print(f"Pi profile: {error}", file=sys.stderr)
        sys.exit(1)
