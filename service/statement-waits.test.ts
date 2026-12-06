// Stalls 4b (docs/specs/never-stalls.md, "What we build now", step 4): red only for a record of an action only the
// person can take. A reply wait read from a worker's words that ask nothing ("Already fixed, to close: #287 …") is its
// no one's (Statements never ask): never the person's, never a wait on Shepherdr, never late; past its limit with its
// agent idle, a stall that is nobody's turn. Only a hand-up makes it the person's. Made-up data.
import { expect, test } from "bun:test";
import { attend, nextHandUp } from "./attention.ts";
import { alertsOf } from "./push.ts";
import { waitRecordOf } from "./wait-record.ts";
import { projectAttention, yours } from "../web/shared/attention.ts";

const NOW = 1_800_000_000_000;
const min = 60_000;
const place = (id: string, x: any = {}) => ({ id, name: id.split(":").pop(), machine: "box", level: 0, status: "idle", mode: "regular", chat: id, shepherdr: "running", ...x });
const task = (id: string, pl: string, x: any = {}) => ({ id, name: `Task ${id}`, place: pl, status: "need", state: "need", created: "", age: "", at: NOW - 30 * min, needsAt: NOW - 30 * min, agent: { chat: `${id}/worker`, role: "worker", cli: "claude", status: "need", running: true, age: "", note: "" }, ...x });
// opened 20 minutes ago: its 5-minute deadline long gone
const rec = (x: any = {}) => ({ id: "5a7e0e17c0ffee00", gen: 1, kind: "reply" as const, first: NOW - 20 * min, deadline: NOW - 15 * min, ...x });
const snapOf = (wait: any, x: any = {}) => ({ name: "", host: "box", user: "", demo: false, everything: "p:box:root",
  machines: [{ id: "m:box", machine: "box", name: "box", status: "idle", here: true }],
  places: [place("p:box:root", { home: true }), place("p:box:shop")], automations: {}, artifacts: [], asks: {}, settings: [],
  tasks: [task("SHOP-3", "p:box:shop", { wait })],
  needs: [{ id: "attention", chat: "SHOP-3/worker", place: "p:box:shop", task: "SHOP-3", at: NOW - 20 * min, text: "Already fixed, to close: #287 #288", assistantFirst: true }], ...x });
const actionOf = (snap: any) => projectAttention(snap, NOW).actions.find((a) => a.id === "wait:5a7e0e17c0ffee00")

test("the record says it is a statement only for a reply wait that says so", () => {
  const raw = { ...rec(), why: "Already fixed, to close: #287 #288", mark: "words:already fixed, to close: #287 #288", statement: true };
  expect(waitRecordOf(raw, "reply")?.statement).toBe(true);
  expect(waitRecordOf({ ...raw, statement: "yes" }, "reply")?.statement).toBeUndefined();
  expect(waitRecordOf({ ...raw, kind: "attention" }, "attention")?.statement).toBeUndefined();
  expect("statement" in waitRecordOf({ ...raw, statement: undefined }, "reply")!).toBe(false);
});

test("a statement past its deadline is a stall that is nobody's: never late, never counted, never pushed", () => {
  const snap = attend(structuredClone(snapOf(rec({ statement: true }))), NOW, new Map());
  const a = actionOf(snap)!;
  expect([a.owner, a.up, a.statement, "deadline" in a, "late" in a]).toEqual(["shepherdr", undefined, "stalled", false, false]);
  expect(snap.tasks[0].action?.statement).toBe("stalled");
  expect(yours(snap)).toEqual([]);
  expect([...alertsOf(snap).keys()].filter((k) => String(k).includes("5a7e0e17c0ffee00"))).toEqual([]);
});

test("the same wait asking something is late once its deadline passed, and still its Shepherdr's (#883)", () => {
  const snap = attend(structuredClone(snapOf(rec())), NOW, new Map());
  expect(yours(snap)).toEqual([]);
  expect(actionOf(snap)).toMatchObject({ owner: "shepherdr", late: true });
});

test("a statement its Shepherdr handed up is the person's at once", () => {
  const up = { at: NOW - min, what: "Should this go out today?", lead: "5a7e0e17c0ffee00" };
  const snap = attend(structuredClone(snapOf(rec({ statement: true, up }))), NOW, new Map());
  expect(yours(snap).map((a) => [a.id, a.up, a.what])).toEqual([["wait:5a7e0e17c0ffee00", "asked", "Should this go out today?"]]);
});

test("a statement with no Shepherdr running in its space is still no one's: a stall once past its limit, never a question", () => {
  const s = snapOf(rec({ statement: true }));
  s.places = [place("p:box:root", { home: true }), place("p:box:shop", { shepherdr: "stopped" })];
  const snap = attend(structuredClone(s), NOW, new Map());
  expect(yours(snap)).toEqual([]);
  expect(actionOf(snap)?.statement).toBe("stalled");
});

test("within its limit a statement keeps its deadline only so the service wakes when it passes", () => {
  const snap = attend(structuredClone(snapOf(rec({ statement: true, deadline: NOW + 5 * min }))), NOW, new Map());
  expect(actionOf(snap)).toMatchObject({ owner: "shepherdr", statement: "working", deadline: NOW + 5 * min });
  expect(nextHandUp(snap.attention!.actions)?.at).toBe(NOW + 5 * min);
  expect(yours(snap)).toEqual([]);
});
