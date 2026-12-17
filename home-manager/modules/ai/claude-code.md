# Claude Code

## First session

1. Review `just home-preview`, then apply with `just home-switch`.
2. In a repository you trust, run `claude`. Follow Claude's sign-in prompt with
   the account you want to use. This setup does not import Pi or Codex logins,
   provider endpoints, or model defaults.
3. Run `/memory` to check loaded instructions and `/skills` to browse the skills
   you already have. Try `/karpathy-guidelines` for a coding task.

Use `claude --permission-mode plan` for a read-first session. The starter
settings show a clear-context option at plan approval; choose it only when the
plan captures everything the implementation will need. Use `claude -c` to pick
up the latest conversation in the current project, or `claude -r` to pick one.
See the [CLI reference][cli] and [plan approval guide][plan].

## Resume after shutdown with Herdr

Start `claude` in a Herdr pane. For a conversation started before the hook was
installed, run `claude -r` in its project directory inside Herdr and select it
once. Leave Claude open in the pane when shutting down. After boot, reopen the
same Herdr session (`hd` for the default, or `herdr --session <name>` for a named
session). Herdr uses the saved conversation ID to run `claude --resume <id>`.

Both Home Manager profiles install Herdr's bundled `SessionStart` hook into
Claude's writable settings. Check it with `herdr integration status` and look
for `claude: current`. If a pane comes back as a shell, `claude -r` lets you
select a conversation from Claude's local history. See [Herdr session restore][restore].

## GLM profile (`claude-glm`)

`claude-glm` starts Claude Code on the Z.ai GLM Coding Plan
(`claude-code-glm.nix`). It sets `CLAUDE_CONFIG_DIR=~/.claude-glm`, so its
settings, login state, history and plugins stay apart from `~/.claude`; plain
`claude` is unchanged. It shares the same `CLAUDE.md`, the installer-owned
skills (a link to `~/.claude/skills`), the status line, and the done-check and
notification hooks, seeded once into `~/.claude-glm/settings.json`.

- Key: read at launch from Pi's `~/.pi/agent/auth.json` (`.zai.key`), so one
  key serves both and nothing enters Git or the Nix store. Replace it there.
- Models: the plan serves only GLM-5.4, GLM-5.3 and GLM-5.3-Flash
  ([FAQ, error 1113][zai-faq]). `opus` and `sonnet` map to `glm-5.4`, `haiku`
  (background tasks) to `glm-5.3-flash`; sessions start on `opus`. Pick
  `glm-5.3` with `/model glm-5.3`.
- Context: 1M (`CLAUDE_CODE_MAX_CONTEXT_TOKENS`, auto-compact at 1M) instead of
  Z.ai's `[1m]` model suffix, which Claude Code documents stripping only for
  cloud providers. Lower `/autocompact` to spend fewer credits per turn.
- Not available: Herdr restore (Herdr resumes with plain `claude`), Anthropic's
  server-side web search, Remote Control, and the 5h/7d status-line usage.
  Z.ai's own web-search and reader MCP servers are not configured. If requests
  fail with `Extra inputs are not permitted`, launch with
  `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1`.
- Anthropic does not support non-Claude models behind a gateway
  ([LLM gateway][gateway]), and Z.ai limits the plan to its supported tools,
  which include Claude Code ([Claude Code setup][zai-claude]).

## What Nix owns

- Both Home Manager profiles use the existing [`llm-agents.nix` package][package].
  Its wrapper disables the CLI's background self-updater. Update through the
  existing flake pin and Home Manager, not `claude update`.
- `~/.claude/CLAUDE.md` uses the same [working preferences](agent-instructions.md)
  as Codex. The pinned Claude Code supports native `AGENTS.md` discovery when no
  project `CLAUDE.md` or `CLAUDE.local.md` takes precedence. If a project uses
  both, use an `@AGENTS.md` import or choose **Project instructions** in `/config`.
  See Anthropic's [instruction discovery rules][memory].
- [Shared skills](skills.md) remain installer-owned. Claude Code reads the
  existing symlinked skill directories in `~/.claude/skills`; there is no second
  skill bundle to maintain. See [skill locations][skills].
- Home Manager seeds `~/.claude/settings.json` only if absent, with the status
  line, the clear-context option at plan approval, and empty commit and PR
  attribution (`attribution.commit`, `attribution.pr`). Changes from `/config` remain writable and
  survive activation. The managed status line
  shows the model, context usage, and 5-hour and 7-day usage when reported by
  Claude. It formats Claude's local JSON input without calling an API. If you
  already have user settings, you can opt in by adding the following field to
  them, without replacing the rest of the file. See [settings precedence][settings]
  and the [status-line input reference][statusline].

```json
{
  "statusLine": {
    "type": "command",
    "command": "\"$HOME/.claude/statusline\""
  }
}
```

- Every activation merges one `Stop` hook (`agent-done-check claude`) and one
  `Notification` hook (`agent-notify claude`, for permission and idle prompts)
  into the writable settings, replacing only its own earlier entry. The Stop hook
  asks for a `State:` line when a turn leaves uncommitted or unpushed Git work;
  it never commits or pushes. See `done-check/default.nix`.

Authentication, session history, model selection, permissions and local
preferences remain with Claude. The setup adds no permission grants, MCP
servers, or plugins. Pi settings do not change. The same done-check module also
adds a Stop hook to `~/.codex/hooks.json` and, if `~/.codex/config.toml` exists
without a `notify` line, sets Codex's `notify` program to `agent-notify codex`.

[restore]: https://herdr.dev/tui/docs/session-state/#native-agent-session-restore
[package]: https://github.com/numtide/llm-agents.nix/blob/08b7e31f36a9e1edbbe03075e53bf384193cb41d/packages/claude-code/package.nix
[cli]: https://code.claude.com/docs/en/cli-reference
[plan]: https://code.claude.com/docs/en/permission-modes#review-and-approve-a-plan
[memory]: https://code.claude.com/docs/en/memory#agents-md
[skills]: https://code.claude.com/docs/en/skills#choose-where-skills-load
[settings]: https://code.claude.com/docs/en/settings#settings-precedence
[statusline]: https://code.claude.com/docs/en/statusline#available-data
[zai-faq]: https://docs.z.ai/devpack/faq
[zai-claude]: https://docs.z.ai/devpack/tool/claude
[gateway]: https://code.claude.com/docs/en/llm-gateway
