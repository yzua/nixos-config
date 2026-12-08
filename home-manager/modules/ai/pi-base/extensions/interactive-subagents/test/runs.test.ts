import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { AgentCatalog } from "../pi-extension/subagents/agent-catalog.ts";
import { ChildLaunch } from "../pi-extension/subagents/child-launch.ts";
import { presentResult, resultBody } from "../pi-extension/subagents/presentation.ts";
import { SubagentRuns, type RunContext } from "../pi-extension/subagents/runs.ts";
import { RunStatusMonitor } from "../pi-extension/subagents/status.ts";

function fixture(t: { after(fn: () => void): void }, options: { mux?: boolean } = {}) {
  const root = mkdtempSync(join(tmpdir(), "pi-subagent-runs-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const agents = join(root, "agents");
  mkdirSync(agents);
  writeFileSync(join(agents, "scout.md"), "---\nname: scout\ntools: read\n---\nScout.\n");
  const runs = new SubagentRuns({
    catalog: new AgentCatalog(() => ({
      package: agents,
      global: join(root, "none"),
      project: null,
    })),
    childLaunch: new ChildLaunch(root, () => undefined),
    monitor: new RunStatusMonitor({ lineLimit: 4 }),
    moduleSignal: () => new AbortController().signal,
    refresh() {},
    sendCommand() {
      throw new Error("no mux in this fixture");
    },
    isMuxAvailable: () => options.mux ?? true,
  });
  const ctx: RunContext = {
    cwd: root,
    sessionManager: {
      getSessionFile: () => null,
      getSessionId: () => "parent",
      getSessionDir: () => root,
    },
  };
  return { runs, ctx, root };
}

test("result bodies round-trip through the presentation that wrapped them", () => {
  for (const result of [
    { exitCode: 0, elapsed: 75, summary: "DONE\nsecond line" },
    { exitCode: 2, elapsed: 3, summary: "Sub-agent exited with code 2" },
    { exitCode: 1, elapsed: 14, summary: "ignored", errorMessage: "Overloaded" },
  ]) {
    const content = presentResult(result, "Work.er (1)");
    const body = resultBody(content, { ...result, name: "Work.er (1)" });
    assert.doesNotMatch(body, /Follow up with|Sub-agent "/);
    if (result.errorMessage) {
      assert.match(body, /^Error: Overloaded\n\nThe subagent did not finish successfully\./);
    } else assert.equal(body, result.summary);
  }
  // Text this module did not wrap (e.g. a delivery error) stays whole.
  assert.equal(
    resultBody("Resume error: boom", { name: "W", exitCode: 0, elapsed: 1 }),
    "Resume error: boom",
  );
  assert.equal(
    resultBody(presentResult({ exitCode: 0, elapsed: 1, summary: "S" }, "W"), {
      name: "W",
      exitCode: 0,
    }),
    'Sub-agent "W" completed (1s).\n\nS',
  );
});

test("spawn refuses before launching anything", async (t) => {
  const { runs, ctx } = fixture(t);
  const previous = process.env.PI_SUBAGENT_AGENT;
  t.after(() => {
    if (previous === undefined) delete process.env.PI_SUBAGENT_AGENT;
    else process.env.PI_SUBAGENT_AGENT = previous;
  });
  process.env.PI_SUBAGENT_AGENT = "scout";
  assert.deepEqual(await runs.spawn({ agent: "scout", task: "t" }, ctx), {
    error:
      "You are the scout agent — do not start another scout. You were spawned to do this work yourself. Complete the task directly.",
    reason: "self-spawn blocked",
  });
  delete process.env.PI_SUBAGENT_AGENT;
  assert.equal((await runs.spawn({ task: "t" }, ctx)).reason, "agent required");
  const unknown = await runs.spawn({ agent: "wizard", task: "t" }, ctx);
  assert.equal(unknown.reason, "unknown agent");
  assert.match(unknown.error, /Available agents: scout\./);
  assert.deepEqual(await runs.spawn({ agent: "scout", task: "t" }, ctx), {
    error: "Error: no session file. Start pi with a persistent session to use subagents.",
    reason: "no session file",
  });
  assert.deepEqual(runs.reservedNames, []);
  assert.equal(runs.running.size, 0);
  const noMux = fixture(t, { mux: false });
  assert.equal(
    (await noMux.runs.spawn({ agent: "scout", task: "t" }, noMux.ctx)).reason,
    "multiplexer not available",
  );
});

test("message names a known subagent before steering or resuming", async (t) => {
  const { runs, ctx } = fixture(t);
  assert.match((await runs.message("  ", "hi", ctx)).error, /Provide the subagent's `name`/);
  assert.deepEqual(await runs.message("ghost", "hi", ctx), {
    error:
      'No subagent named "ghost" in this session. No subagents have been spawned in this session yet.',
  });
  const noMux = fixture(t, { mux: false });
  assert.equal(
    (await noMux.runs.message("ghost", "hi", noMux.ctx)).reason,
    "multiplexer not available",
  );
});
