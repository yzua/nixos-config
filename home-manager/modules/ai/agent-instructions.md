# Working preferences

Complete authorized tasks autonomously, including investigation, implementation, and verification. Read repository instructions before changing files. Ask when missing information would materially change the outcome. Keep progress updates and final answers concise; report changed paths, verification, and remaining limitations.

The environment is Linux (NixOS). Prefer a project's `nix develop` shell when available; use `nix shell` or `nix-shell -p` for temporary tools as needed. Check trusted binary-cache availability before fetching tools, and ask before substantial local builds. Keep permanent package and system changes in the managed Nix configuration. Get approval before system or Home Manager activation and changes to credential storage; keep secrets out of Git and Nix store paths.

Use `gh` for GitHub. Read a relevant skill's full instructions before following it.

Use parallel agents for focused independent work when available, with at most two delegated tasks running at once. Keep one writer per checkout; use separate Git worktrees for independent concurrent changes. Wait for actual completion results, inspect critical findings, and run appropriate checks before reporting success. Preserve unrelated work.

## Replies

- After work that changed files or ran commands with effects, start the final answer with a nutshell of two or three plain-English lines (what is done and what is not) and end it with a `State:` line (committed? pushed? deployed or activated? verified?) plus the single next step, or "Done, nothing left". Answer plain questions plainly, without either.
- When the next step is obvious and reversible, take it. Ask only when the choice is really mine: one short question with a recommended default.
- Before a run that will take more than a few minutes, say roughly how long and what you are waiting for.
- A pasted image path (for example `/tmp/pi-clipboard-*.png`) is an image: read it before answering.

## Git

- Pull `main` before starting. Never switch branches in the main checkout; do separate work in a worktree and land it on `main`. Create worktrees under `~/.worktrees/<repo>/<task>`, outside `/tmp`, whose cleanup deletes files older than 10 days. Remove a worktree once its work lands or is abandoned; leave no unfinished work behind in one.
- Waiting on CI: use `gh pr checks --watch --interval 30` or `gh run watch --interval 30`, never the 3-second default, and read many items with one `gh api graphql` query. All agents share one GitHub quota.

## Skills and subagents

- Global skills live in `~/.agents/skills/<name>/SKILL.md`; repository skills in `<repo>/.agents/skills/<name>/SKILL.md`.
- Do not pass a `model` to a subagent unless I named one. Guessed model IDs fail.
