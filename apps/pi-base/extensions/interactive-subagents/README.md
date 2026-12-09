# pi-interactive-subagents

Async subagents for [pi](https://github.com/badlogic/pi-mono), running in native Herdr tabs or tmux panes. Spawn a sub-agent, keep working in the main session, and get the result steered back when it finishes. Fully non-blocking.

**Herdr + tmux fork.** Inside Herdr, each subagent gets its own named background
tab in the caller's workspace, keeping the parent full-size. Native Herdr takes
priority over any inherited outer tmux environment. Outside Herdr, the tmux behavior below is unchanged. See [Acknowledgements](#acknowledgements) for the upstream project, which also supports cmux, zellij, and WezTerm.

## How it works

`subagent()` returns immediately. The sub-agent runs in its own native Herdr tab, or a tmux right split off the parent Pi pane. Creation never steals keyboard focus. A live widget above the input tracks every running sub-agent, and when one finishes, its result is steered into the main session as a notification that triggers a new turn.

```text
╭─ Subagents ──────────────────────────── 2 running ─╮
│ 00:23  scout      active · bash 7m                 │
│ 00:45  scout-2    waiting 2m                       │
╰────────────────────────────────────────────────────╯
```

Spawn several in parallel — they run concurrently and steer results back independently as each finishes.

Outside Herdr, tmux panes are kept evenly sized: the extension re-applies an `even-horizontal` layout after every spawn and exit (debounced). The layout is a single constant, `SUBAGENT_TMUX_LAYOUT` in `pi-extension/subagents/tmux.ts` — change it to any named tmux layout (`main-vertical`, `tiled`, …).

If your shell startup is slow and launch commands get dropped before the prompt is ready, raise the delay:

```bash
export PI_SUBAGENT_SHELL_READY_DELAY_MS=2500   # default: 500
```

## Tools

| Tool | Description |
| --- | --- |
| `subagent` | Spawn a sub-agent in a dedicated Herdr or tmux pane (async) |
| `subagent_message` | Message a sub-agent by name — steers it if running, resumes its session if finished |
| `subagents_list` | List available agent definitions |
| `ask_question` | *(sub-agent sessions only)* Ask the orchestrator a question and wait for the reply |

There is also a `/subagent <agent> <task>` command for spawning directly.

### Spawning

```typescript
subagent({ agent: "scout", task: "Analyze the auth module" });
subagent({ agent: "worker", name: "dark-mode", task: "Implement the dark mode toggle" });
```

| Parameter | Type | Default | Description |
| --------- | ---- | ------- | ----------- |
| `agent` | string | required | Which agent to spawn (must be known and permitted) |
| `task` | string | required | Task prompt |
| `name` | string | agent name | Display name for the pane and widget. Must be unique — duplicates are auto-suffixed (`scout`, `scout-2`, …) |
| `model` | string | agent's model, else parent's live model | Exact available model override within the parent's provider family; explicit choices respect an intersecting enabled-model scope |
| `thinking` | string | agent's thinking | Override reasoning independently: off, minimal, low, medium, high, xhigh, max |
| `cwd` | string | agent's `cwd` | Working directory (see [Role folders](#role-folders)) |

### Messaging

`subagent_message` is addressed **by name only**. Names are unique per session and persist after a sub-agent finishes, so the same name works either way:

```typescript
subagent_message({ name: "scout", message: "Also check the auth middleware" });
```

- **Running** — the message is typed into the live pane (newlines flattened) and picked up at the next turn boundary. The call returns immediately; the eventual completion still arrives as a steer message.
- **Finished** — the session is resumed with the message as the follow-up task, like a fresh spawn: fire-and-forget, always autonomous, result steered back later. The resumed run reclaims its original name.

Every spawn records name → session file in `artifacts/<sessionId>/subagent-registry.json`, so names stay addressable across pi restarts. A nested sub-agent that spawns children gets its own registry keyed by its own session id. Resume is refused with a clear error (listing known names) if the name isn't registered, the session file is gone, or the session predates sandboxed resume.

**Resume replays saved restrictions.** `<session>.loadout.json` saves the tool
allowlist, model, thinking level, system-prompt identity/mode (when used), spawn
whitelist, cwd and configuration directory. Explicit-load domain children also
save their origin extension/instruction/skill paths. Coding children resolve
backing tool extensions again on resume; the sidecar does not freeze their
implementations. Resume preserves the saved restrictions rather than relaunching
unrestricted.

### ask_question

A sub-agent can ask its orchestrator a single freeform question when requirements are ambiguous or a decision materially affects the work. The session **stays open** (parked as `waiting`) instead of exiting; the parent is notified with the sub-agent's name, replies via `subagent_message({ name, message })`, and the reply arrives as the sub-agent's next turn. Parallel questions are supported — each waiting sub-agent has its own name.

If the reply arrives while the sub-agent is still mid-turn, it is absorbed into the current turn — either way the question is marked answered and the session exits normally when the work is done. If the parent never replies, the pane stays open until a human closes it. Only available inside sub-agent sessions.

## Bundled agents

| Agent | Model | Tools | Role |
| ----- | ----- | ----- | ---- |
| **scout** | `openrouter/z-ai/glm-5.3` | `read`, `grep`, `find`, `ls` | Fast read-only codebase recon |
| **researcher** | `openrouter/z-ai/glm-5.3` | `web_search`, `web_fetch`, `safe_bash` | Web research, synthesized into a sourced brief |
| **worker** | `openrouter/z-ai/glm-5.3` | `read`, `write`, `edit`, `bash`, `web_search`, `web_fetch` + spawning | General implementer; may spawn `scout` and `researcher` |

All three are autonomous (`auto-exit: true`) and carry their identity in the system prompt (`system-prompt: append`).

In this repository, Home Manager links `pi-base/agents/` as the global `~/.pi/agent/agents`, which overrides these fallbacks: those roles set no model (they inherit the parent's), scout also has `bash`, and a `reviewer` role is added. Explicit-load Base/Home/RE roots ignore project `.pi/agents/`.

## Custom agents

Place a `.md` file in `.pi/agents/` (project) or `~/.pi/agent/agents/` (global). Discovery priority: **project > global > package-bundled** — a project-local file overrides a bundled agent with the same name.

```markdown
---
name: my-agent
description: Does something specific
model: openrouter/z-ai/glm-5.3
thinking: medium
tools: read, edit, write, safe_bash, web_search
session-mode: lineage-only
auto-exit: true
---

You are a specialized agent that does X...
```

### Frontmatter reference

| Field | Type | Description |
| ----- | ---- | ----------- |
| `name` | string | Agent name (used in `agent: "my-agent"`) |
| `description` | string | Shown in `subagents_list` |
| `model` | string | Default model |
| `thinking` | string | `off`, `minimal`, `low`, `medium`, `high`, `xhigh`, or `max`; native Pi clamps unsupported levels |
| `tools` | string | Pi tool allowlist, augmented by control/delegation tools as described below. Built-ins: `read`, `write`, `edit`, `bash`, `grep`, `find`, `ls`. Extension-backed tools require a registered backing extension, for example `web_search`, `web_fetch`, `safe_bash` |
| `subagent_agents` | string | Comma-separated permitted spawn targets. A nonempty list grants `subagent`, `subagent_message`, and `subagents_list`. For restricted Pi roles, omission grants no delegation tools; it does not restrict native unrestricted or Claude launches |
| `skills` | string | Comma-separated skill names to auto-load |
| `session-mode` | string | `standalone` (default), `lineage-only`, or `fork` — see below |
| `system-prompt` | string | `append` or `replace`: pass the body as the child's `--append-system-prompt` / `--system-prompt`. Omit and the body is prepended to the task prompt instead |
| `auto-exit` | boolean | Auto-shutdown when the agent finishes (see below) |
| `interactive` | boolean | Whether stall/recovery transitions wake the parent (see below) |
| `cwd` | string | Default working directory |
| `disable-model-invocation` | boolean | Hide from `subagents_list`; still spawnable by explicit name |
| `cli` | string | `claude` runs the agent via the Claude Code CLI instead of pi |

### session-mode

- `standalone` — fresh session, no lineage link to the caller (default)
- `lineage-only` — fresh session with `parentSession` linkage for discovery/fork UX, but no copied turns
- `fork` — child session seeded with the caller's conversation context

### auto-exit

With `auto-exit: true`, the session shuts down at `agent_settled`, after automatic retries and queued continuations, unless a question or child remains pending. The agent writes its final message and stops (there is no "done" tool). The last assistant message becomes the summary returned to the parent. Recommended for all autonomous agents.

Notes:

- **Manual input does not strand an auto-exit sub-agent.** If a human types into the pane, the session still closes once that turn completes normally — only an escape/abort leaves it open.
- **Auto-exit is suppressed while work is in flight:** the session parks as `waiting` instead of exiting when an `ask_question` is still unanswered, or when the agent's own child sub-agents are still running (a worker can stop after dispatching children and stays open until the last result returns).

### interactive

Controls whether `stalled`/`recovered` status transitions send a steer message to the parent session. Defaults to the inverse of `auto-exit`: autonomous agents get stall pings; user-driven agents stay quiet (the user is already working in that pane — the widget still updates). Set explicitly to override.

## Tool access control

Pi roles with an explicit tool list receive `--no-extensions` and `--tools`,
including the `ask_question` control tool and any explicit delegation grant.
Restricted coding children also load the transport shim; explicit-load domain
children replay their pinned extension policy. Omitting both tools and delegation
grants preserves native unrestricted coding behavior, while domain children receive
the common default loadout. Saved Pi restrictions survive resume. These are not
OS sandboxes. Claude roles use a separate launcher without Pi tool restrictions;
a known session provider family or an explicit-load domain policy rejects them.

Model families are provider-local. Role-specific agent directories do not bypass that policy;
steering/resuming an out-of-family durable handle is refused.

Spawns must name a known agent at every depth. Restricted Pi children with a
`subagent_agents` grant may spawn only its pinned targets, enforced through
`PI_SUBAGENT_ALLOWED`. There is no agentless spawn route.

Extensions can register additional tools for sub-agents at runtime via `registerToolExtension(name, path)` on the `__pi_interactive_subagents` process global.

## Role folders

`cwd` changes the child's working directory. Coding roles can use local context,
skills and an existing role-specific `.pi/agent`, but explicit tool restrictions
still disable general extension discovery. Base/Home/RE workers retain their
pinned origin instructions, skills, configuration and extension policy instead of
importing cwd-local resources:

```text
project/
└── agents/
    ├── game-designer/   ← CLAUDE.md, .pi/…
    └── sre/             ← CLAUDE.md, .pi/…
```

```typescript
subagent({ agent: "worker", cwd: "agents/sre", task: "Review the deployment pipeline" });
```

Set a per-agent default with `cwd:` in frontmatter.

## Status widget & configuration

The widget tracks each sub-agent from a runtime activity snapshot written by the child: `starting`, `active` (turn/provider/tool work), `waiting` (open for input or another stage), `stalled` (no valid snapshot for too long), or `running` (fallback). Sub-agent sessions also show their own tools widget — toggle it with `Ctrl+Alt+O`. Completion messages expand with `Ctrl+O`.

For a mutable, directly loaded checkout, copy `config.json.example` to
`config.json` beside it (the latter is Git-ignored). This repository's managed
installation is immutable and falls back to the tracked `config.json.example`.
To change the managed display, edit that source file, run `just check` and
`just home-preview`, review and apply with `just home-switch`, then `/reload` in Pi:

```json
{
  "status": { "enabled": true }
}
```

## Requirements

- [Pi](https://github.com/badlogic/pi-mono)
- A running Herdr session with its CLI available, or a running
  [tmux](https://github.com/tmux/tmux) session with tmux available

For the tmux alternative:

```bash
tmux new -A -s pi 'pi'
```

## Acknowledgements

Forked from [HazAT/pi-interactive-subagents](https://github.com/HazAT/pi-interactive-subagents), which originated the subagent architecture, the multi-multiplexer surface layer, and the status widget; its supervision features were inspired by [RepoPrompt](https://repoprompt.com/).

## License

MIT
