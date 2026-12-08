// Preserve explicit-load parent policy and worker history across launches and resumes.
// The launcher builds this policy from the profile spec (pi-base/profile-spec.nix).
import { isAbsolute } from "node:path";

export interface ProfilePolicy {
  /** An explicit-load profile name; native coding never carries a policy. */
  profile: string;
  pi: string;
  agentDir: string;
  sessions: string;
  instructions: string[];
  skills: string[];
  extensions: string[];
  /** Default worker tool allowlist. Absent in snapshots saved before profile specs. */
  tools?: string[];
  /** Tools already provided by `extensions`, so no per-tool extension is added. */
  extensionTools?: string[];
  /** Discovery-suppression flags for workers. */
  flags?: string[];
  /** Domain helper environment the runner unsets before starting a worker. */
  scrubEnv?: string[];
}

const NATIVE_PROFILE = "pi-coding";

/** Values replayed for policies saved before the spec carried them; never extend these. */
const PRE_SPEC_POLICY: Required<
  Pick<ProfilePolicy, "tools" | "extensionTools" | "flags" | "scrubEnv">
> = {
  tools: [
    "read",
    "bash",
    "edit",
    "write",
    "grep",
    "find",
    "ls",
    "ask_user_question",
    "web_search",
    "web_fetch",
    "subagent",
    "subagent_message",
    "subagents_list",
    "ask_question",
  ],
  extensionTools: [
    "ask_user_question",
    "web_search",
    "web_fetch",
    "subagent",
    "subagent_message",
    "subagents_list",
  ],
  flags: [
    "--no-context-files",
    "--no-skills",
    "--no-prompt-templates",
    "--no-themes",
    "--offline",
    "--no-mcp",
  ],
  scrubEnv: [
    "PI_RE_CONFIG",
    "PI_RE_CHILD",
    "PI_RE_CHILD_SESSION_DIR",
    "PI_RE_RESEARCH",
    "PI_RE_RESEARCH_ROOT",
  ],
};

const isStrings = (value: unknown) =>
  Array.isArray(value) && value.every((item) => typeof item === "string" && item.length > 0);

export function isProfilePolicy(value: unknown): value is ProfilePolicy {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const v = value as Record<string, unknown>;
  const path = (value: unknown) => typeof value === "string" && isAbsolute(value);
  return (
    typeof v.profile === "string" &&
    /^pi-[a-z0-9-]+$/.test(v.profile) &&
    v.profile !== NATIVE_PROFILE &&
    [v.pi, v.agentDir, v.sessions].every(path) &&
    [v.instructions, v.skills, v.extensions].every(
      (values) => Array.isArray(values) && values.every(path),
    ) &&
    [v.tools, v.extensionTools, v.flags, v.scrubEnv].every(
      (values) => values === undefined || isStrings(values),
    ) &&
    // Both are interpolated into the worker's shell command without quoting.
    (v.flags === undefined || (v.flags as string[]).every((flag) => /^--[a-z-]+$/.test(flag))) &&
    (v.scrubEnv === undefined ||
      (v.scrubEnv as string[]).every((name) => /^[A-Za-z_][A-Za-z0-9_]*$/.test(name)))
  );
}

export function currentProfilePolicy(): ProfilePolicy | null {
  const raw = process.env.PI_BASE_CHILD_POLICY;
  if (!raw) {
    const profile = process.env.PI_PROFILE;
    if (profile && profile !== NATIVE_PROFILE) {
      throw new Error("Explicit-load profile is missing its shared subagent policy");
    }
    return null; // Historical coding roles keep native behavior.
  }
  const policy = JSON.parse(raw);
  if (!isProfilePolicy(policy)) throw new Error("Invalid shared subagent profile policy");
  return policy;
}

export const childTools = (policy: ProfilePolicy) => policy.tools ?? PRE_SPEC_POLICY.tools;
export const extensionTools = (policy: ProfilePolicy) =>
  new Set(policy.extensionTools ?? PRE_SPEC_POLICY.extensionTools);
export const childFlags = (policy: ProfilePolicy) => policy.flags ?? PRE_SPEC_POLICY.flags;

/** `env -u ...` prefix that keeps domain helper identity out of a worker's shell. */
export function scrubCommand(policy: ProfilePolicy): string {
  // isProfilePolicy admits only plain variable names, so they need no quoting.
  const names = policy.scrubEnv ?? PRE_SPEC_POLICY.scrubEnv;
  return names.length ? `env ${names.map((name) => `-u ${name}`).join(" ")} ` : "";
}
