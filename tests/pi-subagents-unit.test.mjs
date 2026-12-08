// Run: node --test tests/pi-subagents-unit.test.mjs (Node >= 24).
// Every interactive-subagents unit suite in a fresh Node subprocess with the
// closed offline loader and an isolated HOME; no Pi/model/mux CLI runs.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const suites = fileURLToPath(
  new URL("../home-manager/modules/ai/pi-base/extensions/interactive-subagents/test/", import.meta.url),
);
const loader = fileURLToPath(new URL("pi-subagents-recall/loader.mjs", import.meta.url));

test("interactive-subagents unit suites (closed offline loader)", () => {
  const root = mkdtempSync(join(tmpdir(), "pi-subagents-unit-"));
  try {
    const env = Object.fromEntries(Object.entries(process.env).filter(([key]) =>
      !key.startsWith("HERDR_") && !key.startsWith("PI_SUBAGENT") && !["TMUX", "TMUX_PANE", "NODE_OPTIONS", "NODE_TEST_CONTEXT", "PI_PROFILE", "PI_BASE_CHILD_POLICY", "PI_PROVIDER"].includes(key)));
    Object.assign(env, { HOME: root, PI_CODING_AGENT_DIR: join(root, "agent"), PI_RECALL_ROOT: root });
    const files = readdirSync(suites).filter((name) => name.endsWith(".test.ts") || name === "test.ts").sort();
    assert.ok(files.length > 1, "expected unit suites");
    const run = spawnSync(process.execPath, [
      "--no-warnings", "--experimental-transform-types", "--loader", loader, "--test",
      ...files.map((name) => join(suites, name)),
    ], { env, cwd: root, encoding: "utf8", timeout: 60000 });
    const output = `${run.stdout}${run.stderr}`;
    assert.equal(run.status, 0, output);
    assert.match(output, /\bfail 0\b/);
  } finally { rmSync(root, { recursive: true, force: true }); }
});
