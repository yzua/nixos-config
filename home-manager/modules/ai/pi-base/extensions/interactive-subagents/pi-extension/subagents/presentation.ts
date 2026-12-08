// Text and widget presentation of Subagent runs; pure functions of run data.
import { truncateToWidth, visibleWidth } from "@mariozechner/pi-tui";
import type { RunningSubagent, SubagentResult } from "./managed-run.ts";
import type { SessionStats } from "./session.ts";
import type { StatusSnapshot } from "./status.ts";

export function formatElapsed(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}m ${s}s`;
}

/** Compact token count: 850, 3.2k, 45k. */
export function formatTokens(n: number): string {
  return n < 1000
    ? String(n)
    : n < 10000
      ? `${(n / 1000).toFixed(1)}k`
      : `${Math.round(n / 1000)}k`;
}

/**
 * Known context-window sizes by model id substring, used for the context-usage
 * gauge. Unknown models fall back to a window-less "Nk ctx" label.
 */
export function contextWindowFor(model: string | null | undefined): number | undefined {
  if (!model) return undefined;
  const m = model.toLowerCase();
  if (m.includes("claude")) return 200_000;
  if (m.includes("gpt-4.1") || m.includes("gpt-4o")) return 128_000;
  if (m.includes("gemini")) return 1_000_000;
  return undefined;
}

/** Context-usage gauge: "18.0%/200k" when window known, else "37k ctx". */
export function formatContextUsage(tokens: number, contextWindow: number | undefined): string {
  if (!contextWindow) return `${formatTokens(tokens)} ctx`;
  const pct = (tokens / contextWindow) * 100;
  const maxStr =
    contextWindow >= 1_000_000
      ? `${(contextWindow / 1_000_000).toFixed(1)}M`
      : `${Math.round(contextWindow / 1000)}k`;
  return `${pct.toFixed(1)}%/${maxStr}`;
}

/**
 * Build the dim usage line for a completed subagent, mirroring the format of
 * the in-process subagents extension: "↑in ↓out R… W… $cost · ctx".
 * `theme.fg` is applied by the caller; this returns plain segments joined.
 */
export function formatUsageSegments(stats: SessionStats): string[] {
  const segs: string[] = [];
  if (stats.inputTokens) segs.push(`↑${formatTokens(stats.inputTokens)}`);
  if (stats.outputTokens) segs.push(`↓${formatTokens(stats.outputTokens)}`);
  if (stats.cacheReadTokens) segs.push(`R${formatTokens(stats.cacheReadTokens)}`);
  if (stats.cacheWriteTokens) segs.push(`W${formatTokens(stats.cacheWriteTokens)}`);
  if (stats.cost) segs.push(`$${stats.cost.toFixed(3)}`);
  return segs;
}

// ── Result messages ──

type ResultFacts = Pick<SubagentResult, "exitCode" | "elapsed" | "errorMessage">;

function resultHeadline(result: ResultFacts, name: string): string {
  if (result.errorMessage)
    return `Sub-agent "${name}" failed after ${formatElapsed(result.elapsed)}.`;
  return result.exitCode !== 0
    ? `Sub-agent "${name}" failed (exit code ${result.exitCode}).`
    : `Sub-agent "${name}" completed (${formatElapsed(result.elapsed)}).`;
}

// Name is the persistent handle: the same name steers a running subagent or
// resumes a finished one, so follow-ups always reference it.
const followUp = (name: string) =>
  `\n\nFollow up with subagent_message({ name: "${name}", message: "…" })`;

/** The result text the parent model receives when a run finishes. */
export function presentResult(
  result: Pick<SubagentResult, "exitCode" | "elapsed" | "summary" | "errorMessage">,
  name: string,
): string {
  // Surface provider errors and lost panes as failures, preserving the
  // specific cause so the orchestrator can decide how to continue.
  const body = result.errorMessage
    ? `Error: ${result.errorMessage}\n\n` +
      "The subagent did not finish successfully. You can retry by spawning a new " +
      "subagent or resume the session with subagent_message."
    : result.summary;
  return `${resultHeadline(result, name)}\n\n${body}${followUp(name)}`;
}

/** The body of a result message, without the headline and follow-up hint
 * that {@link presentResult} wrapped around it. Other text is kept whole. */
export function resultBody(
  content: string,
  details: { name: string; exitCode: number; elapsed?: number; errorMessage?: string },
): string {
  let body = content;
  const hint = followUp(details.name);
  if (body.endsWith(hint)) body = body.slice(0, -hint.length);
  if (details.elapsed != null) {
    const headline = `${resultHeadline({ ...details, elapsed: details.elapsed }, details.name)}\n\n`;
    if (body.startsWith(headline)) body = body.slice(headline.length);
  }
  return body;
}

// ── Widget ──

/** ANSI colors for widget status icons (raw, since the widget bypasses theme). */
const ICON_YELLOW = "\x1b[38;2;214;181;94m";
const ICON_RED = "\x1b[38;2;224;108;117m";
const ICON_DIM = "\x1b[38;2;128;128;128m";
const ACCENT = "\x1b[38;2;77;163;255m";
const RST = "\x1b[0m";

/** Map a live status kind to a colored single-char icon for the widget. */
export function widgetIcon(kind: StatusSnapshot["kind"]): string {
  switch (kind) {
    case "active":
    case "running":
      return `${ICON_YELLOW}⟳${RST}`;
    case "stalled":
      return `${ICON_RED}⟳${RST}`;
    default:
      return `${ICON_DIM}○${RST}`;
  }
}

export function formatWidgetRightLabel(snapshot: StatusSnapshot): string {
  if (snapshot.kind === "starting") return " starting… ";
  if (snapshot.kind === "running") return ` running ${snapshot.elapsedText} `;
  if (snapshot.kind === "active") {
    const label = snapshot.activityLabel ?? snapshot.activeScope;
    const duration = snapshot.activeDurationText ? ` ${snapshot.activeDurationText}` : "";
    return label ? ` active · ${label}${duration} ` : " active ";
  }
  if (snapshot.kind === "waiting") {
    const duration = snapshot.waitingDurationText ? ` ${snapshot.waitingDurationText}` : "";
    const detail = snapshot.statusLabel ? ` · ${snapshot.statusLabel}` : "";
    return ` waiting${duration}${detail} `;
  }

  const detail = snapshot.statusLabel ? ` · ${snapshot.statusLabel}` : "";
  const duration = snapshot.snapshotProblemText ? ` ${snapshot.snapshotProblemText}` : "";
  return ` stalled${detail}${duration} `;
}

function formatElapsedMMSS(startTime: number): string {
  const seconds = Math.floor((Date.now() - startTime) / 1000);
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

/**
 * Build a bordered content line: │left          right│
 * Left content is truncated if needed, right is preserved, padded to fill width.
 */
export function borderLine(left: string, right: string, width: number): string {
  if (width <= 0) return "";
  if (width === 1) return `${ACCENT}│${RST}`;

  // width = total visible chars for the whole line including │ and │
  const contentWidth = Math.max(0, width - 2); // space inside the two │ chars
  const rightVis = visibleWidth(right);

  // If the status chunk alone is too wide, prefer preserving it in compact form
  // rather than overflowing the terminal.
  if (rightVis >= contentWidth) {
    const truncRight = truncateToWidth(right, contentWidth);
    const rightPad = Math.max(0, contentWidth - visibleWidth(truncRight));
    return `${ACCENT}│${RST}${truncRight}${" ".repeat(rightPad)}${ACCENT}│${RST}`;
  }

  const maxLeft = Math.max(0, contentWidth - rightVis);
  const truncLeft = truncateToWidth(left, maxLeft);
  const leftVis = visibleWidth(truncLeft);
  const pad = Math.max(0, contentWidth - leftVis - rightVis);
  return `${ACCENT}│${RST}${truncLeft}${" ".repeat(pad)}${right}${ACCENT}│${RST}`;
}

/**
 * Build the bordered top line: ╭─ Title ──── info ─╮
 * All chars are accounted for within `width`.
 */
function borderTop(title: string, info: string, width: number): string {
  if (width <= 0) return "";
  if (width === 1) return `${ACCENT}╭${RST}`;

  const inner = Math.max(0, width - 2); // inside ╭ and ╮
  const titlePart = `─ ${title} `;
  const infoPart = ` ${info} ─`;
  const fillLen = Math.max(0, inner - titlePart.length - infoPart.length);
  const fill = "─".repeat(fillLen);
  const content = `${titlePart}${fill}${infoPart}`.slice(0, inner).padEnd(inner, "─");
  return `${ACCENT}╭${content}╮${RST}`;
}

/** Build the bordered bottom line: ╰──────────────────╯ */
function borderBottom(width: number): string {
  if (width <= 0) return "";
  if (width === 1) return `${ACCENT}╰${RST}`;

  const inner = Math.max(0, width - 2);
  return `${ACCENT}╰${"─".repeat(inner)}╯${RST}`;
}

/** Widget lines for running subagents; status labels only when status is enabled. */
export function renderSubagentWidgetLines(
  agents: RunningSubagent[],
  width: number,
  snapshot: (agent: RunningSubagent) => StatusSnapshot,
  statusEnabled: boolean,
): string[] {
  const lines: string[] = [borderTop("Subagents", `${agents.length} running`, width)];

  for (const agent of agents) {
    const elapsed = formatElapsedMMSS(agent.startTime);
    const agentTag = agent.agent ? ` (${agent.agent})` : "";
    const status = snapshot(agent);
    const icon = widgetIcon(status.kind);
    const left = ` ${icon} ${elapsed}  ${agent.name}${agentTag} `;
    const right = statusEnabled
      ? formatWidgetRightLabel(status)
      : agent.cli === "claude"
        ? " running… "
        : " starting… ";

    lines.push(borderLine(left, right, width));
  }

  lines.push(borderBottom(width));
  return lines;
}
