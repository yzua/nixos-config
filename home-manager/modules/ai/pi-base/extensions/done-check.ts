// Ask the agent to report unreported Git state before a root session settles.
import { spawn } from "node:child_process";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const COMMAND = "agent-done-check";

function check(input: string): Promise<string> {
  return new Promise((resolve) => {
    let output = "";
    const child = spawn(COMMAND, ["pi"], { stdio: ["pipe", "pipe", "ignore"] });
    const timer = setTimeout(() => child.kill(), 15_000);
    child.stdout.on("data", (chunk) => (output += chunk));
    child.on("error", () => resolve(""));
    child.on("close", (code) => {
      clearTimeout(timer);
      resolve(code === 0 ? output.trim() : "");
    });
    child.stdin.on("error", () => {});
    child.stdin.end(input);
  });
}

function lastAssistantText(entries: readonly unknown[]): string {
  for (let index = entries.length - 1; index >= 0; index--) {
    const message = (entries[index] as { message?: { role?: string; content?: unknown } }).message;
    if (message?.role !== "assistant" || !Array.isArray(message.content)) continue;
    return message.content
      .filter((part): part is { type: "text"; text: string } => part?.type === "text")
      .map((part) => part.text)
      .join("\n");
  }
  return "";
}

export default function (pi: ExtensionAPI) {
  // Children report to their parent; only the root session owes the user a state line.
  if (process.env.PI_SUBAGENT_ID) return;
  pi.on("agent_before_settle", async (event, ctx) => {
    const reminder = await check(
      JSON.stringify({
        cwd: ctx.cwd,
        session_id: ctx.sessionManager.getSessionId(),
        transcript_path: ctx.sessionManager.getSessionFile() ?? "",
        last_assistant_message: lastAssistantText(ctx.sessionManager.getBranch()),
      }),
    );
    if (!reminder) return;
    return {
      entries: [
        ...event.entries,
        { type: "custom_message", customType: "done-check", content: reminder, display: false },
      ],
      continue: true,
    };
  });
}
