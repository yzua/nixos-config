"""Lazy resources and caller isolation for ordinary offline Pi regressions."""

import json
import os
import re
import shutil
from pathlib import Path


def pdf_fixture(padding=0):
    """Synthetic PDF shared by ordinary and RE profile loader fixtures."""
    content = b"BT /F1 16 Tf 72 720 Td (PI_PDF_MARKER: PDF extraction works.) Tj ET"
    content += b" " * padding
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
    ]
    result = b"%PDF-1.4\n"
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(result))
        result += str(index).encode() + b" 0 obj\n" + obj + b"\nendobj\n"
    xref = len(result)
    result += b"xref\n0 6\n0000000000 65535 f \n"
    result += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    result += f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return result


def _direct_pi_behind_wrapper(executable: Path) -> str | None:
    """Resolve the pinned binary behind a managed resume-dispatch wrapper.

    The compatibility `pi` command dispatches through launcher scripts that
    normalize the environment for cross-profile safety. Direct-binary suites
    simulate explicit-load profiles themselves, so they need the real binary.
    """
    try:
        if executable.read_bytes()[:1] != b"#":
            return None  # Already the direct binary.
    except OSError:
        return None
    # The compatibility command may chain launcher scripts before the runtime
    # description appears; follow that chain for a bounded number of hops.
    scripts = [executable]
    try:
        scripts.append(Path(executable.resolve()))
        for _hop in range(3):
            text = "\n".join(path.read_text(errors="replace")[:4000] for path in scripts)
            match = re.search(r"(\S+-pi-coding-(?:runtime|spec)\.json)", text)
            if match:
                config = json.loads(Path(match.group(1)).read_text())
                candidate = Path(config["pi"])
                if candidate.is_file() and os.access(candidate, os.X_OK):
                    return str(candidate)
            launch = re.search(r"(\S+-pi-coding-launch)\b", text)
            if not launch:
                break
            scripts.append(Path(launch.group(1)))
    except (OSError, ValueError, KeyError):
        pass
    return None


def require_pi() -> str:
    """Resolve the caller's Pi executable before changing fixture cwd or identity."""
    override = os.environ.get("PI_BIN")
    if override:
        executable = Path(override).absolute()
        if not executable.is_file() or not os.access(executable, os.X_OK):
            raise SystemExit(f"PI_BIN is not executable: {override}")
        return str(executable)
    executable = shutil.which("pi")
    if not executable:
        raise SystemExit(
            "Pi is required for loader regressions; install the managed profile or set PI_BIN."
        )
    resolved = Path(executable).absolute()
    return _direct_pi_behind_wrapper(resolved) or str(resolved)


def require_web_fetch_dependencies() -> Path:
    """Find managed dependencies, not source code, in the caller's installation."""
    override = os.environ.get("PI_WEB_FETCH_DIR")
    directory = (
        Path(override) if override is not None else Path.home() / ".pi/agent/extensions/web-fetch"
    )
    if not (directory / "node_modules").is_dir():
        raise SystemExit(
            "Managed web-fetch dependencies are required; set PI_WEB_FETCH_DIR to test another installation."
        )
    return directory.absolute()


BUILTIN_TOOLS = ["read", "bash", "edit", "write"]
WEB_TOOLS = ["ask_user_question", "web_search", "web_fetch"]
SPAWNING_TOOLS = ["subagent", "subagent_message", "subagents_list"]
RE_SKILLS = [
    "re-intake",
    "android-static",
    "android-runtime",
    "web-protocol",
    "native-analysis",
    "finding-validation",
    "adapter-build",
    "re-browser",
    "re-device",
    "rea-analysis",
]
_LOAD_FLAGS = [
    "--no-approve",
    "--no-context-files",
    "--no-skills",
    "--no-extensions",
    "--no-prompt-templates",
    "--no-themes",
    "--offline",
    "--no-mcp",
]
_ENVIRONMENT = {
    "scrubPrefixes": ["PI_RE_"],
    "explicitProfiles": ["pi-re", "pi-home", "pi-base"],
    "domainStates": ["pi-re"],
    "domainConfig": ["PI_RE_CONFIG"],
}


def profile_spec(
    profile,
    *,
    pi="/pinned/pi",
    agent_dir=".pi/agent",
    sessions=None,
    extensions=(),
    instructions=(),
    skills=(),
    child=None,
    **extra,
):
    """Fixture copy of profile-spec.nix output; launchers read only this shape."""
    if profile == "pi-coding":
        return {
            "profile": profile,
            "pi": pi,
            "discovery": "native",
            "agentDir": agent_dir,
            "environment": _ENVIRONMENT,
        }
    load = [flag for flag in _LOAD_FLAGS if profile != "pi-re" or flag != "--no-mcp"]
    return {
        "profile": profile,
        "pi": pi,
        "discovery": "explicit",
        "agentDir": agent_dir,
        "sessions": sessions or f"{profile}/sessions",
        "arguments": {
            "load": load,
            "value": ["--model", "--provider", "--thinking", "--mode", "--session"],
            "bool": ["--print", "-p", "--continue", "-c", "--resume", "-r", "--verbose"],
            "modes": ["text", "json"],
        },
        "tools": BUILTIN_TOOLS + WEB_TOOLS + SPAWNING_TOOLS,
        "extensions": list(extensions),
        "instructions": list(instructions),
        "skills": list(skills),
        "environment": _ENVIRONMENT,
        "child": {
            "sessions": f"{profile}/interactive-subagents/sessions",
            "instructions": list(instructions),
            "skills": list(skills),
            "extensions": list(extensions),
            "tools": BUILTIN_TOOLS
            + ["grep", "find", "ls"]
            + WEB_TOOLS
            + SPAWNING_TOOLS
            + ["ask_question"],
            "extensionTools": WEB_TOOLS + SPAWNING_TOOLS,
            "flags": [f for f in _LOAD_FLAGS if f not in ("--no-approve", "--no-extensions")],
            "scrubEnv": [
                "PI_RE_CONFIG",
                "PI_RE_CHILD",
                "PI_RE_CHILD_SESSION_DIR",
                "PI_RE_RESEARCH",
                "PI_RE_RESEARCH_ROOT",
            ],
            **(child or {}),
        },
        "subcommands": {},
        "help": [f"{profile} [prompt]"],
        **extra,
    }


def re_spec(
    resources, common_extensions, *, pi="/pinned/pi", common_skills=(), agent_dir=".pi/agent"
):
    """Fixture copy of pi-re/default.nix's spec for a resource directory."""
    resources = Path(resources)
    skills = [str(resources / "skills" / name) for name in RE_SKILLS]
    return profile_spec(
        "pi-re",
        pi=pi,
        agent_dir=agent_dir,
        extensions=[
            str(resources / "flash-subagent.ts"),
            str(resources / "research-subagent.ts"),
            *map(str, common_extensions),
        ],
        instructions=[str(resources / "contract.md")],
        skills=skills,
        child={
            "skills": [*map(str, common_skills), *skills],
            "extensions": list(map(str, common_extensions)),
        },
        tools=BUILTIN_TOOLS
        + WEB_TOOLS
        + ["re_subagent", "research_subagent", "research_subagent_message"]
        + SPAWNING_TOOLS,
        workerTools=BUILTIN_TOOLS,
        rootSkills=list(map(str, common_skills)),
        promptTemplates=[str(resources / "prompts")],
    )


def with_re_spec(config):
    """Move an RE runtime fixture's loadout fields into its generated-spec shape."""
    config = dict(config)
    config["spec"] = re_spec(
        config["resources"],
        config.pop("commonExtensions"),
        pi=config["pi"],
        common_skills=config.pop("commonSkills", ()),
        agent_dir=config.pop("agentDir", ".pi/agent"),
    )
    return config


def isolated_environment() -> dict[str, str]:
    """Copy the caller environment without live multiplexer or child identity.

    Suites must add their private fixture identity after isolation, and retain
    ownership of any fixture-specific exclusions (such as agent directories).
    Resource overrides, PATH and unrelated configuration are intentionally kept.
    """
    return {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("HERDR_", "PI_SUBAGENT")) and key not in {"TMUX", "TMUX_PANE"}
    }


if __name__ == "__main__":
    # The aggregate runner shares exactly the same prerequisites as direct suites.
    require_pi()
    require_web_fetch_dependencies()
