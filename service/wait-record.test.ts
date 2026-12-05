// fork "Needs you 6a: wait lifecycle": an inferred wait is keyed by the record shepherdr-task keeps where it happens
// (shepherdr_task/wait_record.py), not by a guess from the task's status. The acceptance cases of docs/specs/needs-you.md's
// part 6a, service side. Made-up data.
import { describe, expect, test } from "bun:test";
import { attend } from "./attention.ts";
import { alertsOf, pushChanges } from "./push.ts";
import { waitRecordOf } from "./wait-record.ts";
import { yours } from "../web/shared/attention.ts";

const NOW = 1_800_000_000_000;
const min = 60_000;
const place = (id: string, machine: string, x: any = {}) => ({ id, name: id.split(":").pop(), machine, level: 0, status: "idle", mode: "regular", chat: id, shepherdr: "running", ...x });
const task = (id: string, pl: string, x: any = {}) => ({ id, name: `Task ${id}`, place: pl, status: "need", state: "need", created: "", age: "", at: NOW - 30 * min, needsAt: NOW - 30 * min, agent: { chat: `${id}/worker`, role: "worker", cli: "claude", status: "need", running: true, age: "", note: "" }, ...x });
const rec = (id: string, gen: number, first: number) => ({ id, gen, kind: "reply" as const, first, deadline: first + 5 * min });
const machines = [{ id: "m:box", machine: "box", name: "box", status: "idle", here: true }, { id: "m:vm", machine: "vm", name: "Build box", status: "idle" }];
// a space whose Shepherdr chat isn't running: its inferred waits are the person's at once, so they count and push
const snapOf = (wait: any, x: any = {}) => ({ name: "", host: "box", user: "", demo: false, everything: "p:box:root", machines,
  places: [place("p:box:root", "box", { home: true }), place("p:vm:shop", "vm", { shepherdr: "stopped" })], automations: {}, artifacts: [], asks: {}, settings: [],
  tasks: [task("vm:SHOP-3", "p:vm:shop", { on: "vm", ...(wait ? { wait } : {}) })],
  needs: [{ id: "attention", chat: "vm:SHOP-3/worker", place: "p:vm:shop", task: "vm:SHOP-3", at: NOW - 30 * min, text: "Which colour?", assistantFirst: true }], ...x });
const off = (s: any) => ({ ...s, machines: [machines[0], { ...machines[1], status: "off", unreachableSince: "14:02" }] });

test("only an open record of the kind the service reads now is passed on", () => {
  const raw = { id: "a1b2c3d4e5f60718", gen: 2, kind: "reply", why: "Which colour?", mark: "reply:1", first: NOW - 2 * min, deadline: NOW + 3 * min };
  expect(waitRecordOf(raw, "reply")).toEqual({ id: "a1b2c3d4e5f60718", gen: 2, kind: "reply", first: NOW - 2 * min, deadline: NOW + 3 * min });
  // closed, of another kind than now (shepherdr-task's tick hasn't caught up), or not a record: none
  expect(waitRecordOf({ ...raw, outcome: { how: "moved-on", at: NOW } }, "reply")).toBeUndefined();
  expect(waitRecordOf(raw, "attention")).toBeUndefined();
  expect(waitRecordOf(raw, "asks")).toBeUndefined();
  expect(waitRecordOf({ ...raw, first: "soon" }, "reply")).toBeUndefined();
  expect(waitRecordOf(null, "reply")).toBeUndefined();
});

test("One wait, one since: when its run of waits began is passed on, only when before its own first", () => {
  const raw = { id: "a1b2c3d4e5f60718", gen: 5, kind: "reply", mark: "reply:1", first: NOW - 2 * min, deadline: NOW + 3 * min };
  expect(waitRecordOf({ ...raw, began: NOW - 40 * min }, "reply")?.began).toBe(NOW - 40 * min);
  expect(waitRecordOf({ ...raw, began: NOW - 2 * min }, "reply")?.began).toBeUndefined();
  expect(waitRecordOf({ ...raw, began: NOW }, "reply")?.began).toBeUndefined();
  expect(waitRecordOf({ ...raw, began: "earlier" }, "reply")?.began).toBeUndefined();
});

test("the wait's action is keyed by its record: its id, first seen and deadline", () => {
  const snap = attend(structuredClone(snapOf(rec("w1", 1, NOW - 2 * min))), NOW, new Map());
  expect(yours(snap).map((a) => [a.id, a.since, a.deadline, a.gen])).toEqual([["wait:w1", NOW - 2 * min, NOW + 3 * min, 1]]);
  // a source that keeps no record yet: the old key, from the task's own facts
  expect(yours(attend(structuredClone(snapOf(null)), NOW, new Map())).map((a) => a.id)).toEqual([`wait:vm:SHOP-3:${NOW - 30 * min}`]);
});

test("a replacement question in the same status is a new action, and alerts once", () => {
  const memo = new Map();
  const p1 = alertsOf(attend(structuredClone(snapOf(rec("w1", 1, NOW - 2 * min))), NOW, memo));
  // the same wait read again (a restart of the service or shepherdr-task keeps the record): nothing new
  const p2 = alertsOf(attend(structuredClone(snapOf(rec("w1", 1, NOW - 2 * min))), NOW + min, memo));
  expect(pushChanges(p1, p2, 1)).toEqual([]);
  // a new question, the task still Needs you all along: a new id, so it goes out
  const p3 = alertsOf(attend(structuredClone(snapOf(rec("w2", 2, NOW + 2 * min))), NOW + 2 * min, memo));
  expect([...p3.values()].map((a: any) => a.key ?? a.id).join()).not.toContain("w1");
  expect(pushChanges(p2, p3, 1).length).toBe(1);
});

test("a machine that can't be reached keeps the old row until it is read again", () => {
  const memo = new Map();
  const live = snapOf(rec("w1", 1, NOW - 2 * min));
  const p1 = alertsOf(attend(structuredClone(live), NOW, memo));
  // away: its terminals are gone from the snapshot, only its kept rows remain
  const away = attend(structuredClone({ ...off(live), needs: [] }), NOW + min, memo);
  expect(yours(away).map((a) => [a.id, a.stale])).toEqual([["wait:w1", "Build box"]]);
  const p2 = alertsOf(away);
  expect(pushChanges(p1, p2, 1)).toEqual([]);
  // back, with the same record: the same action, nothing sent again
  const p3 = alertsOf(attend(structuredClone(live), NOW + 2 * min, memo));
  expect(pushChanges(p2, p3, 1)).toEqual([]);
});

// the whole path: the stored task (shepherdr-task's JSON) through the model's row and enrich to the task the projection reads
test("the stored record reaches the task through the model, and only while it is open", async () => {
  const { Model } = await import("./model.ts");
  const { enrich } = await import("./next.ts");
  const wait = { id: "0f1e2d3c4b5a6978", gen: 4, kind: "stopped", why: "Its agent is no longer running.", mark: "stopped:1", first: NOW - 3 * min, deadline: NOW + 2 * min };
  // running with no agent live: the service reads it as stopped, as shepherdr-task did
  const stored = [{ id: 1, title: "Sync stock", state: "running", started: Date.now() - 30 * min, wait }, { id: 2, title: "Old wait", state: "running", started: Date.now() - 30 * min, wait: { ...wait, id: "aa", outcome: { how: "moved-on", at: NOW } } }];
  const m = new Model({ terminals: new Map(), on: () => () => {} } as any, { put: () => {} } as any) as any;
  m.lists = new Map([[null, [{ slug: "app", name: "app", prefix: "APP", folder: "/srv/app", machine: null, tasks: stored }]]]);
  m.value = () => undefined;
  let rows: any[] = [];
  m.onBuild = (b: any) => { rows = b.rows; };
  try { m.build(); } catch { /* the spaces half needs more of the service; the rows are made first */ }
  rows = rows.length ? rows : m.rows;
  if (m.settleTimer) clearTimeout(m.settleTimer);
  expect(rows.map((r: any) => [r.needs, r.x.wait?.id])).toEqual([["stopped", wait.id], ["stopped", "aa"]]);
  const t = (id: number) => ({ id: `APP-${id}`, name: "", place: "sp1", status: "need", state: "need", on: "mini", created: "", age: "" });
  const out: any = enrich({ places: [{ id: "sp1", chat: "p:sp1", name: "app", machine: "mini" }], tasks: [t(1), t(2)], machines: [], needs: [] } as any,
    { spaces: [{ id: "sp1", folder: "/srv/app", machine: null }], rows, archived: [], asked: () => null, reportOf: () => null, config: { plans: [], all: { agents: { Tasks: { agent: "claude" } } } } } as any);
  expect(out.tasks[0].wait).toEqual({ id: wait.id, gen: 4, kind: "stopped", first: NOW - 3 * min, deadline: NOW + 2 * min });
  expect(out.tasks[1].wait).toBeUndefined();
});

test("a wait seen before its record lands stays quiet, then alerts once under the id that lasts", () => {
  const memo = new Map();
  // the service reads it live a moment before shepherdr-task's tick writes its record
  const early = attend(structuredClone(snapOf(null, { tasks: [task("vm:SHOP-3", "p:vm:shop", { on: "vm", waitPending: true })] })), NOW, memo);
  expect(yours(early)).toEqual([]);
  expect(early.tasks[0].action).toMatchObject({ owner: "shepherdr", kind: "wait" });
  const p1 = alertsOf(early);
  const landed = attend(structuredClone(snapOf(rec("w1", 1, NOW))), NOW + 15_000, memo);
  const p2 = alertsOf(landed);
  expect(yours(landed).map((a) => a.id)).toEqual(["wait:w1"]);
  expect(pushChanges(p1, p2, 1).length).toBe(1);
  expect(pushChanges(p2, alertsOf(attend(structuredClone(snapOf(rec("w1", 1, NOW))), NOW + 30_000, memo)), 1)).toEqual([]);
});

test("waitOf: the open record, else pending from a source that keeps them, else nothing", () => {
  const { waitOf } = require("./wait-record.ts");
  const w = { id: "ab", gen: 1, kind: "reply", first: 5, deadline: 10 };
  expect(waitOf({ wait: w, keeps_waits: true }, "reply", true)).toEqual({ wait: w });
  expect(waitOf({ wait: null, keeps_waits: true }, "reply", true)).toEqual({ waitPending: true });
  expect(waitOf({ wait: w, keeps_waits: true }, "attention", true)).toEqual({ waitPending: true });
  expect(waitOf({ wait: null, keeps_waits: true }, "asks", true)).toEqual({});
  expect(waitOf({ wait: null, keeps_waits: false }, "reply", true)).toEqual({});
  expect(waitOf({ wait: w, keeps_waits: true }, "reply", false)).toEqual({});
});

test("a machine back on the list reads as connecting until its task list is read", async () => {
  const { Model } = await import("./model.ts");
  const m = new Model({ terminals: new Map(), on: () => () => {} } as any, { put: () => {} } as any) as any;
  m.lists = new Map([[null, []]]);
  m.value = () => undefined;
  let known: any[] = [];
  m.onBuild = (b: any) => { known = b.known; };
  const build = () => { try { m.build(); } catch { /* the spaces half needs more of the service */ } if (m.settleTimer) clearTimeout(m.settleTimer); };
  m.machines = ["vm"]; m.known = [{ name: "vm", state: "connected" }];
  m.unread = new Set(["vm"]);
  build();
  expect(known).toEqual([{ name: "vm", state: "connecting" }]);
  m.unread.clear();
  build();
  expect(known).toEqual([{ name: "vm", state: "connected" }]);
});

test("#965: a late typed ask's delivery check comes through as shepherdr-task kept it; a garbled one never does", () => {
  const w = { ...rec("w1", 1, NOW - 20 * min), check: { found: "typed", since: NOW - 10 * min, retry: NOW - 9 * min, resent: NOW - 8 * min } };
  expect(waitRecordOf(w, "reply")?.check).toEqual({ found: "typed", since: NOW - 10 * min, retry: NOW - 9 * min, resent: NOW - 8 * min });
  expect(waitRecordOf({ ...w, check: { found: "developer-typing", since: NOW - 3 * min } }, "reply")?.check).toEqual({ found: "developer-typing", since: NOW - 3 * min });
  for (const bad of [{ found: "lost", since: NOW }, { found: "typed" }, "typed", null]) expect(waitRecordOf({ ...w, check: bad }, "reply")?.check).toBeUndefined();
});

// Tasks grouped by who's up: whose step an answered wait waits on (shepherdr-task answer --waits-on) reaches the page as
// shepherdr-task wrote it; anything else is left out, never guessed
test("a wait's waits-on is passed on checked: its four values with words, else none", () => {
  const raw = { ...rec("w1", 1, NOW - 10 * min), on: { whose: "developer", what: "Make a new Cloudflare token", at: NOW - 9 * min } };
  expect(waitRecordOf(raw, "reply")?.on).toEqual({ whose: "developer", what: "Make a new Cloudflare token", at: NOW - 9 * min });
  for (const whose of ["task", "project", "shepherdr"]) expect(waitRecordOf({ ...raw, on: { ...raw.on, whose } }, "reply")?.on?.whose).toBe(whose as never);
  expect(waitRecordOf({ ...raw, on: { ...raw.on, whose: "owner" } }, "reply")?.on).toBeUndefined();
  expect(waitRecordOf({ ...raw, on: { ...raw.on, what: "  " } }, "reply")?.on).toBeUndefined();
  expect(waitRecordOf({ ...raw, on: "developer" }, "reply")?.on).toBeUndefined();
});

describe("dmalis/shepherdr#1121: a wait's condition passes through, checked", () => {
  const raw = (until: unknown) => ({ id: "w1", gen: 1, kind: "reply", first: 1, deadline: 2, on: { whose: "shepherdr", what: "the fix installed", at: 5, until } });
  test("its kind, ref, age, deadline, last check and clearing are kept", () => {
    const u = { id: "u1", kind: "install", ref: "abcdef1", at: 5, deadline: 9, by: "assistant", checked: 7, seen: "installed is 0123456", cleared: { at: 8, what: "installed", token: "secret-ish" } };
    expect(waitRecordOf(raw(u), "reply")?.on?.until).toEqual({ id: "u1", kind: "install", ref: "abcdef1", at: 5, deadline: 9, by: "assistant", checked: 7, seen: "installed is 0123456", cleared: { at: 8, what: "installed" } });
  });
  test("one that isn't a condition is left out, the rest of `on` kept", () => {
    for (const bad of [{ id: "u1", kind: "deploy", ref: "x", at: 5, deadline: 9 }, { id: "u1", kind: "task", ref: "", at: 5, deadline: 9 }, { kind: "task", ref: "A-1", at: 5 }, "install:abc"]) {
      const on = waitRecordOf(raw(bad), "reply")?.on;
      expect(on?.whose).toBe("shepherdr");
      expect(on?.until).toBeUndefined();
    }
  });
});
