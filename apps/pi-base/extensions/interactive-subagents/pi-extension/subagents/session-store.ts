// Sidecar files beside a Subagent session file: every path, on-disk format,
// validation and write. On-disk formats are shared with existing sessions;
// change them only together with a migration for sessions already on disk.
import { randomUUID } from "node:crypto";
import * as nodeFs from "node:fs";
import { dirname, resolve } from "node:path";
import { isHerdrSurface } from "./herdr.ts";
import type { RunningSubagent } from "./managed-run.ts";
import { isProfilePolicy, type ProfilePolicy } from "./profile-policy.ts";

export const SIDECARS = {
  /** Resolved Subagent loadout, replayed by resumes. */
  loadout: ".loadout.json",
  /** The writer process's lease (written by the child itself). */
  writer: ".writer.json",
  /** Child-reported completion/error, consumed by supervision. */
  exit: ".exit",
  /** Durable ownership claim of the supervising parent (v2). */
  owner: ".owner.json",
  /** Cross-process ownership lock (a directory). */
  lock: ".owner.lock",
  /** Provenance marker: this session was ever launched under v2 ownership. */
  ownerV2: ".owner-v2",
  /** A pending `ask_question`, consumed once by the parent. */
  ask: ".ask",
} as const;
export type Sidecar = keyof typeof SIDECARS;

/** The filesystem operations the store needs; tests may supply an in-memory one. */
export interface StoreFs {
  existsSync(path: string): boolean;
  readFileSync(path: string, encoding: "utf8"): string;
  writeFileSync(path: string, data: string, options?: { flag?: string }): void;
  renameSync(from: string, to: string): void;
  unlinkSync(path: string): void;
  mkdirSync(path: string, options?: { recursive?: boolean }): unknown;
  rmdirSync(path: string): void;
}

/**
 * A snapshot of everything needed to reconstruct a subagent's sandbox when its
 * session is later resumed. Resume replays this exact snapshot so the
 * reincarnated process gets the same `--no-extensions` + `--tools` restriction,
 * model, identity, spawn whitelist, cwd, and config dir it originally ran with —
 * instead of falling back to pi's default (all global extensions + full
 * toolset). Storing the resolved loadout keeps resume faithful even if the
 * agent definition is later edited, moved, or deleted.
 */
export interface SubagentLoadout {
  /** Explicit-load origin; absent in historical native coding loadouts. */
  profilePolicy?: ProfilePolicy;
  /** Agent profile name (for PI_SUBAGENT_AGENT); null for agentless spawns. */
  agent: string | null;
  /** The `--tools` allowlist string, or null when the spawn was unrestricted. */
  toolAllowlist: string | null;
  /** Qualified model pinned at spawn; null only in historical/unknown-parent loadouts. */
  model: string | null;
  /** Thinking level passed as `--thinking`, or null. */
  thinking: string | null;
  /** How the identity text was applied: append/replace, or null. */
  systemPromptMode: "append" | "replace" | null;
  /** The system-prompt/identity text, only when it lived in the system prompt. */
  identity: string | null;
  /** Agents this subagent was allowed to spawn (for PI_SUBAGENT_ALLOWED). */
  spawnable: string[] | null;
  /** Whether the agent auto-exits (informational; resume forces autonomous). */
  autoExit: boolean;
  /** Working directory the subagent ran in, or null. */
  cwd: string | null;
  /** PI_CODING_AGENT_DIR the subagent resolved config/extensions from, or null. */
  agentDir: string | null;
}

/** Validate durable sandbox metadata before trusting it for recall or resume. */
export function isSubagentLoadout(value: unknown): value is SubagentLoadout {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const v = value as Record<string, unknown>;
  const nullableString = (key: string) => v[key] === null || typeof v[key] === "string";
  return (
    ["agent", "toolAllowlist", "model", "thinking", "identity", "cwd", "agentDir"].every(
      nullableString,
    ) &&
    (v.systemPromptMode === null ||
      v.systemPromptMode === "append" ||
      v.systemPromptMode === "replace") &&
    (v.spawnable === null ||
      (Array.isArray(v.spawnable) && v.spawnable.every((a) => typeof a === "string"))) &&
    typeof v.autoExit === "boolean" &&
    (v.profilePolicy === undefined || isProfilePolicy(v.profilePolicy))
  );
}

export type ResultPolicy =
  | { kind: "initial" }
  | {
      kind: "resume";
      entryCountBefore: number;
      sessionId: string;
    };

export type SessionOwner = {
  version: 2;
  /** Writer identity, unchanged when supervision is recalled. */
  token: string;
  /** Fences obsolete watchers, including ones with a terminal read in flight. */
  supervisor: string;
  sessionFile: string;
  surface: string;
  mux: string;
  run: Omit<RunningSubagent, "abortController">;
  policy: ResultPolicy;
  loadout: SubagentLoadout | null;
  delivered: boolean;
  /** A crash around dispatch is unknown, not a shell safe to steer. */
  phase: "prepared" | "dispatched";
};

/** A v2 ownership claim for exactly this session, or false. */
function isSessionOwner(owner: any, sessionFile: string): owner is SessionOwner {
  return !(
    owner?.version !== 2 ||
    typeof owner.token !== "string" ||
    !owner.token ||
    owner.sessionFile !== sessionFile ||
    typeof owner.surface !== "string" ||
    !(/^%\d+$/.test(owner.surface) || isHerdrSurface(owner.surface)) ||
    typeof owner.mux !== "string" ||
    !/^(?:herdr:.+:\d+:\d+:\d+|\/[^,]+,\d+:\d+:\d+:\d+)$/.test(owner.mux) ||
    typeof owner.supervisor !== "string" ||
    !owner.supervisor ||
    typeof owner.delivered !== "boolean" ||
    !(owner.phase === "prepared" || owner.phase === "dispatched") ||
    !owner.run ||
    Array.isArray(owner.run) ||
    owner.run.sessionFile !== owner.sessionFile ||
    owner.run.surface !== owner.surface ||
    typeof owner.run.parentArtifactDir !== "string" ||
    resolve(owner.run.parentArtifactDir) !== owner.run.parentArtifactDir ||
    typeof owner.run.id !== "string" ||
    !owner.run.id ||
    typeof owner.run.name !== "string" ||
    !owner.run.name ||
    typeof owner.run.task !== "string" ||
    !Number.isFinite(owner.run.startTime) ||
    owner.run.startTime < 0 ||
    typeof owner.run.interactive !== "boolean" ||
    !["agent", "launchScriptFile", "activityFile", "sentinelFile", "cli"].every(
      (key) => owner.run[key] === undefined || typeof owner.run[key] === "string",
    ) ||
    !(owner.run.cli === undefined || owner.run.cli === "claude") ||
    !(owner.run.cli === "claude" ? owner.run.sentinelFile : owner.run.activityFile) ||
    !owner.run.statusState ||
    Array.isArray(owner.run.statusState) ||
    owner.run.statusState.source !== (owner.run.cli === "claude" ? "claude" : "pi") ||
    owner.run.statusState.startTimeMs !== owner.run.startTime ||
    !["starting", "active", "waiting", "stalled", "running"].includes(
      owner.run.statusState.currentKind,
    ) ||
    !owner.policy ||
    !(
      owner.policy.kind === "initial" ||
      (owner.policy.kind === "resume" &&
        typeof owner.policy.sessionId === "string" &&
        !!owner.policy.sessionId &&
        Number.isInteger(owner.policy.entryCountBefore) &&
        owner.policy.entryCountBefore >= 0)
    ) ||
    !(owner.run.cli === "claude" ? owner.loadout === null : isSubagentLoadout(owner.loadout))
  );
}

export interface SubagentWriterLease {
  version: 1;
  sessionFile: string;
  runningChildId: string;
  token: string;
  pid: number;
  startTime: string;
  machineId: string;
  bootId: string;
  pidNamespace: string;
}

export const BOOT_ID_PATTERN = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/;

/** A well-formed lease for this session, run and writer token, or false. */
function isWriterLease(
  lease: any,
  sessionFile: string,
  runningChildId: string,
  token: string,
): lease is SubagentWriterLease {
  return !(
    lease?.version !== 1 ||
    lease.sessionFile !== sessionFile ||
    lease.runningChildId !== runningChildId ||
    lease.token !== token ||
    !Number.isSafeInteger(lease.pid) ||
    lease.pid <= 0 ||
    typeof lease.startTime !== "string" ||
    !/^\d+$/.test(lease.startTime) ||
    typeof lease.machineId !== "string" ||
    !/^[a-f0-9]{32}$/.test(lease.machineId) ||
    typeof lease.bootId !== "string" ||
    !BOOT_ID_PATTERN.test(lease.bootId) ||
    typeof lease.pidNamespace !== "string" ||
    !/^pid:\[\d+\]$/.test(lease.pidNamespace)
  );
}

/** Completion reported by the child: done, or an error with its message. */
export type SubagentExit = { type: "done" } | { type: "error"; errorMessage: string };

export interface SubagentQuestion {
  name: string;
  agent: string;
  question: string;
}

const isMissing = (error: unknown) => (error as NodeJS.ErrnoException)?.code === "ENOENT";

/** The sidecars of one Subagent session file. */
export class SubagentSessionStore {
  /** Absolute session file path; every sidecar is this path plus a suffix. */
  readonly sessionFile: string;

  constructor(
    sessionFile: string,
    private readonly fs: StoreFs = nodeFs,
  ) {
    this.sessionFile = resolve(sessionFile);
  }

  path(sidecar: Sidecar): string {
    return `${this.sessionFile}${SIDECARS[sidecar]}`;
  }

  exists(sidecar: Sidecar): boolean {
    return this.fs.existsSync(this.path(sidecar));
  }

  remove(sidecar: Sidecar): void {
    if (this.exists(sidecar)) this.fs.unlinkSync(this.path(sidecar));
  }

  /** Parsed JSON, undefined when missing; malformed content throws. */
  private read(sidecar: Sidecar): unknown {
    let text: string;
    try {
      text = this.fs.readFileSync(this.path(sidecar), "utf8");
    } catch (error) {
      if (isMissing(error)) return undefined;
      throw error;
    }
    return JSON.parse(text);
  }

  /** Replace a sidecar atomically: readers see the old or the new file whole. */
  private write(sidecar: Sidecar, value: unknown): void {
    const file = this.path(sidecar);
    const tmp = `${file}.tmp-${randomUUID()}`;
    try {
      this.fs.writeFileSync(tmp, JSON.stringify(value), { flag: "wx" });
      this.fs.renameSync(tmp, file);
    } finally {
      if (this.fs.existsSync(tmp)) this.fs.unlinkSync(tmp);
    }
  }

  // ── Loadout ──

  /** The loadout snapshot, or null if absent or not a valid loadout. */
  readLoadout(): SubagentLoadout | null {
    try {
      const loadout = this.read("loadout");
      return isSubagentLoadout(loadout) ? loadout : null;
    } catch {
      return null;
    }
  }

  writeLoadout(loadout: SubagentLoadout): void {
    try {
      this.write("loadout", loadout);
    } catch {
      // Best-effort: a missing snapshot only means resume will refuse, never that
      // it launches unrestricted.
    }
  }

  // ── Ownership ──

  /**
   * Serialize inspection and replacement across runtimes AND processes. A crash
   * during launch leaves an unknown lock; throws when busy. The release never
   * throws: a leftover lock stays fail-closed.
   */
  lock(): () => void {
    const lock = this.path("lock");
    this.fs.mkdirSync(dirname(lock), { recursive: true });
    this.fs.mkdirSync(lock);
    return () => {
      try {
        this.fs.rmdirSync(lock);
      } catch {
        // Cleanup failure must not reject supervision or prevent delivery.
      }
    };
  }

  /** The ownership claim; undefined when missing, throws when corrupt or foreign. */
  readOwner(): SessionOwner | undefined {
    const owner = this.read("owner");
    if (owner === undefined) return undefined;
    if (!isSessionOwner(owner, this.sessionFile)) throw new Error("invalid owner");
    return owner;
  }

  /** Persist a new claim; refuses to replace an existing one. */
  createOwner(owner: SessionOwner): void {
    this.fs.writeFileSync(this.path("owner"), JSON.stringify(owner), { flag: "wx" });
    // Retain protocol provenance even if ownership is later missing/corrupt;
    // old completed-run migration must never excuse a missing modern claim.
    if (!this.exists("ownerV2")) {
      this.fs.writeFileSync(this.path("ownerV2"), "2\n", { flag: "wx" });
    }
  }

  writeOwner(owner: SessionOwner): void {
    this.write("owner", owner);
  }

  /** Whether this session was ever claimed under v2 ownership. */
  hasOwnershipProvenance(): boolean {
    return this.exists("owner") || this.exists("ownerV2");
  }

  /** Release local metadata of a writer proven to have exited. */
  releaseOwnership(): void {
    for (const sidecar of ["exit", "ask", "writer"] as const) this.remove(sidecar);
    this.fs.unlinkSync(this.path("owner"));
  }

  // ── Writer lease ──

  writeWriterLease(lease: SubagentWriterLease): void {
    this.write("writer", lease);
  }

  /** The lease of this run's writer, or null when missing, corrupt or foreign. */
  readWriterLease(runningChildId: string, token: string): SubagentWriterLease | null {
    try {
      const lease = this.read("writer");
      return isWriterLease(lease, this.sessionFile, runningChildId, token) ? lease : null;
    } catch {
      return null;
    }
  }

  // ── Child signals ──

  writeExit(exit: SubagentExit & { stopReason?: string }): void {
    this.write("exit", exit);
  }

  /**
   * Consume the child's completion report. A partly written or unreadable file
   * is left for the next poll. A missing error message gets a generic one.
   */
  takeExit(): SubagentExit | undefined {
    let data: any;
    try {
      data = this.read("exit");
    } catch {
      return undefined;
    }
    if (data === undefined) return undefined;
    try {
      this.fs.unlinkSync(this.path("exit"));
    } catch {}
    if (data?.type !== "error") return { type: "done" };
    return {
      type: "error",
      errorMessage:
        typeof data.errorMessage === "string" && data.errorMessage.trim() !== ""
          ? data.errorMessage
          : "Subagent exited with stopReason=error (no errorMessage in sidecar).",
    };
  }

  writeQuestion(question: SubagentQuestion): void {
    this.write("ask", question);
  }

  /** Consume a pending question once; malformed files are dropped. */
  takeQuestion(): string | null {
    if (!this.exists("ask")) return null;
    let payload: any = null;
    try {
      payload = this.read("ask");
    } catch {
      // Malformed/partway-written file — drop it and move on.
    }
    try {
      this.fs.unlinkSync(this.path("ask"));
    } catch {}
    return payload?.question ? payload.question : null;
  }
}
