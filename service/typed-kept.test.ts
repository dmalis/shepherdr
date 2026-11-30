// dmalis/shepherdr#592: a typed ask hidden under a later wait stays the person's question while its machine can't be
// read, for a page opened during the outage too (nothing shown before): the service's own Needs you projection
// (attend) and keepTyped, as main.ts runs them on every snapshot, then the tray's selector. Made-up data.
import { expect, test } from "bun:test";
import { attend } from "./attention.ts";
import { keepTyped, nextTyped } from "./typed-kept.ts";
import { typedAskOf } from "./typed-ask.ts";
import { openQuestions } from "../web/shared/open-questions.ts";

const NOW = 1_800_000_000_000, min = 60_000;
const SHOP = "p:box:shop";
const place = (id: string, x: any = {}) => ({ id, name: id.split(":").pop(), machine: "box", level: 0, status: "idle", chat: id, shepherdr: "running", ...x });
/** the worker's ask (asks.py cmd_ask), then a later checks wait holding the task's wait record (the ask hidden) */
const task = (id: string, ask: any) => ({ id, name: `Task ${id}`, place: SHOP, status: "need", state: "need", on: "vm", created: "", age: "", at: NOW - 30 * min,
  agent: { chat: `${id}/worker`, role: "worker", cli: "claude", status: "need", running: true, age: "", note: "" },
  wait: { id: `checks-${id}`, gen: 2, kind: "attention", first: NOW - 2 * min, deadline: NOW + 30 * min }, typedAsk: typedAskOf(ask, true) });
const snapAt = (vm: "idle" | "off"): any => ({ name: "", host: "box", user: "", demo: false, everything: "p:box:root",
  machines: [{ id: "m:box", machine: "box", name: "box", status: "idle", here: true }, { id: "m:vm", machine: "vm", name: "vm", status: vm, ...(vm === "off" ? { unreachableSince: "14:02" } : {}) }],
  places: [place("p:box:root", { home: true }), place(SHOP)],
  tasks: [
    // its Ask me after passed before the link dropped: the person's
    task("SHOP-8", { id: "w8", q: "Keep the old sizes?", choices: ["Keep", "Drop"], at: NOW - 20 * min, first: NOW - 20 * min, deadline: NOW - 5 * min, hidden: true }),
    // its Ask me after passes only while the machine is away
    task("SHOP-9", { id: "w9", q: "Rename the flag?", at: NOW - 4 * min, first: NOW - 4 * min, deadline: NOW + 2 * min, hidden: true }),
  ],
  needs: [], automations: {}, artifacts: [], asks: {}, settings: [] });

/** what the service makes of a read at `now` (main.ts alertNewAnd), with this test's own memories */
const serve = (snap: any, now: number, actions: Map<string, any>, asks: Map<string, boolean>) => {
  attend(snap, now, actions);
  keepTyped(snap, now, asks);
  return JSON.parse(JSON.stringify(snap)); // as a page gets it
};

test("a hidden typed ask that was the person's stays a row in a page opened during the outage; none is made theirs then", () => {
  const actions = new Map(), asks = new Map<string, boolean>();
  const live = serve(snapAt("idle"), NOW, actions, asks);
  expect(openQuestions(live, { place: SHOP }, NOW).map((q) => q.id)).toEqual(["typed:w8"]);
  // the link drops; later a fresh tab (it showed nothing) opens, past SHOP-9's Ask me after too
  const away = serve(snapAt("off"), NOW + 10 * min, actions, asks);
  expect(openQuestions(away, { place: SHOP }, NOW + 10 * min)).toMatchObject([{ id: "typed:w8", stale: "vm" }]);
  expect(openQuestions(away, { task: "SHOP-8" }, NOW + 10 * min).map((q) => q.id)).toEqual(["typed:w8"]);
  expect(openQuestions(away, { task: "SHOP-9" }, NOW + 10 * min)).toEqual([]);
  // back: read live again, SHOP-9's passed deadline counts now
  const back = serve(snapAt("idle"), NOW + 11 * min, actions, asks);
  expect(openQuestions(back, { place: SHOP }, NOW + 11 * min).map((q) => q.id)).toEqual(["typed:w8", "typed:w9"]);
});

test("a row is shown only by the service's read, so one shown is one kept: its deadline is read when it passes", () => {
  const actions = new Map(), asks = new Map<string, boolean>();
  // read a moment before SHOP-9's Ask me after (NOW + 2 min)
  const before = serve(snapAt("idle"), NOW + 1 * min, actions, asks);
  // the page renders that read after the deadline: no row yet (the page's clock makes none), so none can vanish later
  expect(openQuestions(before, { task: "SHOP-9" }, NOW + 3 * min)).toEqual([]);
  // the service wakes at the deadline (wakeForTyped) and reads it again: the person's now
  expect(nextTyped(before, NOW + 1 * min)).toEqual({ at: NOW + 2 * min, machines: ["vm"] });
  const due = serve(snapAt("idle"), NOW + 2 * min + 250, actions, asks);
  expect(nextTyped(due, NOW + 2 * min + 250)).toBeUndefined();
  expect(openQuestions(due, { task: "SHOP-9" }, NOW + 3 * min).map((q) => q.id)).toEqual(["typed:w9"]);
  // then the link drops: the row stays, saying so
  const away = serve(snapAt("off"), NOW + 4 * min, actions, asks);
  expect(openQuestions(away, { task: "SHOP-9" }, NOW + 4 * min)).toMatchObject([{ id: "typed:w9", stale: "vm" }]);
  // no wake for a machine that can't be read: its deadline is read once it is back
  const fresh = new Map(), none = new Map<string, boolean>();
  expect(nextTyped(serve(snapAt("off"), NOW, fresh, none), NOW)).toBeUndefined();
});

test("an ask answered or gone is forgotten; its machine's stamp never outlives a live read that says otherwise", () => {
  const actions = new Map(), asks = new Map<string, boolean>();
  serve(snapAt("idle"), NOW, actions, asks);
  expect([...asks.entries()]).toEqual([["w8", true], ["w9", false]]);
  const gone = snapAt("idle");
  gone.tasks = gone.tasks.slice(1);
  serve(gone, NOW, actions, asks);
  expect([...asks.keys()]).toEqual(["w9"]);
  // a stamp the service gave before is taken off on a live read where it is not the person's
  const s = snapAt("idle");
  s.tasks[1].typedAsk.yours = true;
  expect(serve(s, NOW, actions, asks).tasks[1].typedAsk.yours).toBeUndefined();
});
