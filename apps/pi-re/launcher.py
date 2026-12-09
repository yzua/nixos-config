#!/usr/bin/env python3
"""Launch the reviewed RE profile or its explicitly selected lab operations.

RE keeps its own entry point: workers, the REA MCP transport and lab helpers
re-enter this file under PI_RE_CONFIG, and RE children need private-session and
loadout checks. Argument policy, session roots, child policy and subcommand
dispatch come from the shared base launcher and the generated profile spec.
"""

import contextlib
import importlib.util
import json
import os
import re
import stat
import sys
from pathlib import Path

from initialize import initialize, read_object, reject_symlinks


def _base_launcher():
    # Same relative layout in the source tree and the pi-re-resources output.
    path = Path(__file__).resolve().parents[1] / "pi-base/launcher.py"
    spec = importlib.util.spec_from_file_location("pi_base_launcher", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


base = _base_launcher()


def paths(environment=None):
    environment = os.environ if environment is None else environment
    home = Path(environment["HOME"])
    data = Path(environment.get("XDG_DATA_HOME") or home / ".local/share") / "pi-re"
    state = Path(environment.get("XDG_STATE_HOME") or home / ".local/state") / "pi-re"
    if not data.is_absolute() or not state.is_absolute():
        raise ValueError("XDG RE paths must be absolute")
    return {
        "agent": home / ".pi/agent",
        "legacy_agent": data / "agent",
        "state": state,
        "sessions": state / "sessions",
    }


def child_sessions(locations, environment=None):
    environment = os.environ if environment is None else environment
    override = environment.get("PI_RE_CHILD_SESSION_DIR")
    if not override:
        return
    if environment.get("PI_RE_CHILD") != "1":
        raise ValueError("Child session override is restricted to RE children")
    directory = Path(override)
    root = locations["state"] / "subagents" / "jobs"
    if (
        not directory.is_absolute()
        or ".." in directory.parts
        or directory.name != "sessions"
        or directory.parent.parent != root
        or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", directory.parent.name)
    ):
        raise ValueError("Invalid private RE child session location")
    for component in (*reversed(directory.parents), directory):
        if component.is_symlink():
            raise ValueError("Child session path must not contain symlinks")
        if component == locations["state"] or component.is_relative_to(locations["state"]):
            info = component.stat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError("Child session directories must be private and caller-owned")
    locations["sessions"] = directory


def pi_arguments(config, locations, args):
    spec = config["spec"]
    child = os.environ.get("PI_RE_CHILD") == "1"
    tools = list(spec["workerTools"])
    result = base.load_arguments(spec, locations["sessions"])
    for instructions in spec["instructions"]:
        result.extend(("--append-system-prompt", str(instructions)))
    for skill in map(Path, spec["skills"]):
        if not (skill / "SKILL.md").is_file():
            raise ValueError(f"Reviewed skill is missing: {skill.name}")
        result.extend(("--skill", str(skill)))
    for templates in spec["promptTemplates"]:
        result.extend(("--prompt-template", str(templates)))
    if not child:
        for skill in map(Path, spec["rootSkills"]):
            if not skill.is_absolute() or not (skill / "SKILL.md").is_file():
                raise ValueError("An immutable base skill is missing")
            result.extend(("--skill", str(skill)))
        tools = list(spec["tools"])
        # Base owns the common catalog. Restricted workers retain their exact loadouts.
        for extension in map(Path, spec["extensions"]):
            if not extension.is_absolute() or not extension.is_file():
                raise ValueError(f"Reviewed root extension is missing: {extension}")
            result.extend(("--extension", str(extension)))
    if not child and config.get("reaSkill"):
        skill = Path(config["reaSkill"])
        if not skill.is_absolute() or not (skill / "SKILL.md").is_file():
            raise ValueError("Pinned upstream REA skill is missing")
        result.extend(("--skill", str(skill)))
        # Explicit built-ins override discovery suppression and old profile defaults.
        extension = Path(config["resources"]) / "rea-mcp.mjs"
        if not extension.is_file():
            raise ValueError("Managed REA MCP extension is missing")
        result.extend(
            (
                "--extension",
                "builtin:codemode",
                "--extension",
                str(extension),
            )
        )
        tools.append("codemode")
    # Shared coding preferences cannot widen or remove the reviewed root/worker toolset.
    result.extend(("--tools", ",".join(tools)))
    return result + base.checked_args(args, locations["sessions"], spec)


def validate_rea_mcp(config, locations):
    """Preserve foreign configuration; only our session registration may connect."""
    if os.environ.get("PI_RE_CHILD") == "1" or not config.get("reaSkill"):
        return
    path = locations["legacy_agent"] / "mcp.json"
    reject_symlinks(path)
    if path.exists():
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise ValueError("RE MCP configuration must be a caller-owned single-link regular file")
        current = read_object(path)
        if current.get("mcpServers") or set(current) - {"mcpServers", "autoEnableCodemode"}:
            raise ValueError(
                "Foreign RE MCP configuration: preserve it outside the managed profile"
            )


def doctor(config, locations, as_json):
    capabilities = []
    for item in config["capabilities"]:
        tools = item.get("tools", {})
        artifacts = item.get("artifacts", {})
        installed = (
            bool(tools)
            and all(os.access(path, os.X_OK) for path in tools.values())
            and all(Path(path).is_file() for path in artifacts.values())
        )
        capabilities.append(
            {
                "id": item["id"],
                "skill": item["skill"],
                "versions": item.get("versions", {}),
                "availability": "installed-unqualified" if installed else "unavailable",
                "enabled": installed,
                "qualified": False,
                "compatibility": "pending-agent-trials" if installed else "unavailable",
            }
        )
    result = {
        "status": "ok",
        "executionMode": "host-not-sandbox",
        "profileInitialized": (locations["state"] / "shared-config-v1.json").is_file(),
        "rootRequired": True,
        "runtimeQualification": "pending agent trials; android status is process-only",
        "capabilities": capabilities,
    }
    if as_json:
        print(json.dumps(result, indent=2))
    else:
        print("pi-re: host mode (not a sandbox); rooted Android is mandatory for Frida.")
        print("Profile initialized:", result["profileInitialized"])
        for item in capabilities:
            print(f"  {item['id']}: {item['availability']} — skill {item['skill']}")
        print("Device/agent ability qualification is separate; doctor performs no live probes.")


def main():
    os.umask(0o077)  # Native transcripts and new private research/browser artifacts.
    config = json.loads(Path(os.environ["PI_RE_CONFIG"]).read_text())
    spec = config["spec"]
    locations = paths()
    agent = Path(os.environ["HOME"]) / spec["agentDir"]
    child_sessions(locations)
    args = sys.argv[1:]

    def run_doctor(args):
        if args[1:] not in ([], ["--json"]):
            raise ValueError("doctor accepts only --json; it never installs or probes devices")
        doctor(config, locations, "--json" in args)

    def run_init(args):
        if len(args) != 1:
            raise ValueError("init takes no arguments")
        initialize(locations["legacy_agent"], locations["state"], agent)

    def run_rea(args):
        from rea import command as rea_command

        command, environment = rea_command(config, locations, args[1:], mcp=args[0] == "rea-mcp")
        os.execve(command[0], command, environment)

    if base.subcommand(
        spec,
        args,
        {"spec": os.environ["PI_RE_CONFIG"], "state": locations["state"]},
        {"doctor": run_doctor, "init": run_init, "rea": run_rea},
    ):
        return
    # Validate user flags and all resources before initializing or starting a provider.
    command = pi_arguments(config, locations, args)
    if agent != locations["agent"]:
        raise ValueError("The shared agent directory must match the caller's canonical Pi path")
    # The legacy-profile migration runs once; later launches skip it and its lock.
    if not (locations["state"] / "shared-config-v1.json").is_file():
        with contextlib.redirect_stdout(sys.stderr):
            initialize(locations["legacy_agent"], locations["state"], locations["agent"])
    validate_rea_mcp(config, locations)
    locations["sessions"].mkdir(parents=True, exist_ok=True, mode=0o700)
    if locations["sessions"].is_symlink():
        raise ValueError("RE sessions must not be a symlink")
    os.environ.update(base.root_identity(spec, locations["agent"], locations["state"].parent))
    os.environ["PI_CODING_AGENT_SESSION_DIR"] = str(locations["sessions"])
    os.environ["PI_OFFLINE"] = "1"
    os.execv(spec["pi"], command)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError) as error:
        print(f"pi-re: {error}", file=sys.stderr)
        sys.exit(1)
