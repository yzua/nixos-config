# Pi base and profiles

```text
pi-base                 shared executable, preferences and immutable common resources
├─ pi-coding (pi, p)     existing coding discovery and coding prompts
├─ pi-re                reviewed RE loadout, owned lab and bounded workers
└─ pi-home              personal instructions and on-demand Samsung TV controls
```

`pi-base` also opens a neutral explicit-load chat. The common extension catalog in
`resources.nix` owns questions, web search, web/PDF fetching, interactive subagents,
retry normalization, prompt snippets, network diagnostics and pinned Herdr integration.
All root profiles inherit this catalog, not duplicated implementations. Base also
provides the managed Chrome DevTools CLI and the shared `chrome-devtools-cli` skill.
Explicit-load roots select its complete pinned directory (including references);
coding keeps native discovery of the skills.sh-owned mutable copy. Loading the skill
never starts Chrome. Browser tasks must use their own page IDs and close only owned
pages; parallel general agents may share the CLI daemon. RE's additional browser
ownership/scope rules still apply. Shared agent
roles live in `agents/`; RE additionally keeps its two specialized delegation systems. Home Manager links the base extensions/instructions
into the existing coding discovery directory; Herdr retains ownership of its writable
coding reporter. Explicit-load roots use the pinned reporter directly.

Each profile module emits one launch spec from `profile-spec.nix`: argument policy,
root tools and resources, child policy, environment scrubbing and subcommands
(`pi-home tv`, RE `doctor`/`lab`/...). `launcher.py` is the single launcher that
reads it; `pi-re/launcher.py` stays a thin entry point because RE workers, the REA
MCP transport and lab helpers re-enter it under `PI_RE_CONFIG`, which embeds the
spec. It adds only RE's worker/root loadout split and private child-session checks.

For new Home/Base/RE interactive workers, a saved child policy pins the native Pi,
canonical configuration path, origin instructions/skills, explicit extension/tool
loadout and `${XDG_STATE_HOME:-$HOME/.local/state}/<profile>/interactive-subagents/sessions`.
Project agent overrides/context/extensions and cwd-local agent directories are not
automatically imported. Named resumes replay that policy; workers with delegation
grants pass it to nested workers. Historical coding loadouts keep native behavior.
Worker sessions resume through `subagent_message`, not as unrestricted root chats.
Domain policies support Pi roles; alternate Claude roles remain coding-only rather
than bypassing origin instructions and loadout restrictions.

## One live configuration, separate histories

All profiles use the **same lexical `~/.pi/agent` directory** for native auth,
models and settings, including saved model/thinking defaults and other global UI
preferences. The existing `pi-config/initialized-v1.json` policy marker is retained;
renaming the coding profile does not reapply defaults or move its sessions/sidecars.
There are no credential copies or auth/settings file symlinks: Pi 1.1.0 locks lexical
filenames, so separate aliases would not coordinate concurrent token refreshes.
Native credential refresh and settings writes remain Pi-owned. New launches observe
saved defaults; use native `/reload` or model selection for running sessions rather
than expecting instant changes in every already-running model registry.

Coding keeps native project trust/discovery and its existing session lookup.
Other root histories are under `${XDG_STATE_HOME:-$HOME/.local/state}/<profile>/sessions`.
`pi` and `pi-coding` preserve ordinary argv and dispatch explicit RE/Home/Base session
paths back through the owning launcher, including Herdr cold restore. Bare IDs stay
native coding lookups; runtime and research worker artifacts cannot become roots.
Cross-profile launches clear inherited RE helper/session overrides. A deliberately
supplied native coding `PI_CODING_AGENT_DIR` still works for custom role profiles and
isolated fixtures; it opts out of the managed shared default. RE/Home/Base ignore
that ambient override and use their canonical base path.

Close legacy RE sessions before the first activation/`pi-re init`. Migration takes
native file mutexes in both profiles and best-effort checks for old processes;
it never kills them. After an abrupt migration exit, empty caller-owned native
mutexes recover only after the native 30-second stale period and another writer
check; foreign, nonempty or changed locks stay fail-closed. This is best-effort
process detection, not guaranteed lifetime writer exclusion.

Existing RE auth/models/settings are atomically archived, without overwriting,
under `${XDG_DATA_HOME:-$HOME/.local/share}/pi-re/backups/shared-config-v1`.
A one-time, restart-safe merge adds compatible missing provider definitions, model
IDs and logins to the live base. Current Pi defaults, existing model IDs and logins
win conflicts. Missing models merge only when provider routing definitions match;
auth is not imported across conflicting endpoints. An existing login/default also
protects implicit built-in routing from legacy endpoint overrides. Unrecognized or
conflicting legacy values remain in the private archive for deliberate recovery;
no settings preferences are imported. A separate RE migration marker records the
backup path and merge policy. Reappearing legacy files block launch rather than silently selecting a stale
login. No secrets enter Nix evaluation, the store or logs.

RE and Home suppress ambient resource discovery despite sharing settings. RE's native
MCP factory has an empty file-config loader and registers only its pinned session
server; coding/project MCP files are not read or connected. Home/Base disable MCP.
Specialized RE workers retain their restricted tool/model/loadout contracts. General
interactive subagents are also available in RE and have broader role-dependent host
access; do not confuse them with the four-tool research workers. Shared configuration
is intentionally not a security boundary. See [RE](../pi-re/README.md) and
[Home/TV](../pi-home/README.md) for domain-specific behavior.

## Free models: official OpenCode CLI and local Kilo proxy

`opencode-cli-bridge.nix` pins [pi-opencode-cli-bridge 0.2.14](https://github.com/Gybra/pi-opencode-cli-bridge)
at `0366a962dbcd729220cd4771b30d2d48c63cd686`. The **opencode-cli** provider
runs the flake-pinned official OpenCode CLI (`aiPackages.opencode2`); it does not
impersonate the client through the anonymous HTTP gateway. Select `opencode-cli` in `/model`, for
example `opencode-cli/opencode/deepseek-v4.1-flash-free`. Root defaults and
credentials stay unchanged. Restart existing Pi sessions after activation to
drop the old proxy-backed `opencode` registration.

The managed CLI uses a separate HOME/XDG tree under
`${XDG_STATE_HOME:-$HOME/.local/state}/pi-opencode-cli`, a fixed executable/PATH,
and a cleared environment. It imports no personal OpenCode configuration,
accounts, MCP servers, API keys, or environment proxy settings. The generated
bridge-agent directory is preserved so its native-tool permissions apply.
`flock` serializes CLI invocation and session deletion against this isolated
state: concurrent standalone startup otherwise produced SQLite lock errors during
a real tool-result round trip. Parallel OpenCode subagents may queue; Kilo calls
are unaffected. Do not run a separate OpenCode process against this state root.

The bridge serializes Pi's prompt/tool schemas into text. A small downstream
prompt/recovery patch distinguishes the outer tool `name` from parameters such
as `subagent.arguments.name`: live GLM flattened those fields and generated
duplicate top-level keys. Malformed recovery includes a bounded, JSON-quoted copy
of the rejected response and explicit nesting guidance, with one retry only.
The parser is unchanged: ambiguous/repeated malformed calls still cannot execute.
Tool markers are validated and returned to Pi for execution; OpenCode's own tools require approval
and non-interactive runs reject them. This is a guard, not an OS sandbox or a
native model tool API. Earlier OpenCode 2.2.0 checks included a live DeepSeek test
of Pi read/write/bash plus tool-result continuation, and a local
model fixture verified that native write/shell actions were rejected with the
blocker plugin present, missing, or failing. The bridge buffers CLI text before
emitting it to Pi, so token-level streaming latency differs from direct APIs.

**Qualification checkpoint, 2026-11-08:** the installed official CLI and flake pin
both resolve to OpenCode 2.2.5. With the managed wrapper and unchanged generated
agent permissions, a deterministic loopback model forced native `write` and
`shell` attempts. Both were rejected with the legacy blocker plugin intact,
missing and failing; no sentinel side effects occurred. Restricted child
launch/resume commands also passed an offline preflight, not live child inference.
Upstream still declares a maximum supported CLI version of 2.2.0; these scoped
local checks do not expand that support claim or establish an OS sandbox.

Fresh catalogs declared DeepSeek Flash Free and GLM Flash Free active with zero
input/output cost in every tier, but one synthetic attempt per model returned a
free-usage-limit error before any Pi tool ran (GLM reported HTTP 429 /
`provider.free-limit`). Successful live Pi tool-result continuation and live child
inference/resume on 2.2.5 therefore remain **quota-blocked**, not qualified by
catalog presence or a process exit status. No automatic retries, paid-provider fallback,
credential changes or default-model changes were made.

Models, context/output limits, image capability and thinking variants are
discovered through the official CLI. `/opencode-pi status` shows the bridge and
`/opencode-pi update` refreshes metadata. An explicit `OPENCODE_PI_MODELS` list
uses conservative fallback capabilities until refreshed. CLI-discovered limits
are declarations, not large-context stress-test results. A downstream mapping
patch exposes native `max` as Pi **Max** (not an Xhigh alias), retains a distinct
native `xhigh`, and sends explicit `#none`/`#off` for models declaring that variant.
A selectable model with no Off variant does not advertise Off; Pi clamps an
unsupported CLI choice to a valid level. For GLM/DeepSeek Flash Free the declared
menu is Low/High/Max. Models declaring no variants remain default-only: Pi's Off
setting hides reasoning, but cannot promise to disable model-side reasoning.
A successful subagent launch is not proof its task succeeded: inspect returned
evidence, especially when it reports zero tools. Model-level free-usage limits
also still apply; a later GLM high-thinking child test hit an upstream limit.

Run `python3 -B tests/pi-opencode-cli.py` after activation for offline environment
isolation, process serialization, Pi tool-result handling, and restricted child
launch/resume checks. Set `PI_OPENCODE_CLI_BRIDGE_DIR` to test a freshly built
bridge package before activation.

### Kilo proxy

`../our-free-model.nix` pins `Ebony-Vinyl/dsh-our-free-model` at
`e27b0e8d75abaf71ecc53c6c6fef176c78570790` and runs its standalone service as
`our-free-model.service`. No npm install, model download, or provider account is
needed. The service binds loopback and disables its LAN relay. Its filesystem
sandbox hides ordinary home directories and exposes its private state directory
(`${XDG_STATE_HOME:-$HOME/.local/state}/our-free-model`) for persistent writes;
system files and the Nix store remain readable, and temporary storage is private.
This does not isolate its outbound network: upstream also
initializes other account-channel catalogs, but no existing accounts are imported.
Managed distribution disables self-updates; update the source pin deliberately.

`extensions/our-free-model.ts` registers **kilo-free** (Auto Free, Reflection Beam,
Nemotron 3.5 Super VL) for every profile. The local key comes from
`our-free-model-key` at request time and never enters Nix, Git, or the provider
definitions. Existing logins and default models are unchanged.

The first-run service settings disable tool-output compression, synthetic local
answers, and default fallback chains, so the proxy does not silently alter Pi's
tool results or answer locally. Later edits in the proxy's settings persist. The
service may choose another port if 18900 is occupied; reload Pi to read its actual
saved port. Visit the loopback URL printed by `systemctl --user status
our-free-model` only on this computer; startup logs contain a temporary management
login link and should not be shared. Start it with `systemctl --user start
our-free-model` before using kilo-free, and stop it with `systemctl --user stop
our-free-model`. It does not start at login; no remote server or public port is
configured.

Free pools can log prompts or use them for training; do not send sensitive data.
Catalog presence is not proof of access: direct OpenCode proxy calls returned
429 while the official CLI worked on the same connection, hence the separate CLI
provider above. The three Kilo models returned real responses. Run
`python3 -B tests/pi-our-free-model.py` for offline native-provider registration,
endpoint, preserved-config checks, and restricted child
launch/resume through a local streaming fixture.

## Initial defaults and coding integrations

The first activation backs up existing settings/models beneath
`${XDG_STATE_HOME:-$HOME/.local/state}/pi-config/backups/`, selects GPT-6.1 Sol
at high, disables native MCP, and adds the model to the existing custom
Responses provider if needed. Its existing endpoint limits and credentials
are preserved. `default.nix` owns the initialization document (settings and model
metadata); `initialize.py` owns once-only application and backups. Policy edits do
not migrate initialized profiles. Later activations preserve settings saved in Pi.

Run `p` inside Herdr or tmux. Inside Herdr, each subagent gets a separate named
background tab in the caller's live workspace. The parent keeps its full size and
focus; completed runs close only their owned pane (and its now-empty tab).
Inherited outer tmux variables are ignored; direct tmux sessions keep their existing
layout and behavior. Nix's Herdr package embeds its desktop notification helper.
Tmux focus events must stay enabled: Herdr suppresses alerts for its focused tab
unless it receives outer-terminal focus loss. Other Herdr tabs still alert.
After switching Home Manager, reload existing Pi sessions to load changed extensions.
Detach and reattach existing tmux clients once so outer desktop focus reports are
requested; new clients use the configured focus forwarding automatically.

`/thinking` changes the main level; Ctrl+S saves a new
default. Scout starts at medium; researcher, worker, and reviewer at high.
Root profiles use the saved default model. Pi subagents instead pin the parent's
**current** model when no tool override or role model is specified; changing the
parent with `/model` does not change the saved global default. Overrides and role
models must match an authenticated exact ID within the parent's provider family:

- `codex-lb` parents can use only `codex-lb` models.
- `codex-daybreak` parents can use only `codex-daybreak` models; its credentials
  remain separate from `codex-lb`.
- `zai` (GLM) parents can use only `zai` models.
- `opencode-cli` and `kilo-free` parents can use either free provider.
- Other providers stay within their own provider.

Use `provider/model` when ambiguous. A nonempty model scope further narrows
explicit choices when it intersects the family catalog; default inheritance keeps
the actual parent model. An empty family never falls back to another provider.
These launch checks also apply to role-specific agent directories and block
Claude CLI roles that cannot honor the Pi provider family. With no known parent
provider, historical role-directory/Claude resolution remains unchanged. Pass
reasoning overrides through `thinking`, not `model`.

Saved child models remain pinned on resume. Switching the parent to another
family blocks steering/resuming out-of-family children; spawn a fresh child
instead. Historical children without a qualified pinned model also require a
fresh launch. Restricted free-pool children explicitly load `opencode-cli/index.ts`
or `our-free-model.ts` as appropriate on launch and resume, without adding tools
or enabling extension discovery.
This is dispatch policy, not OS isolation or a credential-access boundary.

`/plan`, `/review`, `/verify`, and `/handoff` are reusable coding prompts.
`/verify` runs appropriate checks and reports acceptance-criterion evidence without
editing source. Working preferences require a reuse check before new helpers,
dependencies, or integrations, and concise evidence reports for implementation work.
These are agent workflows, not deterministic completion gates.
Alt+S or `/snippets` toggles Verify and Delegate exploration for one message.

Select `system` under Theme in `/settings` to inherit the terminal palette,
including this workstation's Gruvbox Dark Soft colors. A saved `dark` selection
uses Pi's own palette. Theme choices stay in writable `~/.pi/agent/settings.json`;
`/reload` applies settings changes to a running Pi session.

`codex-lb-session.ts` overrides the `codex-lb` and `codex-daybreak` providers'
generic Responses adapter and delegates serialization, history conversion, event
parsing, usage and cache affinity to Pi's built-in adapter. Since Pi 1.8, Pi itself
sends the hyphenated `session-id` affinity header from each request's session
identity (including nested requests); an explicit `session-id` header override,
or `null` to omit it, is passed through. `tests/pi-codex-cache.py` checks this
native header so a regression is caught. A controlled 12-request investigation on
2026-10-27 found that underscore-only `session_id` requests had no cache reads
through the proxy, while `session-id` requests reached roughly 93% on follow-ups;
that is an observation, not a guaranteed cache-hit rate.

`codex-daybreak` additionally replaces only that adapter's HTTP fetch with a direct
Responses WebSocket connection. Every request forces exactly one
`X-Codex-LB-Required-Capability: trusted_cyber` header and
`access_programs.cyber = "daybreak_blue"`, even after payload/header overrides.
Keep the capability header in this provider's writable `models.json` entry too,
so an older HTTP-only extension fails closed. Keep ordinary `codex-lb` free of it.
The connector never falls back to HTTP or follows redirects, sends each create
once, closes on cancellation/hook errors, and bounds handshake/idle waits using
Pi's timeout options. Interrupted submissions return a non-retryable error rather
than silently replaying uncertain delivery. The in-process SSE Response used by
Pi's parser is synthetic (marked `x-pi-transport: websocket`), not an HTTP
request or a record of actual upgrade response headers.

This connector requires the managed Bun-based Pi executable. It rejects configured
HTTP(S)/ALL proxies, including provider-scoped ones, rather than silently bypassing
them; proxy support is not implemented. The routing/program fields request
already-approved access, not a grant. Account flags or a successful ordinary
prompt do not establish model-specific Daybreak authorization; preserve upstream
refusals and use only a model authorized for the selected account/program.

`codex-cyber-daybreak` is a separate **direct OpenAI** provider for a privately
imported ChatGPT/Codex login. It reuses Pi's native Codex OAuth login/refresh and
Responses adapter against `https://chatgpt.com/backend-api`, not Codex-LB or an
API-project key. Its catalog contains only `gpt-6-sol`; writable `models.json`
can override that model's limits, while credentials stay in private `auth.json`.
The native baseline must retain Sol's API so Pi's provider composer dispatches
through the wrapped native methods rather than an unwrapped global adapter.
Both streaming entry points preserve caller payload hooks and then explicitly
request `access_programs.cyber = "daybreak_blue"` with `store = false`.

The direct provider uses native full-transcript WebSockets instead of cached
`previous_response_id` deltas because Codex's alias tool-ID normalization differs
from its built-in provider identity. Native direct-OpenAI HTTP fallback remains
owned by Pi; it does not route through Codex-LB. Adding the provider does not
change the global default. Cyber parents keep their subagents in the direct
provider family; stale `codex-lb/*` role/tool pins are migrated to the parent's
current direct model rather than being launched through the ordinary route. An
available login or successful catalog read does not prove Daybreak entitlement:
inspect the upstream account/workspace and program metadata, and preserve policy
refusals.

Restricted coding subagents use `--no-extensions`, so `ChildLaunch` explicitly
loads this transport-only extension from its own shared bundle on both launch
and resume; it does not add tools or enable general extension discovery.
Explicit-load profiles continue replaying their pinned extension policy.
After Home Manager activation, `/reload` loads the updated launcher into existing
parent sessions. Already-running children must finish/restart to load new code;
resuming a completed coding child through the updated launcher loads the shim.
Verify normal traffic before attributing a long-session improvement to this change.

`upstream-retry.ts` normalizes only the exact assistant error
`upstream_error: native upstream response body failed` by appending `(network error)`.
This lets Pi's built-in retry policy handle it: by default, three retries after
2, 4, and 8 seconds. Existing `retry` settings, cancellation, and failed-attempt
omission remain owned by Pi; no synthetic "keep going" messages are sent.
Other errors and aborted responses are unchanged. The extension neither fixes
the upstream service nor retries indefinitely. Activate Home Manager and run
`/reload` to enable it; disable automatic retries in Pi's settings to stop retries.

For intermittent socket failures, run `/net-debug on` after `/reload`, reproduce
the failure, then `/net-debug off`. Private JSONL files under
`${XDG_STATE_HOME:-$HOME/.local/state}/pi-network/` record request sizes, response
header timing/status, allowlisted response encoding and socket codes, SHA-256
response request-ID digests, body-read counts/timing/errors, finalized assistant
errors, and compaction outcomes. They are capped at 1 MiB per activation; the
directory/file modes are 0700/0600. No URLs, raw headers, credentials, prompts,
response content, or raw error strings are logged. This observes global fetch
and the existing consumer's reader/iterator without an extra read, tee, new body
or replacement Response. It does not instrument fetch implementations that bypass
that boundary or consumption through native `response.text()`/`json()` methods.
It changes no timeout, pooling, retry or TLS behavior. Bun's native
`fetch(..., { verbose: true })` prints headers and must not be enabled unfiltered
in a credential-bearing interactive session. The ordinary Pi `--verbose` flag
only changes startup verbosity.

Web search uses the backend selected by `setup.pi.webSearch` in `flake.nix`,
independently of Pi's chat model. Home Manager writes this non-secret provider/model
choice beside the extension as `config.json`. GLM and other chat models can use
search while keeping their normal chat provider. Pi resolves the search provider's
own request-time credentials; a runtime chat API-key override on another provider
is not sent to search. The selected search model must exist in Pi's `models.json`
or provider catalog and use OpenAI Responses. A missing backend fails explicitly
rather than silently falling back to another provider. Direct source invocations
without `config.json` use the active model instead.

A `/v1` base maps to its sibling `/backend-api/codex/alpha/search`; a
`/backend-api/codex` base appends `/alpha/search`. This requires a compatible
backend such as Codex-LB; it does not make ordinary Responses endpoints support
search. Only the query is sent, not conversation history. Results are untrusted snippets with
source URLs; use web fetch to read them. Search uses live external access and
existing provider limits. The endpoint supplies no token usage, so these calls
are not added to Pi's model-token totals. Requests have a 30-second deadline,
1 MiB response cap, sanitized errors, refused redirects, and bounded output.
No new credentials, packages, or mutable profile settings are needed.

Web fetch extracts pages/PDFs locally. Failed extraction directs the agent to the existing
Chrome DevTools CLI skill rather than automatically sending URLs to Jina.
Coding's initial settings disable native MCP; RE owns its separate session registration.
The Chrome CLI retains its own daemon.

Edit TypeScript directly in `extensions/`: `ask-user-question.ts`,
`codex-lb-session.ts`, `upstream-retry.ts`, `exit-on-quit.ts`, `prompt-snippets/index.ts`, `web-fetch/index.ts`, `web-search/index.ts`, and
`extensions/interactive-subagents/pi-extension/subagents/`.
Shared agent roles are in `agents/`; coding prompts remain in `../pi-coding/prompts/`. Stage new files, run the checks and Home Manager
preview, then `just home-switch` and `/reload` in Pi to load edits.

The initial sources were copied from `amosblomqvist/pi-config` commit
`f82da563ab05d66729492d64c7ed4e96db3663f3` and
`amosblomqvist/pi-interactive-subagents` commit
`c3e8b53c0754ae5ccc19fdab5a7481ec039bc2f7`. Source files, lockfiles, and the
subagent license/tests are in this repository; builds use those local files.
The extension's bundled `agents/` retains upstream fallback examples. This
caller's configured profiles in `agents/` override
those examples; edit the configured profiles for local model/tool policy. An
alternate Pi profile without those overrides can select the upstream fallbacks,
whose model and tool requirements differ and must be reviewed before use.
Web-fetch dependencies use the
upstream npm lockfile with lifecycle scripts disabled. Pi provides extension
API and TypeBox imports, including legacy aliases.

The subagent source passes `--thinking` independently of `--model`. Initial
launches can inherit the parent's live model while selecting their own reasoning
level. Resumed follow-ups replay the saved model and thinking level independently.

`agent-catalog.ts` owns profile parsing, package/global/project precedence, and
pinned spawn permissions. Discovery uses declared names; direct loading uses
filenames. Hidden profiles still shadow lower-precedence profiles and remain
permitted/loadable, but are omitted from the visible tool listing. Paths and files
are resolved at call time; only child permissions are pinned.

`child-model.ts` owns child model policy as plain values: provider families,
enabled-model scoping, stale Codex-LB pin migration, thinking validation, the
steering/resume family guard and provider shim selection.

`SubagentRuns` in `runs.ts` owns spawn, message (steer or resume) and list:
name reservation, loadout resolution and one launch path for initial and resumed
runs, returning structured outcomes that `index.ts` turns into tool results.
`ManagedRuns` in `managed-run.ts` owns panes, ownership, supervision and delivery.
`presentation.ts` writes result messages and the widget; the result renderer
unwraps the same presentation rather than parsing its wording separately.

`SubagentSessionStore` in `session-store.ts` owns every sidecar beside a
Subagent session file (loadout, writer lease, exit report, owner claim, owner
lock, owner-v2 provenance and pending question): paths, validation and atomic
writes. It takes an fs adapter so its tests run in memory; on-disk formats are
unchanged, so existing sessions stay recallable.

`RunStatusMonitor` in `status.ts` owns activity interpretation, timestamp/sequence
fencing, successful-send overrides, and capped stall/recovery notifications. Its
explicit-time operations leave timers and widget updates to `RunDisplay` in
`display.ts`; supervision still observes activity when status notifications are
disabled. Interactive children update status without waking the parent.

`child-launch.ts` owns child commands, sandbox snapshot/replay, and task handoff
for both initial and resumed runs. `run-evidence.ts` interprets completion and
pane-loss evidence independently of diagnostic wording; `tmux.ts` and `herdr.ts`
own terminal operations. `managed-run.ts` retains process ownership, dispatch,
supervision, cleanup, and result delivery. Resumes replay saved restrictions and
report only new output. Disposed runtimes stop delivering results without terminating
children solely because of a reload or session replacement. Durable ownership
claims prevent a second writer after reload or parent restart. A replacement
parent recalls its own live children on the same surface and can steer them by
name; obsolete watchers cannot close them or replay their results. Token-bound
PID/start-time, boot and namespace leases let proven-dead Pi writers resume after
a mux cold restart without touching replacement-server panes. Completed runs
retain delivery tombstones; results are delivered at most once (a crash during
handoff can lose a notification). Known completed pre-v2 handles migrate only
with matching completion/launch evidence in the parent's native branch and an
old scoped launch script. Unknown ownership, active legacy runs, corrupt metadata
and abandoned launch locks remain fail-closed rather than risking two writers.
Finish active pre-v2 children before the first reload into this version.

Children publish terminal errors and shut down at `agent_settled`, after Pi's
retries and queued continuations finish. Pending questions and nested children
keep the session open. A missing pane gets a two-second grace period for its
final sidecar, then reports failure; healthy panes have no job timeout.
Coding Pi spawns and resumed follow-ups use `--approve`, matching `p`'s automatic
project trust. Base/Home/RE interactive workers use `--no-approve` and replay their
explicit origin loadout. Explicit and default names get suffixes when needed, preserving finished
children's handles for later follow-ups.

Use `nix develop`, then `just fmt-check` and `just lint-ts` when editing the
extensions. `python3 tests/pi-config.py` and `python3 tests/pi-subagents.py`
check writable-config migration, provider-family selection/inheritance, pre-pane
refusals, steering/resume fences, and child reliability through the installed Pi
loader, with isolated settings, a mock provider, and fake tmux.
`node --test tests/pi-subagents-unit.test.mjs` runs the extension's own unit suites
(`extensions/interactive-subagents/test/`) offline through the closed loader.
`node --test tests/pi-subagents-recall.test.mjs` exercises steering,
reload/restart recall, supervisor fencing, cold recovery and legacy migration on
both backends. `python3 tests/pi-herdr.py` checks native Herdr selection even with
outer tmux variables, atomic input, separate named tabs, ownership across server
replacement, and pane-loss reporting. `python3 tests/pi-herdr-live.py` checks real
tab naming, focus/geometry preservation and cleanup in its own temporary session.
`python3 tests/pi-resume-dispatch.py` checks that Herdr's `pi --session` restore
command routes RE/Home/Base root sessions to their owning launchers and rejects
headless runtime/research artifacts; ordinary coding argv is unchanged.
`python3 -B tests/pi-profiles.py` checks base inheritance, live shared native
configuration and cross-profile environment handling. `python3 -B tests/pi-home-tv.py`
uses fake transports only; it never connects to a TV.
After activation, `python3 tests/pi-herdr-focus.py`
uses a separate tmux server and named Herdr session to check real desktop attention
alerts with focus forwarding disabled/enabled (requires a graphical session and strace).
`python3 tests/pi-extensions.py` exercises web/PDF extraction,
question answers/cancellation and Herdr waiting events, and the optional
`safe_bash` tool through Pi's loader. It uses local HTTP fixtures and the
installed web-fetch dependencies; set `PI_WEB_FETCH_DIR` to use another dependency
directory. `python3 -B tests/pi-web-search.py` exercises native search through Pi's loader
with local HTTP fixtures: authentication/header precedence, query privacy,
endpoint routing, separate-provider search and credential isolation, result bounds,
sanitized errors, cancellation and timeouts.
`python3 -B tests/pi-upstream-retry.py` exercises the exact upstream failure,
recovery without extra user messages, retry caps/backoff, disabled retries,
auth/quota exclusions, and cancellation through Pi's real loader with an offline
provider. These tests make no paid model calls. Set `PI_BIN` to test another Pi binary.
`python3 -B tests/pi-codex-cache.py` checks the session-header workaround through
Pi's real loader and a loopback Responses server, including distinct nested
request identities, unrelated providers, explicit overrides, disabled caching,
configured model/auth preservation, and real restricted child launch/resume
commands without widening tools. It makes no paid model calls.
Run `just check` and `just home-preview` before activation. Smoke-test browser
use and real tmux subagent completion/follow-up with the installed Pi.
