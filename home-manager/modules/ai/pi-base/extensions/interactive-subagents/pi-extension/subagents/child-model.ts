// Child model policy for a Subagent loadout: provider family, enabled-model
// scoping, stale-pin migration, thinking validation and provider shims.
// Plain values in, plain values out; callers own Pi context and launching.

export interface ModelRef {
  provider: string;
  id: string;
}

/** The parent's provider facts: its live model wins over inherited env. */
export interface ParentModel {
  model?: ModelRef;
  /** `PI_PROVIDER` inherited from an outer launch. */
  envProvider?: string;
}

export const THINKING_LEVELS = new Set(["off", "minimal", "low", "medium", "high", "xhigh", "max"]);

/** Only the two anonymous free pools may delegate across provider boundaries. */
const FREE_FAMILY = ["opencode-cli", "kilo-free"];
/** Direct cyber parents replace stale Codex-LB pins with their own model. */
const CYBER_PROVIDER = "codex-cyber-daybreak";
const CODEX_LB_PREFIX = "codex-lb/";

const qualified = (model: ModelRef) => `${model.provider}/${model.id}`;

export function sessionProvider(parent: ParentModel): string | null {
  if (parent.model?.provider) return parent.model.provider;
  return parent.envProvider?.trim() ? parent.envProvider.trim() : null;
}

/** Providers a child may use, or null when the parent's provider is unknown. */
export function providerFamily(parent: ParentModel): string[] | null {
  const provider = sessionProvider(parent);
  if (!provider) return null;
  return FREE_FAMILY.includes(provider) ? [...FREE_FAMILY] : [provider];
}

function familyModels<T extends ModelRef>(parent: ParentModel, models: readonly T[]): T[] {
  const family = providerFamily(parent);
  return family ? models.filter((model) => family.includes(model.provider)) : [...models];
}

/**
 * Intersect with the session's enabledModels scope when configured, so catalog
 * entries the plan cannot use never surface to agents. An empty intersection
 * never removes the whole catalog.
 */
function scopeToEnabled(pool: readonly ModelRef[], scoped: readonly ModelRef[] | undefined) {
  if (!scoped?.length) return [...pool];
  const allowed = new Set(scoped.map(qualified));
  const filtered = pool.filter((model) => allowed.has(qualified(model)));
  return filtered.length ? filtered : [...pool];
}

/**
 * Error for a durable child model outside the parent's family, else null.
 * Also guards steering/resume: never continue an old out-of-family child.
 */
export function childModelFamilyError(
  parent: ParentModel,
  model: string | null | undefined,
): string | null {
  const family = providerFamily(parent);
  if (!family) return null;
  if (
    model &&
    family.some(
      (provider) => model.startsWith(`${provider}/`) && model.length > provider.length + 1,
    )
  )
    return null;
  return (
    `Subagent model ${JSON.stringify(model ?? null)} is outside this session's provider family ` +
    `(${family.join(", ")}), or has no pinned provider. ` +
    "Spawn a fresh Pi subagent using an allowed provider/model."
  );
}

/** Models offered as overrides in subagents_list. */
export function listChildModels(
  parent: ParentModel,
  available: readonly ModelRef[],
  scoped?: readonly ModelRef[],
): { provider: string | null; family: string[] | null; models: string[] } {
  return {
    provider: sessionProvider(parent),
    family: providerFamily(parent),
    models: scopeToEnabled(familyModels(parent, available), scoped).map(qualified),
  };
}

export interface ChildModelRequest {
  parent: ParentModel;
  /** The caller's `model` override, as received. */
  requested?: unknown;
  /** The caller's `thinking` override, as received. */
  thinking?: unknown;
  /** The agent profile's model and CLI. */
  profile?: { model?: string; cli?: string } | null;
  /**
   * Whether the child resolves models from the parent's agent directory. A
   * child with its own agent directory may use models only it knows, unless a
   * provider family applies.
   */
  sharedAgentDir: boolean;
  /** Authenticated models; consulted only when the model must be validated. */
  available: () => Promise<readonly ModelRef[]>;
  /** The session's enabledModels scope, if any. */
  scoped?: readonly ModelRef[];
}

export type ChildModel = { model?: string; thinking?: string } | { error: string };

const explicit = (value: unknown): string | undefined =>
  typeof value === "string" && value.trim() ? value : undefined;

export async function resolveChildModel(request: ChildModelRequest): Promise<ChildModel> {
  const { parent, profile } = request;
  const claude = profile?.cli === "claude";
  const family = providerFamily(parent);
  const inherited = parent.model ? qualified(parent.model) : undefined;
  let model =
    explicit(request.requested) ?? explicit(profile?.model) ?? (claude ? undefined : inherited);
  // Migrate stale Codex-LB role/tool pins when a parent has moved to the
  // direct cyber provider. Keep cyber children on the parent's approved model;
  // never send them through the ordinary provider or the wrong upstream account.
  if (
    sessionProvider(parent) === CYBER_PROVIDER &&
    model?.startsWith(CODEX_LB_PREFIX) &&
    inherited
  ) {
    model = inherited;
  }
  if (claude && family) {
    return {
      error: "Claude roles cannot honor this session's provider family; use a Pi role instead.",
    };
  }
  if (model === undefined) {
    const error = childModelFamilyError(parent, model);
    if (error) return { error };
  }
  const level = explicit(request.thinking)?.toLowerCase();
  if (level !== undefined && !THINKING_LEVELS.has(level)) {
    return {
      error:
        `Subagent thinking level ${JSON.stringify(request.thinking)} is invalid. ` +
        `Use one of: ${[...THINKING_LEVELS].join(", ")}, or omit it to keep the default.`,
    };
  }
  const thinking = level;
  if (claude || model === undefined || !(family || request.sharedAgentDir)) {
    return { model, thinking };
  }

  // Pin the actual parent selection, not the child's saved global default.
  // Provider policy applies even when a role selects a different agent dir;
  // otherwise cwd/profile configuration could bypass the family restriction.
  const requested = model.trim();
  const available = await request.available();
  const provider = sessionProvider(parent);
  const pool = familyModels(parent, available);
  const candidates = requested === inherited ? pool : scopeToEnabled(pool, request.scoped);
  const exact = candidates.filter((m) => qualified(m) === requested);
  const matches = exact.length ? exact : candidates.filter((m) => m.id === requested);
  if (matches.length === 0) {
    const elsewhere = available.filter(
      (m) => !family?.includes(m.provider) && (qualified(m) === requested || m.id === requested),
    );
    if (provider && elsewhere.length) {
      return {
        error:
          `Subagent model ${JSON.stringify(model)} belongs to provider ${elsewhere[0].provider}, ` +
          `but this session's provider is ${provider}; allowed providers: ${family?.join(", ")}. ` +
          `Pick from: ${candidates.map(qualified).join(", ")}. ` +
          "Omit model to inherit the parent's current model when the profile has none.",
      };
    }
    const catalog = candidates.map(qualified);
    const shown =
      catalog.slice(0, 12).join(", ") +
      (catalog.length > 12 ? `, … (+${catalog.length - 12} more)` : "");
    const thinkingHint = THINKING_LEVELS.has(requested)
      ? " It looks like a thinking level; pass it as the thinking option, not model."
      : "";
    return {
      error:
        `Subagent model ${JSON.stringify(model)} is not an available registered model. ` +
        "Use an exact model ID with configured authentication, preferably provider/model. " +
        `Available: ${shown}. Omit model to inherit the parent's current model when the profile has none.${thinkingHint}`,
    };
  }
  if (matches.length > 1) {
    return {
      error:
        `Ambiguous subagent model ${JSON.stringify(model)}. Use one of: ` +
        matches.map(qualified).join(", "),
    };
  }
  const pinned = qualified(matches[0]);
  const error = childModelFamilyError(parent, pinned);
  return error ? { error } : { model: pinned, thinking };
}

/**
 * Provider extension a restricted child must load for its model, relative to
 * the subagents directory. Provider registration is not a tool grant:
 * restricted children disable discovery, so these models need their shim.
 */
export function providerShim(
  model: string | null | undefined,
): { file: string; missing: string } | null {
  if (model?.startsWith("opencode-cli/") || model?.startsWith("kilo-free/")) {
    return {
      file: model.startsWith("opencode-cli/")
        ? "../../../opencode-cli/index.ts"
        : "../../../our-free-model.ts",
      missing: "The free-model provider extension is missing; refusing a fallback model.",
    };
  }
  if (model?.startsWith("freepi/")) {
    // freepi models are registered by the third-party freepi plugin extension;
    // shim the provider onto the plugin's loopback server from this bundle.
    return {
      file: "../../../freepi-provider.ts",
      missing: "The freepi provider extension is missing; refusing a fallback model.",
    };
  }
  return null;
}

/**
 * Transport shim for restricted coding children (relative to the subagents
 * directory). Explicit-load profiles already replay their pinned extensions.
 */
export const TRANSPORT_SHIM = "../../../codex-lb-session.ts";
