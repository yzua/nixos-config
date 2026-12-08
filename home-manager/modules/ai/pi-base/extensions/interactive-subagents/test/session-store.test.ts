import assert from "node:assert/strict";
import { test } from "node:test";
import {
  type SessionOwner,
  SIDECARS,
  type StoreFs,
  type SubagentLoadout,
  SubagentSessionStore,
  type SubagentWriterLease,
} from "../pi-extension/subagents/session-store.ts";

/** A Map-backed filesystem with node's ENOENT/EEXIST error codes. */
function memoryFs() {
  const files = new Map<string, string>();
  const dirs = new Set<string>();
  const fail = (code: string, path: string) =>
    Object.assign(new Error(`${code}: ${path}`), { code });
  const fs: StoreFs & { files: Map<string, string>; dirs: Set<string> } = {
    files,
    dirs,
    existsSync: (path) => files.has(path) || dirs.has(path),
    readFileSync(path) {
      const text = files.get(path);
      if (text === undefined) throw fail("ENOENT", path);
      return text;
    },
    writeFileSync(path, data, options) {
      if (options?.flag === "wx" && files.has(path)) throw fail("EEXIST", path);
      files.set(path, data);
    },
    renameSync(from, to) {
      const text = files.get(from);
      if (text === undefined) throw fail("ENOENT", from);
      files.delete(from);
      files.set(to, text);
    },
    unlinkSync(path) {
      if (!files.delete(path)) throw fail("ENOENT", path);
    },
    mkdirSync(path, options) {
      if (dirs.has(path) && !options?.recursive) throw fail("EEXIST", path);
      dirs.add(path);
    },
    rmdirSync(path) {
      if (!dirs.delete(path)) throw fail("ENOENT", path);
    },
  };
  return fs;
}

const SESSION = "/sessions/child.jsonl";

function storeWith(entries: Record<string, string> = {}) {
  const fs = memoryFs();
  for (const [suffix, text] of Object.entries(entries)) fs.files.set(SESSION + suffix, text);
  return { fs, store: new SubagentSessionStore(SESSION, fs) };
}

const loadout: SubagentLoadout = {
  agent: "worker",
  toolAllowlist: "read,bash",
  model: "provider/model",
  thinking: null,
  systemPromptMode: "append",
  identity: "You are a worker.",
  spawnable: null,
  autoExit: true,
  cwd: "/work",
  agentDir: null,
};

function owner(overrides: Partial<SessionOwner> = {}): SessionOwner {
  return {
    version: 2,
    token: "writer-token",
    supervisor: "supervisor-1",
    sessionFile: SESSION,
    surface: "%7",
    mux: "/tmp/tmux-1000/default,1:2:3:4",
    run: {
      id: "run-1",
      name: "Worker",
      task: "do it",
      agent: "worker",
      surface: "%7",
      sessionFile: SESSION,
      parentArtifactDir: "/artifacts",
      startTime: 1000,
      interactive: false,
      activityFile: "/artifacts/run-1.activity.json",
      statusState: { source: "pi", startTimeMs: 1000, currentKind: "running" },
    } as SessionOwner["run"],
    policy: { kind: "initial" },
    loadout,
    delivered: false,
    phase: "dispatched",
    ...overrides,
  };
}

test("sidecar paths are the session file plus the historical suffixes", () => {
  const { store } = storeWith();
  assert.deepEqual(
    Object.keys(SIDECARS).map((key) => store.path(key as keyof typeof SIDECARS)),
    [
      ".loadout.json",
      ".writer.json",
      ".exit",
      ".owner.json",
      ".owner.lock",
      ".owner-v2",
      ".ask",
    ].map((suffix) => SESSION + suffix),
  );
});

test("loadout round-trips as plain JSON and rejects malformed snapshots", () => {
  const { fs, store } = storeWith();
  store.writeLoadout(loadout);
  assert.equal(fs.files.get(`${SESSION}.loadout.json`), JSON.stringify(loadout));
  assert.deepEqual(store.readLoadout(), loadout);
  assert.deepEqual([...fs.files.keys()], [`${SESSION}.loadout.json`], "no temp file left");

  fs.files.set(`${SESSION}.loadout.json`, JSON.stringify({ ...loadout, autoExit: "yes" }));
  assert.equal(store.readLoadout(), null);
  fs.files.set(`${SESSION}.loadout.json`, "{not json");
  assert.equal(store.readLoadout(), null);
  fs.files.delete(`${SESSION}.loadout.json`);
  assert.equal(store.readLoadout(), null);
});

test("a legacy loadout without profilePolicy still validates", () => {
  const { store } = storeWith({
    ".loadout.json":
      '{"agent":null,"toolAllowlist":null,"model":null,"thinking":null,"systemPromptMode":null,"identity":null,"spawnable":null,"autoExit":false,"cwd":null,"agentDir":null}',
  });
  assert.equal(store.readLoadout()?.agent, null);
});

test("an interrupted atomic write leaves the old sidecar and no temp file", () => {
  const { fs, store } = storeWith({ ".loadout.json": JSON.stringify(loadout) });
  fs.renameSync = () => {
    throw Object.assign(new Error("EIO"), { code: "EIO" });
  };
  store.writeLoadout({ ...loadout, agent: "other" });
  assert.equal(store.readLoadout()?.agent, "worker");
  assert.deepEqual([...fs.files.keys()], [`${SESSION}.loadout.json`]);
});

test("owner reads distinguish missing, valid, corrupt and foreign claims", () => {
  const { fs, store } = storeWith();
  assert.equal(store.readOwner(), undefined);
  assert.equal(store.hasOwnershipProvenance(), false);

  store.createOwner(owner());
  assert.deepEqual(store.readOwner(), owner());
  assert.equal(fs.files.get(`${SESSION}.owner-v2`), "2\n");
  assert.throws(() => store.createOwner(owner()), { code: "EEXIST" });

  store.writeOwner(owner({ delivered: true }));
  assert.equal(store.readOwner()?.delivered, true);

  fs.files.set(`${SESSION}.owner.json`, "{");
  assert.throws(() => store.readOwner());
  fs.files.set(`${SESSION}.owner.json`, JSON.stringify(owner({ sessionFile: "/other.jsonl" })));
  assert.throws(() => store.readOwner(), /invalid owner/);
});

test("provenance survives a removed claim; release clears run signals", () => {
  const { fs, store } = storeWith({
    ".exit": '{"type":"done"}',
    ".ask": "{}",
    ".writer.json": "{}",
  });
  store.createOwner(owner());
  store.releaseOwnership();
  assert.deepEqual([...fs.files.keys()], [`${SESSION}.owner-v2`]);
  assert.equal(store.hasOwnershipProvenance(), true);
});

test("the ownership lock is exclusive until released", () => {
  const { fs, store } = storeWith();
  const release = store.lock();
  assert.throws(() => store.lock(), { code: "EEXIST" });
  release();
  assert.equal(fs.dirs.has(`${SESSION}.owner.lock`), false);
  store.lock()();
  release(); // A second release is harmless.
});

test("writer leases are accepted only for this session, run and token", () => {
  const lease: SubagentWriterLease = {
    version: 1,
    sessionFile: SESSION,
    runningChildId: "run-1",
    token: "writer-token",
    pid: 4242,
    startTime: "123456",
    machineId: "0123456789abcdef0123456789abcdef",
    bootId: "01234567-89ab-cdef-0123-456789abcdef",
    pidNamespace: "pid:[4026531836]",
  };
  const { fs, store } = storeWith();
  assert.equal(store.readWriterLease("run-1", "writer-token"), null);
  store.writeWriterLease(lease);
  assert.equal(fs.files.get(`${SESSION}.writer.json`), JSON.stringify(lease));
  assert.deepEqual(store.readWriterLease("run-1", "writer-token"), lease);
  assert.equal(store.readWriterLease("run-2", "writer-token"), null);
  assert.equal(store.readWriterLease("run-1", "other-token"), null);
  fs.files.set(`${SESSION}.writer.json`, JSON.stringify({ ...lease, bootId: "nope" }));
  assert.equal(store.readWriterLease("run-1", "writer-token"), null);
});

test("exit reports are consumed once and keep the child's byte format", () => {
  const { fs, store } = storeWith();
  assert.equal(store.takeExit(), undefined);

  store.writeExit({ type: "error", errorMessage: "boom", stopReason: "error" });
  assert.equal(
    fs.files.get(`${SESSION}.exit`),
    '{"type":"error","errorMessage":"boom","stopReason":"error"}',
  );
  assert.deepEqual(store.takeExit(), { type: "error", errorMessage: "boom" });
  assert.equal(store.takeExit(), undefined);

  fs.files.set(`${SESSION}.exit`, '{"type":"error","errorMessage":"  "}');
  assert.match((store.takeExit() as { errorMessage: string }).errorMessage, /no errorMessage/);
  fs.files.set(`${SESSION}.exit`, '{"type":"done"}');
  assert.deepEqual(store.takeExit(), { type: "done" });
});

test("a partly written exit report is left for the next poll", () => {
  const { fs, store } = storeWith({ ".exit": '{"type":"err' });
  assert.equal(store.takeExit(), undefined);
  assert.equal(fs.files.has(`${SESSION}.exit`), true);
});

test("a pending question is delivered once; malformed ones are dropped", () => {
  const { fs, store } = storeWith();
  assert.equal(store.takeQuestion(), null);
  store.writeQuestion({ name: "Worker", agent: "worker", question: "Which branch?" });
  assert.equal(
    fs.files.get(`${SESSION}.ask`),
    '{"name":"Worker","agent":"worker","question":"Which branch?"}',
  );
  assert.equal(store.takeQuestion(), "Which branch?");
  assert.equal(store.takeQuestion(), null);

  fs.files.set(`${SESSION}.ask`, "{oops");
  assert.equal(store.takeQuestion(), null);
  assert.equal(fs.files.has(`${SESSION}.ask`), false);
});
