import assert from "node:assert/strict";
import { test } from "node:test";
import {
  childModelFamilyError,
  listChildModels,
  providerShim,
  resolveChildModel,
  type ChildModelRequest,
  type ModelRef,
} from "../pi-extension/subagents/child-model.ts";

const families: ModelRef[] = [
  { provider: "codex-lb", id: "gpt-fixture" },
  { provider: "codex-lb", id: "gpt-other" },
  { provider: "zai", id: "glm-fixture" },
  { provider: "opencode-cli", id: "opencode/free-fixture" },
  { provider: "kilo-free", id: "kilo-auto/free" },
  { provider: "freepi", id: "deepseek-fixture" },
];
const [codex, codexOther, zai, opencode, kilo, freepi] = families;
const name = (model: ModelRef) => `${model.provider}/${model.id}`;

// Authenticated catalog without a parent provider (the installed registry
// omits providers without auth, so `unconfigured/offline-shared` is absent).
const configured: ModelRef[] = [
  { provider: "configured-provider", id: "offline-shared" },
  { provider: "zai-like", id: "offline-other" },
];

function resolve(overrides: Partial<ChildModelRequest>, available = families) {
  let lookups = 0;
  const result = resolveChildModel({
    parent: {},
    sharedAgentDir: true,
    available: async () => {
      lookups++;
      return available;
    },
    ...overrides,
  });
  return result.then((value) => ({ ...value, lookups }));
}

function errorOf(result: object): string {
  assert.ok("error" in result, `expected a refusal, got ${JSON.stringify(result)}`);
  return (result as { error: string }).error;
}

test("refuses every cross-family model except within the free pool", async () => {
  const free = ["opencode-cli", "kilo-free"];
  let refused = 0;
  for (const active of families.filter((model) => model !== codexOther)) {
    for (const target of families.filter((model) => model.provider !== active.provider)) {
      const result = await resolve({ parent: { model: active }, requested: name(target) });
      if (free.includes(active.provider) && free.includes(target.provider)) {
        assert.deepEqual({ model: result.model }, { model: name(target) });
        continue;
      }
      assert.match(errorOf(result), new RegExp(`belongs to provider ${target.provider}`));
      assert.match(errorOf(result), new RegExp(`this session's provider is ${active.provider}`));
      refused++;
    }
  }
  assert.equal(refused, 22);
});

test("profile pins, Claude roles and separate agent dirs cannot bypass the family", async () => {
  const parent = { model: kilo };
  assert.match(
    errorOf(await resolve({ parent, profile: { model: name(codex) } })),
    /belongs to provider codex-lb/,
  );
  const claude = await resolve({ parent, profile: { cli: "claude", model: "sonnet" } });
  assert.match(errorOf(claude), /Claude roles cannot honor this session's provider family/);
  assert.equal(claude.lookups, 0);
  assert.match(
    errorOf(await resolve({ parent, requested: name(codex), sharedAgentDir: false })),
    /belongs to provider codex-lb/,
  );
  // A parent provider without catalog entries still restricts children.
  const empty = await resolve({
    parent: { model: { provider: "empty-provider", id: "missing" } },
    requested: name(codex),
  });
  assert.match(errorOf(empty), /belongs to provider codex-lb.*allowed providers: empty-provider/);
});

test("children inherit the parent's live model, falling back to PI_PROVIDER for family", async () => {
  for (const parent of families.filter((model) => model !== codexOther)) {
    const result = await resolve({ parent: { model: parent } });
    assert.equal(result.model, name(parent));
  }
  assert.match(
    errorOf(await resolve({ parent: { envProvider: " zai " } })),
    /Subagent model null is outside this session's provider family \(zai\), or has no pinned provider/,
  );
  assert.deepEqual(
    { ...(await resolve({ parent: { envProvider: "  " } })), lookups: undefined },
    { model: undefined, thinking: undefined, lookups: undefined },
  );
});

test("picks overrides inside the family", async () => {
  for (const [active, target] of [
    [codex, codexOther],
    [opencode, kilo],
    [kilo, opencode],
  ]) {
    const result = await resolve({ parent: { model: active }, requested: name(target) });
    assert.equal(result.model, name(target));
  }
  // Unqualified IDs resolve within the family only.
  assert.equal(
    (await resolve({ parent: { model: codex }, requested: "gpt-other" })).model,
    name(codexOther),
  );
});

test("lists only family models, narrowed by the enabled scope", () => {
  const listed = listChildModels({ model: kilo }, families);
  assert.deepEqual(listed, {
    provider: "kilo-free",
    family: ["opencode-cli", "kilo-free"],
    models: [name(opencode), name(kilo)],
  });
  assert.deepEqual(listChildModels({ model: codex }, families, [codexOther]).models, [
    name(codexOther),
  ]);
  // An empty intersection never removes the whole catalog.
  assert.deepEqual(listChildModels({ model: codex }, families, [zai]).models, [
    name(codex),
    name(codexOther),
  ]);
  assert.equal(listChildModels({}, families).family, null);
});

test("steering and resume refuse durable out-of-family or unpinned models", () => {
  assert.match(
    childModelFamilyError({ model: kilo }, name(codex)) ?? "",
    /"codex-lb\/gpt-fixture" is outside this session's provider family \(opencode-cli, kilo-free\)/,
  );
  assert.match(childModelFamilyError({ model: kilo }, null) ?? "", /null is outside/);
  assert.match(childModelFamilyError({ model: codex }, "codex-lb/") ?? "", /outside/);
  assert.equal(childModelFamilyError({ model: codex }, name(codexOther)), null);
  assert.equal(childModelFamilyError({ model: kilo }, name(opencode)), null);
  assert.equal(childModelFamilyError({}, null), null);
});

test("unknown models list what is available and hint at thinking levels", async () => {
  for (const request of [
    { requested: "offline-missing" },
    { profile: { model: "offline-missing" } },
  ]) {
    const error = errorOf(await resolve(request, configured));
    assert.match(error, /"offline-missing" is not an available registered model/);
    assert.match(
      error,
      /Available: configured-provider\/offline-shared, zai-like\/offline-other\./,
    );
    assert.doesNotMatch(error, /thinking level/);
  }
  assert.match(
    errorOf(await resolve({ requested: "unconfigured/offline-shared" }, configured)),
    /"unconfigured\/offline-shared" is not an available registered model/,
  );
  assert.match(
    errorOf(await resolve({ requested: "high" }, configured)),
    /pass it as the thinking option, not model\.$/,
  );
  const many = Array.from({ length: 14 }, (_, i) => ({ provider: "p", id: `m${i}` }));
  assert.match(errorOf(await resolve({ requested: "x" }, many)), /p\/m11, … \(\+2 more\)\./);
});

test("cross-provider and scoped overrides are refused before launch", async () => {
  const cross = errorOf(
    await resolve(
      { parent: { envProvider: "configured-provider" }, requested: "zai-like/offline-other" },
      configured,
    ),
  );
  assert.match(
    cross,
    /belongs to provider zai-like, but this session's provider is configured-provider/,
  );
  assert.match(cross, /Pick from: configured-provider\/offline-shared\./);
  const scoped = errorOf(
    await resolve({ requested: "zai-like/offline-other", scoped: [configured[0]] }, configured),
  );
  assert.match(
    scoped,
    /not an available registered model.*Available: configured-provider\/offline-shared\./,
  );
  // The inherited model is never narrowed away by the scope.
  assert.equal(
    (await resolve({ parent: { model: codex }, scoped: [codexOther] })).model,
    name(codex),
  );
});

test("valid selections pin an authenticated provider/model", async () => {
  for (const request of [
    { requested: "configured-provider/offline-shared", profile: { model: "offline-missing" } },
    { requested: "offline-shared" },
    { profile: { model: "offline-shared" } },
    { requested: "offline-shared", scoped: [configured[0]] },
  ]) {
    assert.equal((await resolve(request, configured)).model, "configured-provider/offline-shared");
  }
  assert.match(
    errorOf(
      await resolve({ requested: "dup" }, [
        { provider: "a", id: "dup" },
        { provider: "b", id: "dup" },
      ]),
    ),
    /Ambiguous subagent model "dup"\. Use one of: a\/dup, b\/dup/,
  );
});

test("unvalidated selections skip the catalog", async () => {
  for (const [request, model] of [
    [{}, undefined],
    [{ requested: "" }, undefined],
    [{ requested: "  " }, undefined],
    [
      { requested: "role-provider/offline-role", sharedAgentDir: false },
      "role-provider/offline-role",
    ],
    [{ requested: "sonnet", profile: { cli: "claude", model: "opus" } }, "sonnet"],
    [{ profile: { cli: "claude", model: "opus" } }, "opus"],
  ] as const) {
    const result = await resolve(request, configured);
    assert.equal(result.model, model);
    assert.equal(result.lookups, 0);
  }
  // Claude roles never inherit the parent's Pi model.
  assert.equal(
    (await resolve({ parent: { model: codex }, profile: { cli: "claude" }, sharedAgentDir: false }))
      .model,
    undefined,
  );
});

test("thinking overrides are validated and normalized independently of model", async () => {
  const result = await resolve({ thinking: "HIGH" });
  assert.deepEqual([result.model, result.thinking], [undefined, "high"]);
  assert.equal((await resolve({ thinking: "" })).thinking, undefined);
  assert.match(
    errorOf(await resolve({ thinking: "turbo" })),
    /thinking level "turbo" is invalid\. Use one of: off, minimal, low, medium, high, xhigh, max/,
  );
});

test("a direct cyber parent replaces stale Codex-LB pins with its own model", async () => {
  const cyber = { provider: "codex-cyber-daybreak", id: "gpt-6-sol" };
  const available = [...families, cyber];
  for (const request of [{ profile: { model: name(codex) } }, { requested: name(codexOther) }]) {
    assert.equal(
      (await resolve({ parent: { model: cyber }, ...request }, available)).model,
      name(cyber),
    );
  }
  // Without a live parent model there is nothing approved to migrate to.
  assert.match(
    errorOf(
      await resolve({ parent: { envProvider: cyber.provider }, requested: name(codex) }, available),
    ),
    /belongs to provider codex-lb/,
  );
});

test("restricted children load the provider shim their model needs", () => {
  assert.equal(providerShim(name(opencode))?.file, "../../../opencode-cli/index.ts");
  assert.equal(providerShim(name(kilo))?.file, "../../../our-free-model.ts");
  assert.match(providerShim(name(kilo))!.missing, /free-model provider extension is missing/);
  assert.equal(providerShim(name(freepi))?.file, "../../../freepi-provider.ts");
  assert.match(providerShim(name(freepi))!.missing, /freepi provider extension is missing/);
  for (const model of [name(codex), name(zai), null, undefined])
    assert.equal(providerShim(model), null);
});
