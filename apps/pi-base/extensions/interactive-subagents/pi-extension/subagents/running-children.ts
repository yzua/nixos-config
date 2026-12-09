// Live count of this session's in-flight child runs, shared between the
// spawning tools (index.ts) and the child-side extension (subagent-done.ts).
// Pi may load the two extension files as separate module instances, so the
// count lives in a process-global slot rather than module state.
const SLOT = Symbol.for("pi-subagents/running-children-count");

/** Publish the live count; the latest loaded spawning runtime wins. */
export function publishRunningChildren(count: () => number): void {
  (globalThis as any)[SLOT] = count;
}

/** Children still in flight, or 0 when no spawning tools are loaded. */
export function runningChildrenCount(): number {
  const fn = (globalThis as any)[SLOT];
  if (typeof fn !== "function") return 0;
  try {
    const n = fn();
    return typeof n === "number" && n > 0 ? n : 0;
  } catch {
    return 0;
  }
}
