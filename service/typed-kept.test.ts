// dmalis/shepherdr#592: a typed ask hidden under a later wait stays the person's question while its machine can't be
// read, for a page opened during the outage too (nothing shown before): the service's own Needs you projection
// (attend) and keepTyped, as main.ts runs them on every snapshot, then the tray's selector. Made-up data.
// #883: a typed ask is the person's only while no Shepherdr runs in its space: its Late after passing never makes it
// theirs (it is late, Shepherdr's still).
import { expect, test } from "bun:test";
import { attend } from "./attention.ts";
import { keepTyped } from "./typed-kept.ts";
import { typedAskOf } from "./typed-ask.ts";
import { allQuestions, openQuestions } from "../web/shared/open-questions.ts";

const NOW = 1_800_000_000_000, min = 60_000;
const SHOP = "p:box:shop", DOCS = "p:box:docs";
const place = (id: string, x: any = {}) => ({ id, name: id.split(":").pop(), machine: "box", level: 0, status: "idle", chat: id, shepherdr: "running", ...x });
/** the worker's ask (asks.py cmd_ask), then a later checks wait holding the task's wait record (the ask hidden) */
const task = (id: string, at: string, ask: any) => ({ id, name: `Task ${id}`, place: at, status: "need", state: "need", on: "vm", created: "", age: "", at: NOW - 30 * min,
  agent: { chat: `${id}/worker`, role: "worker", cli: "claude", status: "need", running: true, age: "", note: "" },
  wait: { id: `checks-${id}`, gen: 2, kind: "attention", first: NOW - 2 * min, deadline: NOW + 30 * min }, typedAsk: typedAskOf(ask, true) });
const snapAt = (vm: "idle" | "off"): any => ({ name: "", host: "box", user: "", demo: false, everything: "p:box:root",
  machines: [{ id: "m:box", machine: "box", name: "box", status: "idle", here: true }, { id: "m:vm", machine: "vm", name: "vm", status: vm, ...(vm === "off" ? { unreachableSince: "14:02" } : {}) }],
  // shop's Shepherdr is stopped: its asks are the person's; docs' runs: its asks stay its own, late or not
  places: [place("p:box:root", { home: true }), place(SHOP, { shepherdr: "stopped" }), place(DOCS)],
  tasks: [
    task("SHOP-8", SHOP, { id: "w8", q: "Keep the old sizes?", choices: ["Keep", "Drop"], at: NOW - 20 * min, first: NOW - 20 * min, deadline: NOW - 5 * min, hidden: true }),
    // its Late after passes while the machine is away
    task("DOCS-9", DOCS, { id: "w9", q: "Rename the flag?", at: NOW - 4 * min, first: NOW - 4 * min, deadline: NOW + 2 * min, hidden: true }),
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
  // the link drops; later a fresh tab (it showed nothing) opens, past DOCS-9's Late after too
  const away = serve(snapAt("off"), NOW + 10 * min, actions, asks);
  expect(allQuestions(away, NOW + 10 * min)).toMatchObject([{ id: "typed:w8", stale: "vm" }]);
  expect(openQuestions(away, { task: "SHOP-8" }, NOW + 10 * min).map((q) => q.id)).toEqual(["typed:w8"]);
  expect(openQuestions(away, { task: "DOCS-9" }, NOW + 10 * min)).toEqual([]);
  // back: read live again, DOCS-9 is late, and still its Shepherdr's (#883)
  const back = serve(snapAt("idle"), NOW + 11 * min, actions, asks);
  expect(allQuestions(back, NOW + 11 * min).map((q) => q.id)).toEqual(["typed:w8"]);
});

test("a late typed ask is never the person's while its Shepherdr runs (#883); its Shepherdr stopping makes it theirs", () => {
  const actions = new Map(), asks = new Map<string, boolean>();
  const late = serve(snapAt("idle"), NOW + 30 * min, actions, asks);
  expect(openQuestions(late, { task: "DOCS-9" }, NOW + 30 * min)).toEqual([]);
  const stopped = snapAt("idle");
  stopped.places[2].shepherdr = "stopped";
  expect(openQuestions(serve(stopped, NOW + 31 * min, actions, asks), { task: "DOCS-9" }, NOW + 31 * min).map((q) => q.id)).toEqual(["typed:w9"]);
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
