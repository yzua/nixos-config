// Register the freepi provider for restricted Pi sub-agents. Children launch
// with --no-extensions, so the freepi plugin extension is not loaded there;
// this shim points the provider at the plugin's loopback server instead and
// carries verified model metadata.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { existsSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { spawn } from "node:child_process";

// Gateway-verified windows (freepi-plugin scripts/probe-context.mjs, 2026-11-26):
// the FreePi gateway refused ~510k-token prompts, but the user asked for the
// advertised 1.05M window on the two enabled models; sessions past ~500k may
// fail upstream until compacted manually. Output is FreePi's 8,192-token
// gateway constant.
const CONTEXT_WINDOWS: Record<string, number> = {
  particle: 400_000,
  "deepseek-v4.1-flash": 1_048_576,
  "glm-5.3-flash": 1_048_576,
  "gpt-oss-20b": 131_072,
  "hy4-flash": 400_000,
  "inkling-2-mini": 400_000,
  "ling-3.0-flash": 262_144,
  "ling-3.1-flash": 400_000,
  "qwen3.7-flash": 400_000,
  "solar-mini-4": 400_000,
};
const MAX_TOKENS = 8_192;
/** Only these models are registered, regardless of what the server exposes. */
const ENABLED = new Set(["deepseek-v4.1-flash", "glm-5.3-flash"]);
const PREFERRED_PORT = Number(process.env.FREPI_PLUGIN_PORT || 8473);
const PORT_ATTEMPTS = 20;
// Pi can be a compiled executable, not an interpreter for serve.mjs.
// The managed bundle replaces this PATH fallback with its pinned Node runtime.
const NODE = "node";
const PLUGIN_DIR =
  process.env.FREPI_PLUGIN_DIR ||
  join(homedir(), ".pi", "agent", "git", "github.com", "dumbzombies", "freepi-plugin");

async function healthyServer(): Promise<number | null> {
  for (let attempt = 0; attempt < PORT_ATTEMPTS; attempt++) {
    const port = PREFERRED_PORT + attempt;
    try {
      const response = await fetch(`http://127.0.0.1:${port}/healthz`, {
        signal: AbortSignal.timeout(500),
      });
      if (response.ok) return port;
    } catch {
      // Nothing healthy on this port; probe the next one.
    }
  }
  return null;
}

/** Reuse a running plugin server, or start the plugin's standalone one. */
async function ensureServer(): Promise<number> {
  const running = await healthyServer();
  if (running !== null) return running;
  const serve = join(PLUGIN_DIR, "scripts", "serve.mjs");
  if (!existsSync(serve)) {
    throw new Error(
      "freepi: no loopback server is running and the freepi-plugin checkout is missing; " +
        "start a pi session with the freepi plugin or set FREPI_PLUGIN_DIR.",
    );
  }
  const server = spawn(NODE, [serve], { detached: true, stdio: "ignore" });
  let startupFailure: string | undefined;
  server.once("error", (error) => {
    startupFailure = `could not launch Node: ${error.message}`;
  });
  server.once("exit", (code, signal) => {
    startupFailure = `standalone server exited (${signal ?? `exit code ${code}`})`;
  });
  server.unref();
  for (let waited = 0; waited < 5_000; waited += 250) {
    await new Promise((resolve) => setTimeout(resolve, 250));
    const port = await healthyServer();
    if (port !== null) return port;
    if (startupFailure) throw new Error(`freepi: ${startupFailure}`);
  }
  throw new Error("freepi: the plugin loopback server did not come up on 127.0.0.1");
}

export default async function (pi: ExtensionAPI) {
  const port = await ensureServer();
  // The server binds before its first catalog refresh lands, so poll briefly.
  let models: {
    id: string;
    name: string;
    reasoning: boolean;
    input: string[];
    cost: { input: number; output: number; cacheRead: number; cacheWrite: number };
    contextWindow: number;
    maxTokens: number;
  }[] = [];
  for (let waited = 0; waited < 6_000; waited += 400) {
    const response = await fetch(`http://127.0.0.1:${port}/v1/models`, {
      signal: AbortSignal.timeout(3_000),
    });
    const catalog = (await response.json()) as { data?: { id: string }[] };
    models = (catalog.data ?? [])
      .filter((model) => model.id in CONTEXT_WINDOWS && ENABLED.has(model.id))
      .map((model) => ({
        id: model.id,
        name: model.id,
        reasoning: true,
        input: ["text"],
        cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
        contextWindow: CONTEXT_WINDOWS[model.id] ?? 400_000,
        maxTokens: MAX_TOKENS,
      }));
    if (models.length > 0) break;
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
  if (models.length === 0) throw new Error("freepi: the loopback server exposes no known models");
  // Mirror the plugin's provider registration: the stored freepi credential in
  // auth.json resolves through oauth.getApiKey, and the server treats only
  // JWT-shaped bearer values as credentials, falling back to its token file.
  pi.registerProvider("freepi", {
    name: "Free Pi",
    baseUrl: `http://127.0.0.1:${port}/v1`,
    api: "openai-completions",
    apiKey: "freepi",
    compat: { supportsDeveloperRole: false },
    oauth: {
      name: "Free Pi (GitHub)",
      getApiKey: (credentials: { access: string }) => credentials.access,
    },
    models,
  });
}
