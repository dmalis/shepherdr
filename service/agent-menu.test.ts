// An agent on its own menu (fork patch, "Work never stalls unseen" step 4a): a task's agent, its reviewer or a helper
// waiting on Codex's rate-limit model switch is one red Needs you item that names who waits, on what and in which
// terminal; the same card, id, count, alerts and link as the plain in-session dialog card it was; it opens the
// terminal and nothing answers it (no press, no message typed into it). Fake data, made-up paths.
import { expect, test } from "bun:test";
import { Compat } from "./compat.ts";
import { alertsOf } from "./push.ts";
import { act, asking, onOwnMenu } from "./actions.ts";
import { attentionOf } from "../web/shared/attention.ts";
import { Hub } from "./hub.ts";
import { askRecap, forgetAsks } from "./recap.ts";
import { refusal } from "../core/send.js";
import { screens } from "../test/agent-menu-screens.json";

const ALL = "  Approaching rate limits\n  Switch to gpt-6-luna for lower credit usage?\n\n  1. Switch to gpt-6-luna   Uses fewer credits for upcoming turns\n" +
  "  2. Keep current model\n  3. Keep current model (never show again)   Hide future rate limit reminders about switching models";
const card = (addr: string, o: any = {}) => ({ id: `scr-${addr}-1`, addr, cli: "Codex", state: "open", opened: 1000, dialog: true,
  words: "Approaching rate limits\nSwitch to gpt-6-luna for lower credit usage?", all: ALL,
  choices: [{ label: "Switch to gpt-6-luna · Uses fewer credits for upcoming turns" }, { label: "Keep current model" },
    { label: "Keep current model (never show again) · Hide future rate limit reminders about switching models" }], at: 0, ...o });
const row = (o: any = {}) => ({ ref: "SHOP-1", slug: "dev-shop", id: 1, title: "Fix login", section: "working", machine: null,
  folder: "/home/me/dev/shop", list: "shop", kind: "repo", space: "sp1", worker: "t7", started: 500, ...o });
const compatOf = (terms: any[], cards: any[]) => {
  const c = new Compat() as any;
  c.terminalsOf = (a: string) => terms.find((k) => k.address === a) ?? null;
  c.terminalsAll = () => terms;
  c.agents = { cached: () => null, fresh: () => ({ sel: null, words: "", label: "", effort: "" }) };
  c.assistantPick = () => null;
  c.watch = { openCards: () => cards, openCard: (a: string) => cards.find((x) => x.addr === a && x.state === "open") ?? null, cardsOf: () => [] };
  return c;
};
const snapOf = (terms: any[], cards: any[], rows: any[] = [row()]) => {
  const spaces = [{ id: "sp1", name: "shop", folder: "/home/me/dev/shop", machine: null, assistant: null }];
  return compatOf(terms, cards).snapshot({ host: "mini", user: "me", machines: [], spaces, sections: [], rows });
};
const worker = { address: "t7", name: "shop-1", labels: { "shepherdr.task": "dev-shop#1" }, state: "live" };
const reviewer = { address: "t9", name: "shop-1-review", parent: "t7", labels: { "shepherdr.task": "dev-shop#1", "shepherdr.role": "reviewer", "shepherdr.agent": "codex" }, state: "live" };

test("a reviewer on its menu: red, named by its own labels, what it waits on and its terminal, the menu's choices as text", () => {
  const snap = snapOf([worker, reviewer], [card("t9")]);
  expect(snap.needs).toHaveLength(1);
  expect(snap.needs[0]).toMatchObject({ id: "scr-t9-1", chat: "SHOP-1/worker", task: "SHOP-1" });
  const q = snap.needs[0].question;
  expect(q).toMatchObject({ title: "A reviewer of Fix login waits on Codex's rate-limit menu", terminalChat: "t:t9", press: true,
    menu: { id: "rate-limit", cli: "Codex", terminal: "shop-1-review" } });
  expect(q.screen).toBe("Codex asks whether to switch to a cheaper model as it nears its rate limit.\n" +
    "Only you answer it, in its terminal: Shepherdr and its agents never do.\nIt waits in the terminal shop-1-review.");
  expect(q.choices.map((c: any) => c.label)).toEqual(card("t9").choices.map((c: any) => c.label));
  // its task is under Needs you, its row naming only the role (the row already names the task)
  expect(snap.tasks[0]).toMatchObject({ status: "need", sub: "A reviewer waits on Codex's rate-limit menu" });
  expect(attentionOf(snap).actions.filter((a) => a.task === "SHOP-1")).toMatchObject([{ owner: "you", kind: "prompt", what: q.title }]);
});

test("the task's own agent on its menu, and unsure (no labels) the plain words", () => {
  expect(snapOf([worker], [card("t7")]).needs[0].question.title).toBe("Fix login waits on Codex's rate-limit menu");
  const plain = snapOf([], [card("t7")]);
  expect(plain.needs[0].question.title).toBe("Codex waits on its rate-limit menu");
  expect(plain.needs[0].question.menu).toEqual({ id: "rate-limit", cli: "Codex" });
});

test("the same card id, count, alerts and link as the plain dialog card it was; clears with its card", () => {
  const named = snapOf([worker, reviewer], [card("t9")]), plain = snapOf([worker, reviewer], [card("t9", { all: "", words: "Pick one" })]);
  expect(plain.needs[0].question.title).toBe("Codex is waiting for an answer");
  expect(named.needs.map((n: any) => [n.id, n.chat, n.task, n.question.terminalChat])).toEqual(plain.needs.map((n: any) => [n.id, n.chat, n.task, n.question.terminalChat]));
  const a = alertsOf(plain), b = alertsOf(named);
  expect([...b.keys()]).toEqual([...a.keys()]);
  expect([...b.values()].map((x: any) => x.url)).toEqual([...a.values()].map((x: any) => x.url));
  expect([...b.values()].map((x: any) => x.body)).toEqual(["A reviewer of Fix login waits on Codex's rate-limit menu"]);
  // the screen moved on (the watch closed the card): nothing is left
  const gone = snapOf([worker, reviewer], []);
  expect(gone.needs).toEqual([]);
  expect(gone.tasks[0].status).toBe("work");
});

test("nothing answers it: its card's answer is refused, and a message to its agent waits for the person's answer", async () => {
  const c = compatOf([worker, reviewer], [card("t7")]);
  expect(onOwnMenu(c, "t7")).toBe(true);
  const hub: any = { terminals: new Map([["t7", { ...worker, status: { state: "idle" } }]]) };
  expect(asking(hub, c, "t7")).toBe(true);
  // a plain dialog card or none: as before
  expect(onOwnMenu(compatOf([worker], [card("t7", { all: "", words: "Pick one" })]), "t7")).toBe(false);
  expect(asking(hub, compatOf([worker], []), "t7")).toBe(false);
  await expect(act(hub, { type: "answer", chat: "SHOP-1/worker", question: "scr-t7-1", choice: 1 }, c)).rejects.toThrow("Answer it in its terminal.");
});

// Review round 1: every send leaves through Hub.send (a chat message, a reaction, a recap, a secret's or a notice's
// line), which reads the screen last thing, so even one sent before the watch's two reads make the card types nothing.
const MENU = screens.find((s: any) => s.menu === "rate-limit")!.text.join("\n");
const QUOTED = screens.find((s: any) => s.menu === null)!.text.join("\n");
const CODEX_T = { address: "t7", state: "live", agent: "codex", labels: { "shepherdr.agent": "codex", "shepherdr.task": "dev-shop#1" },
  status: { state: "idle", app: "codex" }, foreground: { name: "codex", argv: ["codex"], pid: 10 } };
const linkedOn = (screen: string) => {
  const hub = new Hub("hc"), calls: string[] = [];
  (hub as any).client = { call: async (m: string) => { calls.push(m); return m === "terminal.get" ? CODEX_T : m === "terminal.read" ? { text: screen } : { started: true }; } };
  hub.terminals.set("t7", CODEX_T as any);
  return { hub, calls };
};

test("its menu on the screen now: no send types into it, card or not; held as a question, its words say why", async () => {
  const { hub, calls } = linkedOn(MENU);
  const r = await hub.send("t7", "how is it going?");
  expect(refusal(r)).toEqual({ kind: "blocked", message: "It waits on its own menu: answer that in its terminal first." });
  // a page's message before the card shows (no card yet): held for the answer, nothing typed
  const c = compatOf([worker], []);
  expect(onOwnMenu(c, "t7")).toBe(false);
  expect(await act(hub, { type: "send", addr: "t7", text: "how is it going?" }, c)).toMatchObject({ ok: true, waiting: true });
  // a recap asked of it: refused in those words
  forgetAsks();
  await expect(askRecap(hub, "t7", [{ kind: "agent" }])).rejects.toThrow("It waits on its own menu");
  expect(calls.filter((m) => m === "terminal.send")).toEqual([]);
});

test("words about the menu (quoted findings) are no menu: the send goes", async () => {
  const { hub, calls } = linkedOn(QUOTED);
  expect((await hub.send("t7", "hi")).code).toBe(0);
  expect(calls).toEqual(["terminal.get", "terminal.read", "terminal.send"]);
});
