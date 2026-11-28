// The quiet stall view's reads (dmalis/shepherdr#488): only what Shepherdr already recorded, from cached snapshots,
// bounded in size and time. Whatever can't be read (missing, corrupt, too big, stale, a slow or lost peer) is no line,
// and nothing else in the snapshot changes: tasks, counts, cards and alerts stay exactly as they were.
import { expect, test } from "bun:test";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { heldOf, heldWords, Stalls, STALE_MS, STALLS_MAX, stallsOf, type Exec } from "./stalls.ts";

const NOW = Date.UTC(2026, 10, 28, 12);
const MIN = 60_000;
const stamp = (ms: number) => new Date(ms).toISOString().replace(/\.\d+Z$/, "Z");
const file = (stalls: Record<string, unknown>, at = NOW - MIN) => JSON.stringify({ version: 1, at, stalls });

/** a snapshot as the chain hands it on: a Working task, one waiting on the person, a card and an alert */
const snapOf = (): any => ({
  tasks: [
    { id: "SHOP-22", name: "Share the review checklist", status: "work" },
    { id: "SHOP-23", name: "Ask about it", status: "work", action: { kind: "ask", owner: "you" } },
    { id: "vm:SHOP-9", name: "Over there", status: "work" },
    { id: "SHOP-1", name: "Done one", status: "done" },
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
];

const scratch = () => {
  const d = mkdtempSync(join(tmpdir(), "stalls-"));
  mkdirSync(join(d, "store"));
  return { store: join(d, "store"), sync: join(d, "state.json") };
};
const make = (s: ReturnType<typeof scratch>, on = { v: true }, exec: Exec | null = null, machines: string[] = []) =>
  new Stalls(() => on.v, () => true, exec, async () => machines.map((name) => ({ name, state: "live" })), () => s.store, () => s.sync);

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

test("a held record's words are the sync's own (fork/sync/gate.py held_words, without its Held: and full stop)", () => {
  const cases = JSON.parse(readFileSync(join(import.meta.dir, "..", "test", "stalls-held-words.json"), "utf8"));
  for (const c of cases) expect(heldWords(c.rec)).toBe(c.words);
});

test("held records come oldest first, each linked to the run that held it only when the run says so", () => {
  const state = {
    held: [
      { blocker: "ci", release: { tag: "v3.2.25" }, first_seen: stamp(NOW - 60 * MIN) },
      { blocker: "12", release: { tag: "v3.2.25" }, line: "its tests fail", first_seen: stamp(NOW - 180 * MIN) },
      { blocker: "no-stamp" },
    ],
    run: { key: "SD-9", folder: "/w/dev", held: { blocker: "12" } },
  };
  expect(heldOf(JSON.stringify(state))).toEqual([
    { id: "12", what: "v3.2.25 waits on patch #12: its tests fail", since: NOW - 180 * MIN, run: { key: "SD-9", folder: "/w/dev" } },
    { id: "ci", what: "v3.2.25 waits on the ci gate", since: NOW - 60 * MIN, run: null },
  ]);
  for (const text of ["", "{", "[]", '{"held": {}}']) expect(heldOf(text)).toEqual([]);
});

// ---- the snapshot ---------------------------------------------------------------------------------------------------

test("a stalled Working task says so; nothing else in the snapshot changes", () => {
  const s = scratch();
  writeFileSync(join(s.store, ".stalls.json"), file({
    "shop#22": { words: "went quiet: nothing for 25 min", since: NOW - 25 * MIN },
    // one waiting on the person already says what it waits on; a done one isn't working
    "shop#23": { words: "went quiet", since: 1 }, "shop#1": { words: "went quiet", since: 1 },
  }));
  const before = snapOf();
  const out = make(s).apply(before, ROWS, NOW) as any;
  expect(out.tasks[0].stall).toEqual({ words: "Went quiet: nothing for 25 min", since: NOW - 25 * MIN });
  expect(out.tasks.slice(1)).toEqual(snapOf().tasks.slice(1));
  // never counted, carded or alerted: those are the very same as before
  expect(out.attention).toBe(before.attention);
  expect(out.alerts).toBe(before.alerts);
  expect(out.inbox).toBe(before.inbox);
  expect(out.stalls).toBeUndefined();
  expect(before).toEqual(snapOf());
});

test("a held install shows with its run's task when that run is a task here", () => {
  const s = scratch();
  writeFileSync(s.sync, JSON.stringify({
    held: [{ blocker: "12", release: { tag: "v3.2.25" }, first_seen: stamp(NOW - 180 * MIN) }],
    run: { key: "SHOP-22", folder: "/w/shop", held: { blocker: "12" } },
  }));
  expect((make(s).apply(snapOf(), ROWS, NOW) as any).stalls).toEqual({
    held: [{ id: "12", what: "v3.2.25 waits on patch #12", since: NOW - 180 * MIN, task: "SHOP-22" }],
  });
});

test("missing, corrupt or too big observation data changes nothing: the very same snapshot", () => {
  for (const [stalls, sync] of [
    [null, null],
    ['{"version": 1, "at": 1, "stalls": {"shop#22": {"words": "went qu', '{"held": [{"blocker": "12", "first'],
    [file({ "shop#22": { words: "x".repeat(STALLS_MAX) } }), JSON.stringify({ held: [], pad: "x".repeat(2 * 1024 * 1024) })],
    [file({ "shop#22": { words: "went quiet" } }, NOW - STALE_MS - MIN), "[1, 2]"],
  ] as const) {
    const s = scratch();
    if (stalls !== null) writeFileSync(join(s.store, ".stalls.json"), stalls);
    if (sync !== null) writeFileSync(s.sync, sync);
    const before = snapOf();
    expect(make(s).apply(before, ROWS, NOW)).toEqual(snapOf());
  }
});

test("switched off it reads nothing and hands the snapshot on untouched, at once", async () => {
  const s = scratch();
  writeFileSync(join(s.store, ".stalls.json"), file({ "shop#22": { words: "went quiet" } }));
  writeFileSync(s.sync, JSON.stringify({ held: [{ blocker: "12", first_seen: stamp(NOW - MIN) }] }));
  const on = { v: true };
  let asked = 0;
  const st = make(s, on, async () => { asked++; return { code: 0, stdout: "", stderr: "" }; }, ["vm"]);
  expect((st.apply(snapOf(), ROWS, NOW) as any).tasks[0].stall).toBeDefined();
  on.v = false;
  const before = snapOf();
  expect(st.apply(before, ROWS, NOW)).toBe(before);
  expect(await st.read()).toBe(false);
  expect(asked).toBe(0);
});

// ---- other machines -------------------------------------------------------------------------------------------------

test("a linked machine's stalls show on its own tasks", async () => {
  const s = scratch();
  const st = make(s, { v: true }, async () => ({ code: 0, stdout: file({ "shop#9": { words: "far past its 10m", since: 1 } }, Date.now()), stderr: "" }), ["vm"]);
  let told = 0;
  st.changed = () => { told++; };
  expect(await st.read()).toBe(true);
  expect(told).toBe(1);
  const out = st.apply(snapOf(), ROWS) as any;
  expect(out.tasks[2].stall).toEqual({ words: "Far past its 10m", since: 1 });
  // the same key here isn't that machine's
  expect(out.tasks[0].stall).toBeUndefined();
});

test("a slow peer: its read gives up at the deadline, reads never pile up, and the snapshot never waits", async () => {
  const s = scratch();
  writeFileSync(join(s.store, ".stalls.json"), file({ "shop#22": { words: "went quiet" } }, Date.now()));
  let calls = 0;
  const st = make(s, { v: true }, () => { calls++; return new Promise(() => {}); }, ["vm"]);
  st.deadlineMs = 300;
  const t0 = performance.now();
  const a = st.read(), b = st.read();
  expect(b).toBe(a);
  // while the read hangs, the snapshot is built at once, from this machine's file
  const t1 = performance.now();
  const out = st.apply(snapOf(), ROWS) as any;
  const applyMs = performance.now() - t1;
  expect(out.tasks[0].stall?.words).toBe("Went quiet");
  expect(applyMs).toBeLessThan(50);
  expect(await a).toBe(false);
  const readMs = performance.now() - t0;
  expect(readMs).toBeGreaterThanOrEqual(290);
  expect(readMs).toBeLessThan(1500);
  expect(calls).toBe(1);
});

test("a peer out of reach keeps its last read while fresh; an error answer drops it", async () => {
  const s = scratch();
  let answer: () => Promise<any> = async () => ({ code: 0, stdout: file({ "shop#9": { words: "went quiet" } }, Date.now()), stderr: "" });
  const st = make(s, { v: true }, () => answer(), ["vm"]);
  await st.read();
  answer = async () => { throw new Error("link down"); };
  await st.read();
  expect((st.apply(snapOf(), ROWS) as any).tasks[2].stall?.words).toBe("Went quiet");
  answer = async () => ({ code: 0, stdout: "{", stderr: "" });
  await st.read();
  expect(st.apply(snapOf(), ROWS)).toEqual(snapOf());
});
