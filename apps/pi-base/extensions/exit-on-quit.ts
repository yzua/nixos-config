// End the process after quit even when another extension leaves a server or timer open.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const GRACE_MS = 2000;

export default function (pi: ExtensionAPI) {
  pi.on("session_shutdown", (event) => {
    if (event.reason !== "quit") return;
    // Unreferenced: a clean process exits first; this only fires when a handle leaked.
    setTimeout(() => process.exit(process.exitCode ?? 0), GRACE_MS).unref();
  });
}
