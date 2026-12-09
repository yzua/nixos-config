// Route Codex-LB through Pi's built-in Responses adapter so cache affinity is preserved.
import { openAIResponsesApi } from "@earendil-works/pi-ai/compat";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export default function (pi: ExtensionAPI) {
  // Override only this provider's generic Responses adapter. Keep its configured
  // models, endpoint and authentication. Pi 1.8+ sends the `session-id` affinity
  // header itself from each request's identity, so options pass through unchanged.
  pi.registerProvider("codex-lb", {
    api: "openai-responses",
    streamSimple(model, context, options) {
      // Delegate serialization, streaming, usage and affinity headers to Pi.
      return openAIResponsesApi().streamSimple(model, context, options);
    },
  });
}
