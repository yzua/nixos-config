// Subagent runs behind spawn / message / list: name reservation, Subagent
// loadout resolution and one launch path for initial and resumed runs.
// ManagedRuns owns panes, ownership, supervision and result delivery.
import type { ExtensionAPI } from "@mariozechner/pi-coding-agent";
import { existsSync, mkdirSync, readFileSync, unlinkSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, isAbsolute, join, relative, resolve } from "node:path";
import { getSubagentActivityFile } from "./activity.ts";
import type { AgentCatalog, ListedAgentDefinition } from "./agent-catalog.ts";
import type { AgentDefaults, ChildLaunch } from "./child-launch.ts";
import {
  childModelFamilyError,
  listChildModels,
  resolveChildModel,
  type ModelRef,
  type ParentModel,
} from "./child-model.ts";
import { ManagedRuns, RunOwnershipError, type RunningSubagent } from "./managed-run.ts";
import { formatElapsed, presentResult } from "./presentation.ts";
import { currentProfilePolicy } from "./profile-policy.ts";
import {
  getSessionId,
  readNameRegistry,
  readSubagentLoadout,
  registerName,
  resolveNameInRegistry,
  seedSubagentSessionFile,
} from "./session.ts";
import { createStatusState, type RunStatusMonitor } from "./status.ts";
import { isMuxAvailable, muxSetupHint, sendCommand } from "./tmux.ts";

/** The parts of a Pi extension context a run needs. */
export interface RunContext {
  sessionManager: {
    getSessionFile(): string | null | undefined;
    getSessionId(): string;
    getSessionDir(): string;
    getBranch?(): readonly any[];
  };
  cwd: string;
  model?: ModelRef;
  scopedModels?: { model: ModelRef }[];
  modelRegistry?: { getAvailable(): readonly ModelRef[] | Promise<readonly ModelRef[]> };
}

export interface SpawnRequest {
  agent?: string;
  task: string;
  name?: string;
  model?: string;
  thinking?: string;
  cwd?: string;
}

/** A refusal: `error` is the text for the model, `reason` the details code. */
export interface RunRefusal {
  error: string;
  reason?: string;
  id?: string;
  name?: string;
}

export type SpawnOutcome =
  | {
      status: "started";
      id: string;
      name: string;
      task: string;
      agent: string;
      sessionFile: string;
      launchScriptFile?: string;
    }
  | RunRefusal;

export type MessageOutcome =
  | { status: "steered"; id: string; name: string }
  | {
      status: "started";
      id: string;
      name: string;
      sessionId: string;
      sessionFile: string;
      launchScriptFile?: string;
    }
  | RunRefusal;

export interface SubagentRunsDeps {
  catalog: AgentCatalog;
  childLaunch: ChildLaunch;
  monitor: RunStatusMonitor;
  /** The extension runtime's poll-abort signal (replaced on /reload). */
  moduleSignal(): AbortSignal;
  /** UI observation of a run starting (true) or the run set changing (false). */
  refresh(started: boolean): void;
  sendCommand?: (surface: string, command: string) => void;
  isMuxAvailable?: () => boolean;
}

/** Resolve the global agent config directory, respecting PI_CODING_AGENT_DIR. */
export function agentConfigDir(): string {
  return (
    currentProfilePolicy()?.agentDir ??
    process.env.PI_CODING_AGENT_DIR ??
    join(homedir(), ".pi", "agent")
  );
}

/**
 * Internal artifact directory of a parent session: task files, system prompts,
 * launch scripts and the name registry live in <sessionDir>/artifacts/<id>/.
 */
export function artifactDirOf(ctx: Pick<RunContext, "sessionManager">): string {
  return join(ctx.sessionManager.getSessionDir(), "artifacts", ctx.sessionManager.getSessionId());
}

export function resolveSubagentPaths(
  request: Pick<SpawnRequest, "cwd">,
  agentDefs: AgentDefaults | null,
): { effectiveCwd: string | null; localAgentDir: string | null; effectiveAgentDir: string } {
  const rawCwd = request.cwd ?? agentDefs?.cwd ?? null;
  const cwdIsFromAgent = !request.cwd && agentDefs?.cwd != null;
  const cwdBase = cwdIsFromAgent ? agentConfigDir() : process.cwd();
  const effectiveCwd = rawCwd ? (rawCwd.startsWith("/") ? rawCwd : join(cwdBase, rawCwd)) : null;
  const localAgentDir =
    effectiveCwd && !currentProfilePolicy() ? join(effectiveCwd, ".pi", "agent") : null;
  const effectiveAgentDir =
    localAgentDir && existsSync(localAgentDir) ? localAgentDir : agentConfigDir();
  return { effectiveCwd, localAgentDir, effectiveAgentDir };
}

export function getDefaultSessionDirFor(cwd: string, agentDir: string): string {
  const safePath = `--${cwd.replace(/^[/\\]/, "").replace(/[/\\:]/g, "-")}--`;
  const sessionDir = join(currentProfilePolicy()?.sessions ?? join(agentDir, "sessions"), safePath);
  if (!existsSync(sessionDir)) {
    mkdirSync(sessionDir, { recursive: true });
  }
  return sessionDir;
}

/**
 * Decide whether a subagent is interactive (user-driven, long-running).
 *
 * Resolution order:
 *   1. Explicit `interactive` frontmatter field on the agent.
 *   2. Default: the inverse of `auto-exit`. Agents that auto-exit are
 *      autonomous (scout, researcher) and the parent session should be
 *      woken on stall/recovery transitions. Agents that don't auto-exit are
 *      driven by the user in their own pane (worker) and stall pings are noise.
 */
export function resolveEffectiveInteractive(agentDefs: AgentDefaults | null): boolean {
  if (agentDefs?.interactive != null) return agentDefs.interactive;
  return !(agentDefs?.autoExit ?? false);
}

/**
 * Wait long enough for a freshly created pane to finish shell startup.
 *
 * Some environments do extra shell-init work before the prompt is ready
 * (for example direnv/devenv), so the delay is configurable for users who hit
 * dropped commands. Keep the historical default at 500ms.
 */
export function getShellReadyDelayMs(): number {
  const raw = process.env.PI_SUBAGENT_SHELL_READY_DELAY_MS?.trim();
  const parsed = raw ? Number.parseInt(raw, 10) : Number.NaN;
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : 500;
}

function parentModel(ctx: Pick<RunContext, "model">): ParentModel {
  return { model: ctx.model, envProvider: process.env.PI_PROVIDER };
}

const runId = () => Math.random().toString(16).slice(2, 10);

function completedLegacyRun(
  ctx: RunContext,
  artifactDir: string,
  name: string,
  sessionFile: string,
): boolean {
  // Pre-v2 successful cleanup removed ownership rather than retaining a
  // tombstone. Recover only an old run whose latest launch completed; a later
  // launch acknowledgement invalidates that evidence. Modern provenance is
  // durable independently of the claim, so this never excuses a lost v2 owner.
  try {
    if (existsSync(`${sessionFile}.owner.json`) || existsSync(`${sessionFile}.owner-v2`))
      return false;
    let finished = false;
    let scriptFile: string | undefined;
    for (const entry of ctx.sessionManager.getBranch?.() ?? []) {
      const details =
        entry.type === "custom_message"
          ? entry.details
          : entry.type === "message" && entry.message.role === "toolResult"
            ? entry.message.details
            : undefined;
      if (!details || typeof details !== "object") continue;
      const record = details as Record<string, unknown>;
      if (record.name !== name || record.sessionFile !== sessionFile) continue;
      if (entry.type === "custom_message" && entry.customType === "subagent_result") {
        finished = Number.isInteger(record.exitCode);
      } else if (
        entry.type === "message" &&
        entry.message.role === "toolResult" &&
        ["subagent", "subagent_message"].includes(entry.message.toolName) &&
        record.status === "started"
      ) {
        finished = false;
        if (typeof record.launchScriptFile === "string") scriptFile = record.launchScriptFile;
      }
    }
    if (!finished || !scriptFile) return false;
    const scoped = relative(resolve(artifactDir), resolve(scriptFile));
    if (scoped.startsWith("..") || isAbsolute(scoped)) return false;
    const script = readFileSync(scriptFile, "utf8");
    return (
      script.includes(`# Session: ${sessionFile}\n`) &&
      !script.includes("PI_SUBAGENT_WRITER_TOKEN=")
    );
  } catch {
    return false; // Missing or ambiguous evidence is not migration authority.
  }
}

/** The Subagent runs of one extension runtime. */
export class SubagentRuns {
  private readonly managed: ManagedRuns;
  /**
   * Names claimed by spawns that are mid-launch but not yet registered in
   * `running`. Parallel `subagent` tool calls run their synchronous prefix
   * (name defaulting) before any of them registers, so without this they'd all
   * pick the same name. Released once the run registers or its launch fails.
   */
  private readonly reservations = new Set<string>();
  private pi: Pick<ExtensionAPI, "sendMessage"> | null = null;
  private readonly send: (surface: string, command: string) => void;
  private readonly muxAvailable: () => boolean;

  constructor(private readonly deps: SubagentRunsDeps) {
    this.send = deps.sendCommand ?? sendCommand;
    this.muxAvailable = deps.isMuxAvailable ?? isMuxAvailable;
    this.managed = new ManagedRuns({
      moduleSignal: deps.moduleSignal,
      shellReadyDelayMs: getShellReadyDelayMs,
      refresh: (started) => deps.refresh(started),
      tick: (running) => {
        deps.monitor.observe(running, Date.now());
        this.deliverPendingQuestion(running);
      },
      present: presentResult,
      sendMessage: (...args) => this.pi?.sendMessage(...args),
    });
  }

  /** Runs this runtime supervises, by run id. */
  get running(): Map<string, RunningSubagent> {
    return this.managed.running;
  }

  /** Names held by in-flight spawns. */
  get reservedNames(): string[] {
    return [...this.reservations];
  }

  /** Deliver results, questions and notifications through this Pi API. */
  attach(pi: Pick<ExtensionAPI, "sendMessage">): void {
    this.pi = pi;
  }

  /**
   * Return `base`, or `base-2`, `base-3`, … so the result is unique within this
   * spawner session. Considers running subagents, names reserved by parallel
   * in-flight spawns, and every name already in the spawner's persistent
   * registry — so `subagent_message({ name })` addresses any subagent of this
   * session unambiguously, running or finished.
   */
  /** Reserve {@link uniqueName} synchronously until {@link releaseName}. */
  claimName(base: string, registryNames?: Set<string>): string {
    const name = this.uniqueName(base, registryNames);
    this.reservations.add(name);
    return name;
  }

  releaseName(name: string): void {
    this.reservations.delete(name);
  }

  uniqueName(base: string, registryNames?: Set<string>): string {
    const taken = new Set(Array.from(this.running.values()).map((r) => r.name));
    for (const reserved of this.reservations) taken.add(reserved);
    if (registryNames) for (const n of registryNames) taken.add(n);
    if (!taken.has(base)) return base;
    let n = 2;
    while (taken.has(`${base}-${n}`)) n++;
    return `${base}-${n}`;
  }

  findRunning(name: string): { running: RunningSubagent } | { error: string } {
    const requestedName = name.trim();
    if (!requestedName) {
      return { error: "Provide the exact display name of a running subagent." };
    }

    const all = Array.from(this.running.values());
    const matches = all.filter((running) => running.name === requestedName);
    if (matches.length === 1) return { running: matches[0] };
    if (matches.length === 0) {
      const names = all.map((r) => r.name);
      const hint = names.length
        ? ` Currently running: ${[...new Set(names)].join(", ")}.`
        : " No subagents are currently running.";
      return { error: `No running subagent named "${requestedName}".${hint}` };
    }

    const candidates = matches.map((running) => `${running.name} [${running.id}]`).join(", ");
    return { error: `Ambiguous subagent name "${requestedName}". Matches: ${candidates}` };
  }

  private muxRefusal(): RunRefusal | null {
    if (this.muxAvailable()) return null;
    return {
      error: `Subagents require Herdr or tmux. ${muxSetupHint()}`,
      reason: "multiplexer not available",
    };
  }

  async spawn(request: SpawnRequest, ctx: RunContext): Promise<SpawnOutcome> {
    // Prevent self-spawning (e.g. planner spawning another planner)
    const currentAgent = process.env.PI_SUBAGENT_AGENT;
    if (request.agent && currentAgent && request.agent === currentAgent) {
      return {
        error: `You are the ${currentAgent} agent — do not start another ${currentAgent}. You were spawned to do this work yourself. Complete the task directly.`,
        reason: "self-spawn blocked",
      };
    }

    // Strict whitelist at every depth. The caller's permitted set is:
    //   • a restricted subagent (PI_SUBAGENT_ALLOWED) → only its pinned agents;
    //   • a top-level session → every discoverable agent, including hidden profiles.
    // Every spawn must name an agent in that set. Without this guard a missing
    // or unknown `agent` silently launches an unrestricted, full-toolset child.
    const { names: permittedAgents, restricted } = this.deps.catalog.permittedNames();
    const permittedList = permittedAgents.join(", ") || "(none)";
    const agent = request.agent;
    if (!agent) {
      return {
        error:
          `You must specify which agent to spawn via the "agent" field. ` +
          `Available agents: ${permittedList}.`,
        reason: "agent required",
      };
    }
    if (!permittedAgents.includes(agent)) {
      return {
        error:
          `You may not spawn the "${agent}" agent — it is not ` +
          `${restricted ? "in your allowlist" : "a known agent"}. ` +
          `Available agents: ${permittedList}.`,
        reason: restricted ? "agent not in allowlist" : "unknown agent",
      };
    }

    // Validate prerequisites (need mux + a session file to derive the
    // artifact dir that hosts this session's name registry).
    const mux = this.muxRefusal();
    if (mux) return mux;
    if (!ctx.sessionManager.getSessionFile()) {
      return {
        error: "Error: no session file. Start pi with a persistent session to use subagents.",
        reason: "no session file",
      };
    }

    // Default the pane label to the agent name, disambiguating against running
    // subagents, in-flight reservations, and every name already in the registry.
    // Reserve it synchronously (before any await) so parallel spawns don't collide.
    const registryNames = new Set(Object.keys(readNameRegistry(artifactDirOf(ctx))));
    const name = this.claimName(request.name?.trim() || agent, registryNames);
    let running: RunningSubagent;
    try {
      running = await this.launchInitial({ ...request, agent, name }, ctx);
    } finally {
      this.releaseName(name);
    }
    return {
      status: "started",
      id: running.id,
      name,
      task: request.task,
      agent,
      sessionFile: running.sessionFile,
      launchScriptFile: running.launchScriptFile,
    };
  }

  /** Steer a running subagent by name, or resume its finished session. */
  async message(name: string, message: string, ctx: RunContext): Promise<MessageOutcome> {
    const requestedName = name?.trim();
    if (!requestedName) {
      return {
        error: "Provide the subagent's `name` to steer (if running) or resume (if finished).",
      };
    }
    const mux = this.muxRefusal();
    if (mux) return mux;

    const parentArtifactDir = artifactDirOf(ctx);
    const entry = resolveNameInRegistry(parentArtifactDir, requestedName);
    // Never steer/resume an old child outside this session's provider family.
    const familyRefusal = (sessionFile: string): RunRefusal | null => {
      const error = childModelFamilyError(
        parentModel(ctx),
        readSubagentLoadout(sessionFile)?.model,
      );
      return error ? { error: `Error: ${error}` } : null;
    };
    // Retry recall here as well: startup may have encountered a busy launch
    // lock. Never fall through to dispatch when ownership cannot be proven.
    if (entry) {
      const refusal = familyRefusal(entry.sessionFile);
      if (refusal) return refusal;
      try {
        await this.managed.recall(parentArtifactDir, requestedName, entry.sessionFile);
      } catch (error) {
        if (!(error instanceof RunOwnershipError)) throw error;
        return { error: error.message };
      }
    }

    // A name that matches a currently-running subagent always steers it.
    const runningMatch = Array.from(this.running.values()).find((r) => r.name === requestedName);
    if (runningMatch) {
      // The registry can disappear while a live handle remains in memory.
      return familyRefusal(runningMatch.sessionFile) ?? this.steer(requestedName, message);
    }

    // ── Resume a finished session by name ──
    if (!entry) {
      const known = Object.keys(readNameRegistry(parentArtifactDir));
      return {
        error:
          `No subagent named "${requestedName}" in this session. ` +
          (known.length > 0
            ? `Known subagents: ${known.join(", ")}.`
            : "No subagents have been spawned in this session yet."),
      };
    }

    const sessionPath = entry.sessionFile;
    if (!sessionPath || !existsSync(sessionPath)) {
      return {
        error:
          `Subagent "${requestedName}" is registered but its session file is gone ` +
          `(${sessionPath}). It cannot be resumed. Spawn a fresh subagent instead.`,
      };
    }

    // Reconstruct the sandbox from the snapshot written at spawn time.
    // Without it we cannot safely resume: relaunching bare would load every
    // global extension + the full toolset. Refuse rather than escalate.
    const loadout = readSubagentLoadout(sessionPath);
    if (!loadout) {
      return {
        error:
          `Cannot safely resume "${requestedName}": no sandbox snapshot found for this session ` +
          `(it predates sandboxed resume, or its .loadout.json sidecar was removed). ` +
          `Resuming would relaunch with all global extensions and the full toolset, so this is refused. ` +
          `Re-run the task as a fresh subagent instead.`,
      };
    }

    const sessionId = entry.sessionId ?? getSessionId(sessionPath) ?? requestedName;
    const id = runId();
    let running: RunningSubagent;
    try {
      running = await this.launchRun(
        {
          id,
          name: requestedName, // identity preservation: the resumed run reclaims its name
          task: message,
          agent: loadout.agent ?? undefined,
          startTime: Date.now(),
          sessionFile: sessionPath,
          parentArtifactDir,
          // Follow-ups are autonomous even when the initial run was user-driven.
          interactive: false,
        },
        {
          kind: "resume",
          sessionId,
          completedLegacyRun: completedLegacyRun(
            ctx,
            parentArtifactDir,
            requestedName,
            sessionPath,
          ),
        },
        (running) => this.deps.childLaunch.prepare({ kind: "resume", loadout }, running),
      );
    } catch (error) {
      if (!(error instanceof RunOwnershipError)) throw error;
      return { error: error.message };
    }
    return {
      status: "started",
      id,
      name: requestedName,
      sessionId,
      sessionFile: sessionPath,
      launchScriptFile: running.launchScriptFile,
    };
  }

  /**
   * Type a follow-up message into a running subagent's live pane. Newlines are
   * collapsed to spaces because each newline submits a turn in the child's TUI
   * editor; a multi-line message would otherwise fire as several partial turns.
   */
  steer(name: string, message: string | undefined): MessageOutcome {
    const text = message?.trim();
    if (!text) return { error: "`message` is required to steer a running subagent." };

    const resolved = this.findRunning(name ?? "");
    if ("error" in resolved) return { error: resolved.error };

    const running = resolved.running;
    const now = Date.now();
    this.deps.monitor.observe(running, now);
    try {
      this.send(running.surface, text.replace(/\s*\n\s*/g, " "));
    } catch (error: any) {
      return {
        error:
          `Failed to deliver message to subagent "${running.name}" via tmux: ` +
          `${error?.message ?? String(error)}`,
        id: running.id,
        name: running.name,
      };
    }
    this.deps.monitor.messageDelivered(running, now);
    this.deps.refresh(false);
    return { status: "steered", id: running.id, name: running.name };
  }

  /** Visible agent definitions and the models usable as overrides. */
  async list(ctx: Partial<RunContext>): Promise<{
    agents: ListedAgentDefinition[];
    models: ReturnType<typeof listChildModels> | null;
  }> {
    const agents = this.deps.catalog.listVisible();
    let models: ReturnType<typeof listChildModels> | null = null;
    try {
      const available = await ctx?.modelRegistry?.getAvailable();
      if (available?.length) {
        models = listChildModels(
          parentModel(ctx ?? {}),
          available,
          ctx?.scopedModels?.map((entry) => entry.model),
        );
      }
    } catch {
      // Listing is best-effort; spawn-time validation remains authoritative.
    }
    return { agents, models };
  }

  /**
   * Rebuild supervision only from this session's durable registry, never from
   * a global pane/session scan. Recall does not relaunch the child process.
   */
  async recallAll(ctx: Pick<RunContext, "sessionManager">, warn: (message: string) => void) {
    const artifactDir = artifactDirOf(ctx);
    for (const [name, entry] of Object.entries(readNameRegistry(artifactDir))) {
      try {
        if (typeof entry?.sessionFile !== "string") continue;
        await this.managed.recall(artifactDir, name, entry.sessionFile);
      } catch (error) {
        warn(error instanceof Error ? error.message : String(error));
      }
    }
  }

  /** Dispose supervision without surrendering children's writer claims. */
  dispose(): void {
    this.managed.dispose();
  }

  /** Prepare an initial Subagent session and its loadout. */
  private async launchInitial(
    request: SpawnRequest & { agent: string; name: string },
    ctx: RunContext,
  ): Promise<RunningSubagent> {
    const startTime = Date.now();
    const id = runId();

    const agentDefs = this.deps.catalog.loadProfile(request.agent);
    const { effectiveCwd, localAgentDir, effectiveAgentDir } = resolveSubagentPaths(
      request,
      agentDefs,
    );
    const childModel = await resolveChildModel({
      parent: parentModel(ctx),
      requested: request.model,
      thinking: request.thinking,
      profile: agentDefs,
      sharedAgentDir: resolve(effectiveAgentDir) === resolve(agentConfigDir()),
      available: async () => (await ctx.modelRegistry?.getAvailable()) ?? [],
      scoped: ctx.scopedModels?.map((entry) => entry.model),
    });
    if ("error" in childModel) throw new Error(childModel.error);
    const { model, thinking } = childModel;

    const sessionFile = ctx.sessionManager.getSessionFile();
    if (!sessionFile) throw new Error("No session file");
    const artifactDir = artifactDirOf(ctx);
    const targetCwdForSession = effectiveCwd ?? ctx.cwd;
    const sessionDir = getDefaultSessionDirFor(targetCwdForSession, effectiveAgentDir);

    // A deterministic session file per subagent avoids races when several
    // agents launch simultaneously — each knows exactly which file is theirs.
    const timestamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 23) + "Z";
    const uuid = [
      id,
      Math.random().toString(16).slice(2, 10),
      Math.random().toString(16).slice(2, 10),
      Math.random().toString(16).slice(2, 6),
    ].join("-");
    const subagentSessionFile = join(sessionDir, `${timestamp}_${uuid}.jsonl`);

    const sessionMode = agentDefs?.sessionMode ?? "standalone";
    if (sessionMode !== "standalone") {
      seedSubagentSessionFile({
        mode: sessionMode,
        parentSessionFile: sessionFile,
        childSessionFile: subagentSessionFile,
        childCwd: targetCwdForSession,
      });
    }

    return this.launchRun(
      {
        id,
        name: request.name,
        task: request.task,
        agent: request.agent,
        startTime,
        sessionFile: subagentSessionFile,
        parentArtifactDir: artifactDir,
        interactive: resolveEffectiveInteractive(agentDefs),
        cli: agentDefs?.cli,
      },
      { kind: "initial" },
      (running) =>
        this.deps.childLaunch.prepare(
          {
            kind: "initial",
            profile: agentDefs,
            model,
            thinking,
            cwd: effectiveCwd,
            agentDir:
              localAgentDir && existsSync(localAgentDir)
                ? localAgentDir
                : (process.env.PI_CODING_AGENT_DIR ?? null),
          },
          running,
        ),
      // Persist the handle before supervision; registration failures also clean up.
      (running) =>
        registerName(artifactDir, running.name, {
          sessionFile: running.sessionFile,
          sessionId: getSessionId(running.sessionFile),
        }),
    );
  }

  /** The one launch path for initial and resumed runs. */
  private launchRun(
    run: {
      id: string;
      name: string;
      task: string;
      agent?: string;
      startTime: number;
      sessionFile: string;
      parentArtifactDir: string;
      interactive: boolean;
      cli?: string;
    },
    policy: Parameters<ManagedRuns["launch"]>[1],
    prepare: Parameters<ManagedRuns["launch"]>[2],
    register?: Parameters<ManagedRuns["launch"]>[3],
  ): Promise<RunningSubagent> {
    const { cli, ...base } = run;
    const activityFile = getSubagentActivityFile(run.parentArtifactDir, run.id);
    mkdirSync(dirname(activityFile), { recursive: true });
    const claude = cli === "claude";
    return this.managed.launch(
      {
        ...base,
        ...(claude ? { cli, sentinelFile: `/tmp/pi-claude-${run.id}-done` } : { activityFile }),
        statusState: createStatusState({
          source: claude ? "claude" : "pi",
          startTimeMs: run.startTime,
        }),
      },
      policy,
      prepare,
      register,
    );
  }

  /**
   * Detect an `ask_question` signal from a still-running subagent and notify the
   * orchestrator without ending the subagent. Each subagent has its own
   * `${sessionFile}.ask` file and its own watcher, so parallel questions from
   * multiple subagents are delivered independently. The file is deleted after
   * delivery so it fires once per question (a subagent may ask again later).
   */
  private deliverPendingQuestion(running: RunningSubagent): void {
    const askFile = `${running.sessionFile}.ask`;
    let payload: any = null;
    try {
      if (!existsSync(askFile)) return;
      payload = JSON.parse(readFileSync(askFile, "utf-8"));
    } catch {
      // Malformed/partway-written file — drop it and move on.
    }
    try {
      unlinkSync(askFile);
    } catch {}
    if (!payload?.question) return;

    const name = running.name; // unique per session (deduped at spawn) — targets the reply
    const sessionId = existsSync(running.sessionFile) ? getSessionId(running.sessionFile) : null;
    const elapsed = Math.floor((Date.now() - running.startTime) / 1000);
    const replyHint = `\n\nReply with subagent_message({ name: "${name}", message: "…" }) — the same name works whether it is still running or has since exited. It stays open until you reply.`;

    this.pi?.sendMessage(
      {
        customType: "subagent_question",
        content: `Sub-agent "${name}" asks (${formatElapsed(elapsed)}):\n\n${payload.question}${replyHint}`,
        display: true,
        details: {
          name,
          agent: running.agent,
          question: payload.question,
          ...(sessionId ? { sessionId } : {}),
        },
      },
      { triggerTurn: true, deliverAs: "steer" },
    );
  }
}
