// dmalis/shepherdr#560 (review round 5): an agent its task's startup wait names, with no status yet, is held on a
// prompt before it began (its CLI's trust or imports Yes/No, or its shell's [Y/n]). A message the person sends from
// its chat then waits for their answer in its terminal, as for a card (#59): nothing is typed, since hc send's Enter
// would pick the highlighted choice. Once it reports a status, sends go in again. Fake data, made-up paths.
import { expect, test } from "bun:test";
import { Compat } from "./compat.ts";
import { act, asking, forgetHeld, heldAtStart } from "./actions.ts";
import { Hub } from "./hub.ts";

const IMPORTS = "Allow external CLAUDE.md file imports?\n\n❯ 1. Yes, allow external imports\n  2. No, disable external imports\n\nEnter to confirm · Esc to exit";
const row = (x: any = {}) => ({ ref: "SHOP-1", slug: "dev-shop", id: 1, title: "Fix login", section: "needs", needs: "asks", machine: null,
  folder: "/srv/shop", list: "shop", kind: "repo", space: "sp1", worker: "t7", started: 500, x });
const compatOf = (rows: any[]) => {
  const c = new Compat() as any;
  c.terminalsOf = () => null;
  c.terminalsAll = () => [];
  c.agents = { cached: () => null, fresh: () => ({ sel: null, words: "", label: "", effort: "" }) };
  c.assistantPick = () => null;
  c.watch = { openCards: () => [], openCard: () => null, cardsOf: () => [] };
  const spaces = [{ id: "sp1", name: "shop", folder: "/srv/shop", machine: null, assistant: null }];
  c.snapshot({ host: "mini", user: "me", machines: [], spaces, sections: [], rows });
  return c;
};
const hubOf = (status: any) => {
  const k = { address: "t7", state: "live", agent: "claude", labels: { "shepherdr.task": "dev-shop#1" }, status, foreground: { name: "claude", argv: ["claude"], pid: 10 } };
  const hub = new Hub("hc"), calls: string[] = [];
  (hub as any).client = { call: async (m: string) => { calls.push(m); return m === "terminal.get" ? k : m === "terminal.read" ? { text: IMPORTS } : { started: true }; } };
  hub.terminals.set("t7", k as any);
  return { hub, calls };
};

test("Claude on its start screen with the task's startup wait on it: a Send waits for the person, nothing is typed", async () => {
  const { hub, calls } = hubOf(null);
  const c = compatOf([row({ startup_wait: "t7" })]);
  expect(heldAtStart(hub, c, "t7")).toBe(true);
  expect(asking(hub, c, "t7")).toBe(true);
  expect(await act(hub, { type: "send", addr: "t7", text: "go ahead" }, c)).toMatchObject({ ok: true, waiting: true });
  expect(calls.filter((m) => m === "terminal.send")).toEqual([]);
});

// review round 6: its task's wait cleared (Mark as done, the next news pass) while the prompt stays open is no answer:
// the message goes only once that agent reports a status, across a service restart too
const tick = () => Bun.sleep(2400);
const world = () => {
  const w = hubOf(null), screen = { text: IMPORTS }, k = w.hub.terminals.get("t7") as any;
  (w.hub as any).client = { call: async (m: string) => { w.calls.push(m); return m === "terminal.get" ? k : m === "terminal.read" ? screen : { started: true }; } };
  const c = compatOf([row({ startup_wait: "t7" })]);
  const clear = () => c.snapshot({ host: "mini", user: "me", machines: [], spaces: [{ id: "sp1", name: "shop", folder: "/srv/shop", machine: null, assistant: null }], sections: [],
    rows: [{ ...row({ startup_wait: null }), section: "done" }] });
  const begin = () => { k.status = { state: "idle", app: "claude" }; screen.text = "❯ "; };
  return { ...w, c, clear, begin };
};

test("its task's wait cleared while the prompt stays open: still held; it goes once its agent began", async () => {
  forgetHeld(true);
  const w = world();
  expect(await act(w.hub, { type: "send", addr: "t7", text: "go ahead", cid: "sw-1" }, w.c)).toMatchObject({ ok: true, waiting: true });
  w.clear();
  expect(heldAtStart(w.hub, w.c, "t7")).toBe(false);
  await tick();
  await tick();
  expect(w.calls.filter((m) => m === "terminal.send")).toEqual([]);
  expect(await act(w.hub, { type: "send-state", cid: "sw-1" }, w.c)).toMatchObject({ state: "waiting" });
  w.begin();
  await tick();
  await tick();
  expect(w.calls.filter((m) => m === "terminal.send").length).toBeGreaterThan(0);
  forgetHeld(true);
}, 20000);

test("a service restart keeps it held at its start", async () => {
  forgetHeld(true);
  const w = world();
  await act(w.hub, { type: "send", addr: "t7", text: "go ahead", cid: "sw-2" }, w.c);
  forgetHeld(); // a restart: read from disk again on the next action
  w.clear();
  await act(w.hub, { type: "send-state", cid: "other" }, w.c);
  await tick();
  await tick();
  expect(w.calls.filter((m) => m === "terminal.send")).toEqual([]);
  w.begin();
  await tick();
  await tick();
  expect(w.calls.filter((m) => m === "terminal.send").length).toBeGreaterThan(0);
  forgetHeld(true);
}, 20000);

test("once it began (a status), or with no startup wait on it, it is not held at its start", () => {
  expect(heldAtStart(hubOf({ state: "idle", app: "claude" }).hub, compatOf([row({ startup_wait: "t7" })]), "t7")).toBe(false);
  expect(heldAtStart(hubOf(null).hub, compatOf([row({ startup_wait: null })]), "t7")).toBe(false);
  expect(heldAtStart(hubOf(null).hub, compatOf([row({ startup_wait: "t8" })]), "t7")).toBe(false);
});
