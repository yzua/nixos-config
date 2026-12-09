// Map granted tool names to the extension files a restricted child must load.
import { existsSync } from "node:fs";
import { join } from "node:path";
import { SPAWNING_TOOLS } from "./child-launch.ts";

/** Built-in tools pi provides natively — no extension needs to be loaded. */
export const BUILTIN_TOOLS = new Set(["read", "write", "edit", "bash", "grep", "find", "ls"]);

/**
 * Tool name → extension file. A child launched with `--no-extensions` gets an
 * explicit `-e <path>` for each granted custom tool. Other pi extensions that
 * bundle a tool for subagents register it at load/session_start time (mirrors
 * the legacy `subagents` extension's `registerToolExtension` hook).
 */
export class ToolExtensions {
  private readonly registered = new Map<string, string>();

  constructor(
    /** The spawning tools' own extension entry point. */
    private readonly spawningExtension: string,
    private readonly subagentsDir: string,
    private readonly agentConfigDir: () => string,
  ) {}

  /** Register (or re-register) a custom tool's backing extension file. */
  register(name: string, extensionPath: string): void {
    if (BUILTIN_TOOLS.has(name)) {
      throw new Error(`Cannot register custom tool "${name}": shadows a built-in pi tool`);
    }
    if ((SPAWNING_TOOLS as readonly string[]).includes(name)) {
      throw new Error(`Cannot register custom tool "${name}": shadows a spawning tool`);
    }
    const existing = this.registered.get(name);
    if (existing === extensionPath) return; // idempotent / reload-safe
    if (existing !== undefined) {
      throw new Error(
        `Tool extension already registered for "${name}": ${existing} (refusing to overwrite with ${extensionPath})`,
      );
    }
    this.registered.set(name, extensionPath);
  }

  /** The extension registering `tool`; undefined for built-ins and unknown names. */
  path(tool: string): string | undefined {
    if (BUILTIN_TOOLS.has(tool)) return undefined;
    if ((SPAWNING_TOOLS as readonly string[]).includes(tool)) return this.spawningExtension;
    const extBase = join(this.agentConfigDir(), "extensions");
    const known: Record<string, string> = {
      web_search: join(extBase, "web-search", "index.ts"),
      web_fetch: join(extBase, "web-fetch", "index.ts"),
      safe_bash: join(this.subagentsDir, "tools", "safe-bash.ts"),
    };
    // Prefer the managed path, but fall back to a runtime-registered extension
    // when that path no longer exists on disk (e.g. a managed tool extension
    // was disabled/removed but a project-local extension re-registered it).
    const managed = known[tool];
    if (managed && existsSync(managed)) return managed;
    return this.registered.get(tool);
  }
}
