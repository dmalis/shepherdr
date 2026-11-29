// dmalis/shepherdr#560 (review round 5): an agent its task's startup wait names, with no status yet, is held on a
// prompt before it began (its CLI's trust or imports Yes/No, or its shell's [Y/n]). A message the person sends from
// its chat then waits for their answer in its terminal, as for a card (#59): nothing is typed, since hc send's Enter
// would pick the highlighted choice. Once it reports a status, sends go in again. Fake data, made-up paths.
import { expect, test } from "bun:test";
import { Compat } from "./compat.ts";
import { act, asking, heldAtStart } from "./actions.ts";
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
  const k = { address: "t7", state: "live", agent: "claude", labels: { "herdr.task": "dev-shop#1" }, status, foreground: { name: "claude", argv: ["claude"], pid: 10 } };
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

test("once it began (a status), or with no startup wait on it, it is not held at its start", () => {
  expect(heldAtStart(hubOf({ state: "idle", app: "claude" }).hub, compatOf([row({ startup_wait: "t7" })]), "t7")).toBe(false);
  expect(heldAtStart(hubOf(null).hub, compatOf([row({ startup_wait: null })]), "t7")).toBe(false);
  expect(heldAtStart(hubOf(null).hub, compatOf([row({ startup_wait: "t8" })]), "t7")).toBe(false);
});
