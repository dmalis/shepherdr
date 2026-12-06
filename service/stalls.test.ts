// The quiet stall view's reads (dmalis/shepherdr#488): only what Shepherdr already recorded, from cached snapshots,
// bounded in size and time. Whatever can't be read (missing, corrupt, too big, stale, a slow or lost peer) is no line,
// and nothing else in the snapshot changes: tasks, counts, cards and alerts stay exactly as they were. Building the
// snapshot reads no file and waits on nothing: only read() reads, on its own clock.
import { expect, test } from "bun:test";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { heldOf, heldWords, LIMITS, Stalls, STALE_MS, STALLS_FILE, STALLS_MAX, stallsOf, WAITS_KEPT, waitsOf, type Exec } from "./stalls.ts";
import { PLUGINS } from "./next.ts";
import { attend } from "./attention.ts";

// whole seconds: the sync stamps its records to the second
const NOW = Math.floor(Date.now() / 1000) * 1000;
const MIN = 60_000;
const stamp = (ms: number) => new Date(ms).toISOString().replace(/\.\d+Z$/, "Z");
const file = (stalls: Record<string, unknown>, at = Date.now() - MIN) => JSON.stringify({ version: 1, at, stalls });

/** a snapshot as the chain hands it on: a Working task, one waiting on the person, a card and an alert */
const snapOf = (): any => ({
  tasks: [
    { id: "SHOP-22", name: "Share the review checklist", status: "work" },
    { id: "SHOP-23", name: "Ask about it", status: "work", action: { kind: "ask", owner: "you" } },
    { id: "vm:SHOP-9", name: "Over there", status: "work" },
    { id: "SHOP-1", name: "Done one", status: "done" },
    // dmalis/shepherdr#597: a task not started yet, waiting on another project's task
    { id: "SHOP-30", name: "Waits on vm", status: "queued" },
  ],
  attention: { actions: [{ kind: "ask", owner: "you", task: "SHOP-23" }] },
  alerts: [{ id: "x" }],
  inbox: [{ topic: "ready", title: "t" }],
});
const ROWS = [
  { ref: "SHOP-22", slug: "shop", id: 22, folder: "/w/shop", machine: null },
  { ref: "SHOP-23", slug: "shop", id: 23, folder: "/w/shop", machine: null },
  { ref: "SHOP-9", slug: "shop", id: 9, folder: "/w/shop", machine: "vm" },
  { ref: "SHOP-1", slug: "shop", id: 1, folder: "/w/shop", machine: null },
  { ref: "SHOP-30", slug: "shop", id: 30, folder: "/w/shop", machine: null },
  // a run's task the snapshot no longer lists (done long ago)
  { ref: "SHOP-2", slug: "shop", id: 2, folder: "/w/shop", machine: null },
];

const scratch = () => {
  const d = mkdtempSync(join(tmpdir(), "stalls-"));
  mkdirSync(join(d, "store", ".stall-view"), { recursive: true });
  return { store: join(d, "store"), sync: join(d, "state.json") };
};
const stallsAt = (s: ReturnType<typeof scratch>) => join(s.store, STALLS_FILE);
const make = (s: ReturnType<typeof scratch>, on = { v: true }, exec: Exec | null = null, machines: () => Promise<string[]> | string[] = () => []) =>
  new Stalls(() => on.v, () => true, exec, async () => (await machines()).map((name) => ({ name, state: "live" })), () => s.store, () => s.sync);
/** read, then the snapshot */
const shown = async (st: Stalls, snap = snapOf()) => { await st.read(); return st.apply(snap, ROWS) as any; };
const heldState = (run: Record<string, unknown> | null, own?: Record<string, unknown>) => JSON.stringify({
  held: [{ blocker: "12", release: { tag: "v3.2.25" }, first_seen: stamp(NOW - 180 * MIN), ...(own ? { run: own } : {}) }],
  ...(run ? { run } : {}),
});

// ---- the files' words -----------------------------------------------------------------------------------------------

test("a whole stalls file gives each task's words, first letter up, and since when", () => {
  const s = stallsOf(file({ "shop#22": { mark: "quiet:1", words: "went quiet: nothing for 25 min", since: NOW - 25 * MIN } }), NOW)!;
  expect([...s]).toEqual([["shop#22", { words: "Went quiet: nothing for 25 min", since: NOW - 25 * MIN }]]);
});

test("a stalls file that isn't whole, too big, stale or of another shape is no stalls", () => {
  const big = file({ "a#1": { words: "x".repeat(STALLS_MAX) } });
  for (const text of ["", "{", "null", "[]", '{"stalls": []}', JSON.stringify({ stalls: {} }), big, file({}, NOW - STALE_MS - 1)])
    expect(stallsOf(text, NOW)).toBeNull();
  // an entry without words is left out, never a blank line
  expect([...stallsOf(file({ "a#1": { words: " " }, "a#2": { since: 1 } }), NOW)!]).toEqual([]);
});

test("its file is in a folder of its own, never a task list's name (a slug holds no /)", () => {
  expect(STALLS_FILE).toBe(".stall-view/stalls.json");
});

test("a held record's words are the sync's own (tools/sync/gate.py held_words, without its Held: and full stop)", () => {
  const cases = JSON.parse(readFileSync(join(import.meta.dir, "..", "test", "stalls-held-words.json"), "utf8"));
  for (const c of cases) expect(heldWords(c.rec)).toBe(c.words);
});

test("held records come oldest first, each with the run that held it: its own record's, else the current run's", () => {
  const state = {
    held: [
      { blocker: "ci", release: { tag: "v3.2.25" }, first_seen: stamp(NOW - 60 * MIN) },
      { blocker: "12", release: { tag: "v3.2.25" }, line: "its tests fail", first_seen: stamp(NOW - 180 * MIN) },
      { blocker: "7", release: { tag: "v3.2.25" }, first_seen: stamp(NOW - 30 * MIN), run: { key: "SD-3", folder: "/w/dev" } },
      { blocker: "no-stamp" },
    ],
    run: { key: "SD-9", folder: "/w/dev", held: { blocker: "12" } },
  };
  expect(heldOf(JSON.stringify(state))).toEqual([
    { id: "12", what: "v3.2.25 waits on patch #12: its tests fail", since: NOW - 180 * MIN, run: { key: "SD-9", folder: "/w/dev" } },
    { id: "ci", what: "v3.2.25 waits on the ci gate", since: NOW - 60 * MIN, run: null },
    { id: "7", what: "v3.2.25 waits on patch #7", since: NOW - 30 * MIN, run: { key: "SD-3", folder: "/w/dev" } },
  ]);
  for (const text of ["", "{", "[]", '{"held": {}}']) expect(heldOf(text)).toEqual([]);
});

// ---- the snapshot ---------------------------------------------------------------------------------------------------

test("a stalled Working task says so; nothing else in the snapshot changes", async () => {
  const s = scratch();
  writeFileSync(stallsAt(s), file({
    "shop#22": { words: "went quiet: nothing for 25 min", since: NOW - 25 * MIN },
    // one waiting on the person already says what it waits on; a done one isn't working
    "shop#23": { words: "went quiet", since: 1 }, "shop#1": { words: "went quiet", since: 1 },
  }));
  const before = snapOf();
  const out = await shown(make(s), before);
  expect(out.tasks[0].stall).toEqual({ words: "Went quiet: nothing for 25 min", since: NOW - 25 * MIN });
  expect(out.tasks.slice(1)).toEqual(snapOf().tasks.slice(1));
  // never counted, carded or alerted: those are the very same as before
  expect(out.attention).toBe(before.attention);
  expect(out.alerts).toBe(before.alerts);
  expect(out.inbox).toBe(before.inbox);
  // dmalis/shepherdr#597: and it is a row of the overdue list, the others none (they aren't plain Working tasks)
  expect(out.stalls).toEqual({ held: [], waits: [{ id: `|quiet:shop#22:${NOW - 25 * MIN}`, kind: "quiet", what: "Share the review checklist",
    since: NOW - 25 * MIN, cause: null, task: "SHOP-22" }] });
  expect(before).toEqual(snapOf());
});

test("building the snapshot reads no file: before a read it shows nothing, and a changed file waits for the next read", async () => {
  const s = scratch();
  writeFileSync(stallsAt(s), file({ "shop#22": { words: "went quiet" } }));
  const st = make(s);
  expect(st.apply(snapOf(), ROWS)).toEqual(snapOf());
  await st.read();
  writeFileSync(stallsAt(s), file({}));
  expect((st.apply(snapOf(), ROWS) as any).tasks[0].stall?.words).toBe("Went quiet");
  expect(await st.read()).toBe(true);
  expect(st.apply(snapOf(), ROWS)).toEqual(snapOf());
});

test("what it read goes stale: a read older than STALE_MS is no line", async () => {
  const s = scratch();
  writeFileSync(stallsAt(s), file({ "shop#22": { words: "went quiet" } }));
  writeFileSync(s.sync, heldState(null));
  const st = make(s);
  await st.read();
  expect(st.apply(snapOf(), ROWS, Date.now() + STALE_MS + MIN)).toEqual(snapOf());
});

// #1089: an install done any way (the install step, `shepherdr update`, an Assistant's) supersedes the held records whose
// commit it already carries: they no longer show. A real throwaway git repo: older -> installed -> newer.
const commits = () => {
  const repo = mkdtempSync(join(tmpdir(), "stalls-git-"));
  const git = (...a: string[]) => execFileSync("git", ["-C", repo, ...a], {
    encoding: "utf8", env: { ...process.env, GIT_AUTHOR_NAME: "t", GIT_AUTHOR_EMAIL: "t@example.invalid",
      GIT_COMMITTER_NAME: "t", GIT_COMMITTER_EMAIL: "t@example.invalid", GIT_CONFIG_GLOBAL: "/dev/null" } }).trim();
  git("init", "-q");
  const at = (m: string) => { git("commit", "-q", "--allow-empty", "-m", m); return git("rev-parse", "HEAD"); };
  return { repo, older: at("older"), installed: at("installed"), newer: at("newer") };
};
const mainHold = (blocker: string, head: string, kind = "gate") =>
  ({ blocker, kind, head, release: { tag: "v3.2.31", sha: "a".repeat(40) }, first_seen: stamp(NOW - 60 * MIN) });
const withInstall = (s: ReturnType<typeof scratch>, install: Record<string, unknown> | null) => {
  const f = join(s.store, "..", "installed.json");
  if (install) writeFileSync(f, JSON.stringify(install));
  return new Stalls(() => true, () => true, null, async () => [], () => s.store, () => s.sync, () => f);
};

test("a held record whose commit a newer install carries no longer shows; one on the installed commit or newer stays", async () => {
  const c = commits();
  const s = scratch();
  writeFileSync(s.sync, JSON.stringify({ held: [
    mainHold("main-permission", c.older, "permission"),
    mainHold("main-hooks", c.installed, "hooks"),
    mainHold("main-checks", c.newer),
    // a release's hold: its own commit is what an install carries
    { blocker: "12", kind: "gate", release: { tag: "v3.2.32", sha: c.older }, first_seen: stamp(NOW - 50 * MIN) },
    // one git can't place in the checkout stays shown
    mainHold("main-trial", "b".repeat(40)),
  ] }));
  const st = withInstall(s, { version: "3.2.31", build: c.installed, source: c.repo });
  expect((await shown(st)).stalls.held.map((h: any) => h.id)).toEqual(["main-hooks", "main-checks", "main-trial"]);
  // the developer's case: the next install, done outside the install step, carries the rest
  writeFileSync(join(s.store, "..", "installed.json"), JSON.stringify({ version: "3.2.31", build: c.newer, source: c.repo }));
  expect((await shown(st)).stalls.held.map((h: any) => h.id)).toEqual(["main-checks", "main-trial"]);
});

test("without a readable install record every held record still shows", async () => {
  const c = commits();
  const s = scratch();
  writeFileSync(s.sync, JSON.stringify({ held: [mainHold("main-permission", c.older, "permission")] }));
  for (const install of [null, { build: c.newer }, { build: "nope", source: c.repo }])
    expect((await shown(withInstall(s, install))).stalls.held.map((h: any) => h.id)).toEqual(["main-permission"]);
});

test("a held install links its run while that run's task is in the snapshot", async () => {
  const s = scratch();
  writeFileSync(s.sync, heldState({ key: "SHOP-22", folder: "/w/shop", held: { blocker: "12" } }));
  expect((await shown(make(s))).stalls).toEqual({
    held: [{ id: "12", what: "v3.2.25 waits on patch #12", since: NOW - 180 * MIN, task: "SHOP-22" }],
  });
});

test("a held install keeps its run's link after the next run selects (the record's own run)", async () => {
  const s = scratch();
  writeFileSync(s.sync, heldState({ key: "SHOP-23", folder: "/w/shop" }, { key: "SHOP-22", folder: "/w/shop" }));
  expect((await shown(make(s))).stalls.held[0].task).toBe("SHOP-22");
});

test("a held install whose run's task the snapshot no longer lists only says it, no link", async () => {
  const s = scratch();
  writeFileSync(s.sync, heldState(null, { key: "SHOP-2", folder: "/w/shop" }));
  const held = (await shown(make(s))).stalls.held[0];
  expect(held.id).toBe("12");
  expect(held.task).toBeUndefined();
});

test("missing, corrupt or too big observation data changes nothing: the very same snapshot", async () => {
  for (const [stalls, sync] of [
    [null, null],
    ['{"version": 1, "at": 1, "stalls": {"shop#22": {"words": "went qu', '{"held": [{"blocker": "12", "first'],
    [file({ "shop#22": { words: "x".repeat(STALLS_MAX) } }), JSON.stringify({ held: [], pad: "x".repeat(2 * 1024 * 1024) })],
    [file({ "shop#22": { words: "went quiet" } }, Date.now() - STALE_MS - MIN), "[1, 2]"],
  ] as const) {
    const s = scratch();
    if (stalls !== null) writeFileSync(stallsAt(s), stalls);
    if (sync !== null) writeFileSync(s.sync, sync);
    expect(await shown(make(s))).toEqual(snapOf());
  }
});

test("switched off it reads nothing and hands the snapshot on untouched, at once", async () => {
  const s = scratch();
  writeFileSync(stallsAt(s), file({ "shop#22": { words: "went quiet" } }));
  writeFileSync(s.sync, heldState(null));
  const on = { v: true };
  let asked = 0;
  const st = make(s, on, async () => { asked++; return { code: 0, stdout: "", stderr: "" }; }, () => ["vm"]);
  expect((await shown(st)).tasks[0].stall).toBeDefined();
  on.v = false;
  const before = snapOf();
  expect(st.apply(before, ROWS)).toBe(before);
  expect(await st.read()).toBe(false);
  expect(asked).toBe(1);
});

test("switched off while the machines are listed: no machine is asked", async () => {
  const s = scratch();
  const on = { v: true };
  let asked = 0;
  const st = make(s, on, async () => { asked++; return { code: 0, stdout: "", stderr: "" }; }, async () => {
    on.v = false;
    return ["vm", "pi"];
  });
  await st.read();
  expect(asked).toBe(0);
});

// ---- other machines -------------------------------------------------------------------------------------------------

test("a linked machine's stalls show on its own tasks, read from its stalls file", async () => {
  const s = scratch();
  const argv: string[][] = [];
  const st = make(s, { v: true }, async (_m, a) => { argv.push(a); return { code: 0, stdout: file({ "shop#9": { words: "far past its 10m", since: 1 } }), stderr: "" }; }, () => ["vm"]);
  let told = 0;
  st.changed = () => { told++; };
  const out = await shown(st);
  expect(told).toBe(1);
  expect(argv[0].join(" ")).toContain(".stall-view/stalls.json");
  expect(out.tasks[2].stall).toEqual({ words: "Far past its 10m", since: 1 });
  // the same key here isn't that machine's
  expect(out.tasks[0].stall).toBeUndefined();
});

test("a slow peer: its read gives up at the deadline, reads never pile up, and the snapshot never waits", async () => {
  const s = scratch();
  writeFileSync(stallsAt(s), file({ "shop#22": { words: "went quiet" } }));
  let calls = 0;
  const st = make(s, { v: true }, () => { calls++; return new Promise(() => {}); }, () => ["vm"]);
  st.deadlineMs = 300;
  const t0 = performance.now();
  const a = st.read(), b = st.read();
  expect(b).toBe(a);
  await Bun.sleep(30);
  // while the peer hangs, the snapshot is built at once, with this machine's stalls
  const t1 = performance.now();
  const out = st.apply(snapOf(), ROWS) as any;
  const applyMs = performance.now() - t1;
  expect(out.tasks[0].stall?.words).toBe("Went quiet");
  expect(applyMs).toBeLessThan(50);
  // it changed: this machine's file was read
  expect(await a).toBe(true);
  const readMs = performance.now() - t0;
  expect(readMs).toBeGreaterThanOrEqual(290);
  expect(readMs).toBeLessThan(1500);
  expect(calls).toBe(1);
  // its call is still out (a core that reconnects would only then answer it): the next rounds ask it nothing more
  await st.read();
  await st.read();
  expect(calls).toBe(1);
});

test("a peer out of reach keeps its last read while fresh; an error answer drops it", async () => {
  const s = scratch();
  let answer: () => Promise<any> = async () => ({ code: 0, stdout: file({ "shop#9": { words: "went quiet" } }), stderr: "" });
  const st = make(s, { v: true }, () => answer(), () => ["vm"]);
  await st.read();
  answer = async () => { throw new Error("link down"); };
  expect((await shown(st)).tasks[2].stall?.words).toBe("Went quiet");
  answer = async () => ({ code: 0, stdout: "{", stderr: "" });
  expect(await shown(st)).toEqual(snapOf());
});

// ---- the overdue waits (dmalis/shepherdr#597) -----------------------------------------------------------------------

/** a stalls file with shepherdr-task's waits beside its stalls (shepherdr_task/overdue.py) */
const withWaits = (waits: Record<string, any>[], stalls: Record<string, unknown> = {}, at = Date.now() - MIN) =>
  JSON.stringify({ version: 1, at, stalls, waits: Object.fromEntries(waits.map((w) => [w.id, w])) });
const wait = (id: string, kind: string, ago: number, more: Record<string, unknown> = {}) =>
  ({ id, kind, since: Date.now() - ago, what: "", cause: null, ...more });
const PLACES = [{ id: "shop", name: "shop" }, { id: "vm/shop", name: "shop" }];
const waitsShown = async (st: Stalls, now?: number) => {
  await st.read();
  return ((st.apply({ ...snapOf(), places: PLACES }, ROWS, now) as any).stalls?.waits ?? []) as any[];
};

test("a stalls file's waits: shepherdr-task's rows, then each stall as a quiet or late row; none of a bad or stale file", () => {
  const text = withWaits([wait("stopped:shop#22:5", "stopped", 3 * MIN, { what: "x", cause: "Out of allowance", task: "shop#22" }),
    { id: "bad", kind: "nope", since: 1 }, { id: "no-since", kind: "held" }],
  { "shop#23": { mark: "late:7", words: "is far past its time", since: 7 }, "shop#24": { words: " ", since: 1 } });
  expect(waitsOf(text, Date.now()).map((w) => [w.id, w.kind, w.cause, w.task])).toEqual([
    ["stopped:shop#22:5", "stopped", "Out of allowance", "shop#22"], ["late:shop#23:7", "late", null, "shop#23"]]);
  for (const t of ["", "{", "[]", withWaits([wait("a", "held", 0)], {}, Date.now() - STALE_MS - 1), "x".repeat(STALLS_MAX + 1)])
    expect(waitsOf(t, Date.now())).toEqual([]);
});

test("each kind shows from its own limit: stops at once, ordinary waits after 5 minutes, another project's after 20", () => {
  expect(LIMITS).toEqual({ stopped: 0, quiet: 0, late: 0, waiting: 5 * MIN, reviewer: 5 * MIN, held: 5 * MIN, ask: 5 * MIN,
    schedule: 5 * MIN, after: 20 * MIN });
});

test("every kind is one row, oldest first, named, with its cause or none, linked to its task or its space's chat", async () => {
  const s = scratch();
  writeFileSync(stallsAt(s), withWaits([
    wait("held:t9:1:0", "held", 6 * MIN, { what: "A message for an Assistant", cause: "the person is writing to it", space: "shop" }),
    wait("held:t9:1:1", "held", 6 * MIN, { what: "A message for an Assistant", space: "shop" }),  // same words: its own wait
    wait("ask:t9:2:0", "ask", 7 * MIN, { what: "A request from blog", space: "shop" }),
    wait("reviewer:t5:1", "reviewer", 8 * MIN, { what: "The reviewer of Share the review checklist", cause: "Codex needs you to sign in", task: "shop#22" }),
    wait("schedule:shop:3:fold:1", "schedule", 9 * MIN, { what: "Nightly export", cause: "its last run is still open", space: "shop" }),
    wait("wait:abc", "waiting", 10 * MIN, { what: "Ask about it", cause: "Checks failed", task: "shop#23" }),
    wait("stopped:shop#22:1", "stopped", 1, { what: "Share the review checklist", cause: "Out of allowance", task: "shop#22" }),
    wait("after:shop#30::vm:SHOP-9", "after", 30 * MIN, { what: "Old title", cause: 'after “Over there” on vm', task: "shop#30", observed: true }),
    // a newer dependency of the same task, still under its limit, never hides the older overdue one
    wait("after:shop#30::vm:SHOP-8", "after", 2 * MIN, { cause: 'after “Newer” on vm', task: "shop#30" }),
    // a task the snapshot no longer has (its project removed): its own waits are none
    wait("stopped:shop#2:1", "stopped", MIN, { task: "shop#2" }),
  ]));
  const rows = await waitsShown(make(s));
  expect(rows.map((w) => [w.kind, w.what, w.cause, w.task ?? null, w.place ?? null, w.observed ?? false])).toEqual([
    ["after", "Waits on vm", 'after “Over there” on vm', "SHOP-30", null, true],
    ["waiting", "Ask about it", "Checks failed", "SHOP-23", null, false],
    ["schedule", "Nightly export", "its last run is still open", null, "shop", false],
    ["reviewer", "The reviewer of Share the review checklist", "Codex needs you to sign in", "SHOP-22", null, false],
    // a message or request for an Assistant names where it goes
    ["ask", "A request from blog to shop", null, null, "shop", false],
    ["held", "A message for shop’s Assistant", "the person is writing to it", null, "shop", false],
    ["held", "A message for shop’s Assistant", null, null, "shop", false],
    ["stopped", "Share the review checklist", "Out of allowance", "SHOP-22", null, false],
  ]);
  expect(new Set(rows.map((w) => w.id)).size).toBe(rows.length);
});

// task "Handoff rows say what"
test("a request with its asker on record keeps its subject, who asked and where it goes; another kind never carries them", async () => {
  const s = scratch();
  writeFileSync(stallsAt(s), withWaits([
    wait("ask:5c2e9a7d10b4f386", "ask", 13 * MIN, { what: "Add a CSV export", from: "blog", by: "Orders report", space: "shop" }),
    wait("ask:81d0f3b6a2c4e957", "ask", 12 * MIN, { what: "Is the button ready?", from: "blog", space: "shop", cause: "its agent is busy" }),
    wait("held:t9:1:0", "held", 6 * MIN, { what: "A message for an Assistant", from: "blog", by: "x", space: "shop" }),
  ]));
  const rows = await waitsShown(make(s));
  expect(rows.map((w) => [w.what, w.cause, w.place ?? null, w.request ?? null])).toEqual([
    ["Add a CSV export", null, "shop", { from: "blog", by: "Orders report", to: "shop" }],
    ["Is the button ready?", "its agent is busy", "shop", { from: "blog", to: "shop" }],
    ["A message for shop’s Assistant", null, "shop", null],
  ]);
});

test("every wait past its limit reaches the page, after each kind's limit: none crowded out, a machine's count carried", async () => {
  const s = scratch();
  // a busy space whose machine kept its oldest and counted 7 newer (overdue.py PER, per kind), next to one wait in shop,
  // and waits not due yet (a dependency under its 20 minutes): they never take an overdue wait's place
  const many = Array.from({ length: 60 }, (_, i) => wait(`held:t${i}:1:0`, "held", (100 + i) * MIN, { space: "vm-only", ...(i === 0 ? { more: 7 } : {}) }));
  const notYet = Array.from({ length: 60 }, (_, i) => wait(`after:shop#30::vm:SHOP-${i}`, "after", (15 + i / 100) * MIN, { task: "shop#30", space: "shop" }));
  writeFileSync(stallsAt(s), withWaits([...many, ...notYet, wait("held:t99:1:0", "held", 6 * MIN, { space: "shop" })]));
  const rows = await waitsShown(make(s));
  expect(rows).toHaveLength(61);
  expect(rows.filter((w) => w.place === "shop").map((w) => [w.kind, w.more ?? 0])).toEqual([["held", 0]]);
  expect(rows.reduce((n, w) => n + (w.more ?? 0), 0)).toBe(7);
  expect(WAITS_KEPT).toBe(50);
});

test("a task waiting on two other projects' tasks, both overdue: one row each, each named", async () => {
  const s = scratch();
  writeFileSync(stallsAt(s), withWaits([
    wait("after:shop#30:vm:API-3", "after", 40 * MIN, { cause: "after “Add the API route” on vm", task: "shop#30" }),
    wait("after:shop#30:vm:API-4", "after", 25 * MIN, { cause: "after “Rate limits” on vm", task: "shop#30" }),
  ]));
  const rows = await waitsShown(make(s));
  expect(rows.map((w) => [w.kind, w.cause, w.task])).toEqual([
    ["after", "after “Add the API route” on vm", "SHOP-30"], ["after", "after “Rate limits” on vm", "SHOP-30"]]);
});

test("Settings says the display limits where the Stalls switch is, as LIMITS has them", () => {
  const hint = PLUGINS.find((p) => p.id === "stalls")!.about!;
  expect(LIMITS.stopped).toBe(0);
  expect(hint).toContain("A stop shows at once");
  expect(hint).toContain(`a waiting task, reviewer, held message or blocked schedule run after ${LIMITS.waiting / MIN} minutes`);
  expect(hint).toContain(`task after ${LIMITS.after / MIN}`);
  for (const k of ["reviewer", "held", "ask", "schedule"] as const) expect(LIMITS[k]).toBe(LIMITS.waiting);
  // a stall keeps its own rules (shepherdr_task/news.py: QUIET_MS 20 minutes; stall_of's late estimate)
  expect(LIMITS.quiet).toBe(0);
  expect(LIMITS.late).toBe(0);
  expect(hint).toContain("after 20 minutes with nothing happening");
  expect(hint).toContain("runs past its own estimate by as much again (at least 20 minutes)");
  // the bound each machine keeps (shepherdr_task/overdue.py PER), and that the rest are counted
  expect(hint).toContain(`A space lists up to ${WAITS_KEPT} waits of each kind, fewer if a machine’s list would pass ${STALLS_MAX / 1024} KB, and counts the overdue rest: shepherdr-task overdue lists every one. Quiet or late working tasks aren’t capped.`);
});

test("under its limit no row; crossing it while the page is open is a change, shown on the next read", async () => {
  const s = scratch();
  writeFileSync(stallsAt(s), withWaits([wait("held:t9:1:0", "held", LIMITS.held - 150, { what: "A message for an Assistant" })]));
  const st = make(s);
  let told = 0;
  st.changed = () => { told++; };
  expect(await waitsShown(st)).toEqual([]);
  const after = told;
  await Bun.sleep(200);
  expect(await st.read()).toBe(true);
  expect(told).toBe(after + 1);
  expect((st.apply(snapOf(), ROWS) as any).stalls.waits.map((w: any) => w.kind)).toEqual(["held"]);
});

test("a wait that clears goes on the next read; one task's own waits are one row (its stop before its stall)", async () => {
  const s = scratch();
  writeFileSync(stallsAt(s), withWaits([wait("stopped:shop#22:1", "stopped", MIN, { task: "shop#22" })],
    { "shop#22": { mark: "quiet:1", words: "went quiet", since: Date.now() - 30 * MIN } }));
  const st = make(s);
  expect((await waitsShown(st)).map((w) => w.kind)).toEqual(["stopped"]);
  writeFileSync(stallsAt(s), withWaits([]));
  expect(await waitsShown(st)).toEqual([]);
});

test("a stall's row only for a plain Working task, and none for a done or archived task's wait", async () => {
  const s = scratch();
  writeFileSync(stallsAt(s), withWaits([wait("wait:d", "waiting", 10 * MIN, { task: "shop#1" })],
    { "shop#23": { mark: "quiet:1", words: "went quiet", since: 1 } }));
  expect(await waitsShown(make(s))).toEqual([]);
});

test("a dependency here and the same one on a linked machine, from tasks of the same name: one row each", async () => {
  const s = scratch();
  const dep = (ago: number) => [wait("after:shop#30:api:API-3", "after", ago, { cause: "after “Add the API route” on api", task: "shop#30" })];
  writeFileSync(stallsAt(s), withWaits(dep(40 * MIN)));
  const peer = withWaits(dep(30 * MIN));
  const st = make(s, { v: true }, async () => ({ code: 0, stdout: peer, stderr: "" }), () => ["vm"]);
  await st.read();
  const snap = { ...snapOf(), places: PLACES, tasks: [...snapOf().tasks, { id: "vm:SHOP-30", name: "Waits there", status: "queued" }] };
  const rows = [...ROWS, { ref: "SHOP-30", slug: "shop", id: 30, folder: "/w/shop", machine: "vm" }];
  const waits = ((st.apply(snap, rows) as any).stalls?.waits ?? []) as any[];
  expect(waits.map((w) => [w.id, w.task])).toEqual([["|after:shop#30:api:API-3", "SHOP-30"], ["vm|after:shop#30:api:API-3", "vm:SHOP-30"]]);
});

test("a linked machine's waits are its own: its task's link and its space, and an older peer's stalls still show", async () => {
  const s = scratch();
  let text = withWaits([wait("stopped:x", "stopped", 10 * MIN, { task: "shop#9" }), wait("held:t3:1:0", "held", 6 * MIN, { space: "shop" })]);
  const st = make(s, { v: true }, async () => ({ code: 0, stdout: text, stderr: "" }), () => ["vm"]);
  expect((await waitsShown(st)).map((w) => [w.id, w.task ?? null, w.place ?? null])).toEqual([
    ["vm|stopped:x", "vm:SHOP-9", null], ["vm|held:t3:1:0", null, "vm/shop"]]);
  // a peer with an older shepherdr-task keeps no waits: its stalls are its rows
  text = file({ "shop#9": { mark: "quiet:1", words: "went quiet", since: Date.now() - 25 * MIN } });
  expect((await waitsShown(st)).map((w) => [w.kind, w.task])).toEqual([["quiet", "vm:SHOP-9"]]);
});

test("a peer out of reach gives no fresh evidence: its last waits stay while fresh, then go", async () => {
  const s = scratch();
  let answer: () => Promise<any> = async () => ({ code: 0, stdout: withWaits([wait("stopped:x", "stopped", 10 * MIN, { task: "shop#9" })]), stderr: "" });
  const st = make(s, { v: true }, () => answer(), () => ["vm"]);
  expect(await waitsShown(st)).toHaveLength(1);
  answer = async () => { throw new Error("link down"); };
  expect(await waitsShown(st)).toHaveLength(1);
  expect(await waitsShown(st, Date.now() + STALE_MS + MIN)).toEqual([]);
});

test("a peer's rows go stale from its file's own time, not from when they were read, and going stale is a change", async () => {
  const s = scratch();
  // saved by its tick just before it would be stale: read fresh, then the peer drops
  let answer: () => Promise<any> = async () => ({ code: 0, stdout: withWaits([wait("stopped:x", "stopped", 10 * MIN, { task: "shop#9" })], {}, Date.now() - STALE_MS + 1000), stderr: "" });
  const st = make(s, { v: true }, () => answer(), () => ["vm"]);
  expect(await waitsShown(st)).toHaveLength(1);
  answer = async () => { throw new Error("link down"); };
  let told = 0;
  st.changed = () => { told++; };
  await Bun.sleep(1100);
  expect(await waitsShown(st)).toEqual([]);
  expect(told).toBe(1);
});

test("the waits are quiet: Needs you, cards and alerts are the very same; switched off, none", async () => {
  const s = scratch();
  writeFileSync(stallsAt(s), withWaits([wait("stopped:shop#22:1", "stopped", MIN, { task: "shop#22" })]));
  const on = { v: true };
  const st = make(s, on);
  await st.read();
  const before = snapOf();
  const out = st.apply(before, ROWS) as any;
  expect(out.stalls.waits).toHaveLength(1);
  expect(out.attention).toBe(before.attention);
  expect(out.alerts).toBe(before.alerts);
  expect(out.inbox).toBe(before.inbox);
  on.v = false;
  expect(st.apply(before, ROWS)).toBe(before);
});

// ---- #883: a wait Shepherdr settles is a stall exactly when the Needs rule says it is late -----------------------------

test("#883: a wait Shepherdr settles shows when its Late after says it is late, never by the list's own limit", async () => {
  const now = Date.now();
  // its worker waits on Shepherdr's decision; Shepherdr runs in its space (web/shared/attention.ts decides whose it is)
  const deciding = (n: number, first: number, lateAfter: number) => ({ id: `SHOP-${n}`, name: `Decision ${n}`, place: "shop", status: "need", state: "need",
    needsAt: first, report: { msg: "Waiting for Shepherdr's decision" }, wait: { id: `w${n}`, gen: 1, kind: "reply", first, deadline: first + lateAfter } });
  const tasks = [
    deciding(41, now - 3 * MIN, 2 * MIN),   // Late after 2 minutes, 3 minutes in: late
    deciding(42, now - 8 * MIN, 15 * MIN),  // Late after 15 minutes, 8 minutes in: on time, though past the list's 5
    deciding(43, now - 30 * MIN, 5 * MIN),  // late, and shepherdr-task kept no row of it (yet)
  ];
  const snap: any = attend({ places: [{ id: "shop", name: "shop", shepherdr: "running" }], machines: [], alerts: [], tasks,
    needs: tasks.map((t) => ({ id: "attention", chat: `${t.id}/worker`, place: "shop", task: t.id, at: t.needsAt, text: t.report.msg, assistantFirst: true })) } as any, now);
  const rows = [41, 42, 43].map((id) => ({ ref: `SHOP-${id}`, slug: "shop", id, folder: "/w/shop", machine: null }));
  const s = scratch();
  writeFileSync(stallsAt(s), withWaits([
    wait("wait:w41", "waiting", 3 * MIN, { what: "Decision 41", cause: "Waits on its Assistant", task: "shop#41" }),
    wait("wait:w42", "waiting", 8 * MIN, { what: "Decision 42", cause: "Waits on its Assistant", task: "shop#42" }),
  ]));
  const st = make(s);
  await st.read();
  const shownWaits = ((st.apply(snap, rows, now) as any).stalls?.waits ?? []) as any[];
  expect(shownWaits.map((w) => [w.task, w.kind, w.cause])).toEqual([
    ["SHOP-43", "waiting", "Waiting for Shepherdr's decision"],
    ["SHOP-41", "waiting", "Waiting for Shepherdr's decision"],
  ]);
  // its since is when it began to wait, as the task's row says
  expect(shownWaits[0].since).toBe(now - 30 * MIN);
});

test("#883: a kept row of an earlier wait never lends its cause or age: the stall is the late wait the task shows now", async () => {
  const now = Date.now();
  const first = now - 3 * MIN;
  const t = { id: "SHOP-44", name: "Decision 44", place: "shop", status: "need", state: "need", needsAt: first,
    report: { msg: "Waiting for Shepherdr's decision" }, wait: { id: "w44b", gen: 2, kind: "reply", first, deadline: first + 2 * MIN } };
  const snap: any = attend({ places: [{ id: "shop", name: "shop", shepherdr: "running" }], machines: [], alerts: [], tasks: [t],
    needs: [{ id: "attention", chat: "SHOP-44/worker", place: "shop", task: t.id, at: first, text: t.report.msg, assistantFirst: true }] } as any, now);
  const s = scratch();
  // the tick's last row is of the task's earlier question, twelve minutes old
  writeFileSync(stallsAt(s), withWaits([wait("wait:w44a", "waiting", 12 * MIN, { what: "Decision 44", cause: "Which branch?", task: "shop#44" })]));
  const st = make(s);
  await st.read();
  const rows = ((st.apply(snap, [{ ref: "SHOP-44", slug: "shop", id: 44, folder: "/w/shop", machine: null }], now) as any).stalls?.waits ?? []) as any[];
  expect(rows.map((w) => [w.task, w.since, w.cause])).toEqual([["SHOP-44", first, "Waiting for Shepherdr's decision"]]);
});

test("Statements never ask: words that ask nothing are no overdue wait within their limit; idle past it, a stall that names them", async () => {
  const now = Date.now();
  // watchremote: "Then I'll hand in", kept as a statement (shepherdr_task/wait_record.py statement()), Late after 15 minutes
  const said = (n: number, first: number) => ({ id: `SHOP-${n}`, name: `Build ${n}`, place: "shop", status: "need", state: "need", needsAt: first,
    report: { msg: "Then I'll hand in" }, wait: { id: `w${n}`, gen: 1, kind: "reply", first, deadline: first + 15 * MIN, statement: true } });
  const tasks = [said(61, now - 8 * MIN), said(62, now - 94 * MIN)];
  const snap: any = attend({ places: [{ id: "shop", name: "shop", shepherdr: "running" }], machines: [], alerts: [], tasks,
    needs: tasks.map((t) => ({ id: "attention", chat: `${t.id}/worker`, place: "shop", task: t.id, at: t.needsAt, text: t.report.msg, assistantFirst: true })) } as any, now);
  const s = scratch();
  // the tick keeps an overdue row of each, past the list's own 5 minutes
  writeFileSync(stallsAt(s), withWaits([
    wait("wait:w61", "waiting", 8 * MIN, { what: "Build 61", cause: "Then I'll hand in", task: "shop#61" }),
    wait("wait:w62", "waiting", 94 * MIN, { what: "Build 62", cause: "Then I'll hand in", task: "shop#62" }),
  ]));
  const st = make(s);
  await st.read();
  const rows = ((st.apply(snap, [61, 62].map((id) => ({ ref: `SHOP-${id}`, slug: "shop", id, folder: "/w/shop", machine: null })), now) as any).stalls?.waits ?? []) as any[];
  expect(rows.map((w) => [w.task, w.since, w.cause])).toEqual([["SHOP-62", now - 94 * MIN, "Its agent stopped after saying “Then I'll hand in”"]]);
});

// ---- an answered wait closes its overdue row ------------------------------------------------------------------------

test("an answered wait is no overdue row, though the tick's kept row still names it; a newer unanswered one is its own", async () => {
  const now = Date.now();
  const first = now - 20 * MIN;
  // the task's worker asked, and its Assistant handed the question up to the person
  const asking = (id: string, gen: number, since: number, up: Record<string, unknown> = {}) => ({ id: "SHOP-50", name: "Group the tasks", place: "shop",
    status: "need", state: "need", needsAt: since, report: { msg: "Which order?" },
    wait: { id, gen, kind: "reply", first: since, deadline: since + 5 * MIN, up: { at: since + MIN, what: "Which order?", lead: id, ...up } } });
  const snapWith = (t: any) => attend({ places: [{ id: "shop", name: "shop", shepherdr: "running" }], machines: [], alerts: [], tasks: [t],
    needs: t.status === "need" ? [{ id: "attention", chat: "SHOP-50/worker", place: "shop", task: t.id, at: t.needsAt, text: t.report.msg, assistantFirst: true }] : [] } as any, now);
  const rows = [{ ref: "SHOP-50", slug: "shop", id: 50, folder: "/w/shop", machine: null }];
  const s = scratch();
  // the tick's kept row of that wait: shepherdr-task keeps it until its agent is seen past the answer
  writeFileSync(stallsAt(s), withWaits([wait("wait:w50", "waiting", 20 * MIN, { what: "Group the tasks", cause: "Which order?", task: "shop#50" })]));
  const st = make(s);
  await st.read();
  const listed = (t: any) => (((st.apply(snapWith(t), rows, now) as any).stalls?.waits ?? []) as any[]).map((w) => [w.id, w.task, w.kind]);
  // open and the person's: one row
  expect(listed(asking("w50", 1, first))).toEqual([["|wait:w50", "SHOP-50", "waiting"]]);
  // answered (shepherdr-task answer settles its hand-up) while still under Needs: no row
  expect(listed(asking("w50", 1, first, { settled: now - MIN }))).toEqual([]);
  // answered, and its agent took the answer and works again: no row, though the kept row lags
  expect(listed({ id: "SHOP-50", name: "Group the tasks", place: "shop", status: "work", state: "work" })).toEqual([]);
  // a newer question, handed up and unanswered: its own row, never the answered one's
  writeFileSync(stallsAt(s), withWaits([
    wait("wait:w50", "waiting", 20 * MIN, { what: "Group the tasks", cause: "Which order?", task: "shop#50" }),
    wait("wait:w51", "waiting", 8 * MIN, { what: "Group the tasks", cause: "And the colours?", task: "shop#50" }),
  ]));
  await st.read();
  expect(listed(asking("w51", 2, now - 8 * MIN))).toEqual([["|wait:w51", "SHOP-50", "waiting"]]);
});
