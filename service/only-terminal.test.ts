// dmalis/shepherdr#670: a card only its terminal can answer says why, in one line (core/only-terminal.js): the
// Assistant's question whose hook wait ran out says how long it waited in the app; Claude's own dialog, a start
// screen and Codex's questions say theirs; an agent's own menu keeps its own words. Fake data, made-up paths.
import { expect, test } from "bun:test";
import { Compat, codexQuestion } from "./compat.ts";
import { ONLY_TERMINAL } from "../core/only-terminal.js";

const card = (o: any = {}) => ({ id: "scr-t7-1", addr: "t7", cli: "Claude Code", state: "open", opened: 5_000_000, dialog: true,
  words: "Approve it?", all: "Approve it?\n❯ 1. Yes\n  2. No", choices: [{ label: "Yes" }, { label: "No" }], at: 0, ...o });
const row = { ref: "SHOP-1", slug: "dev-shop", id: 1, title: "Fix login", section: "working", machine: null,
  folder: "/home/me/dev/shop", list: "shop", kind: "repo", space: "sp1", worker: "t7", started: 500 };
const worker = { address: "t7", name: "shop-1", labels: { "shepherdr.task": "dev-shop#1" }, state: "live" };
const needOf = (cards: any[], ends: any[] = []) => {
  const c = new Compat() as any;
  c.terminalsOf = (a: string) => (a === "t7" ? worker : null);
  c.terminalsAll = () => [worker];
  c.agents = { cached: () => null, fresh: () => ({ sel: null, words: "", label: "", effort: "" }) };
  c.assistantPick = () => null;
  c.asks = { of: () => [], open: new Map(), endsOf: (a: string) => (a === "t7" ? ends : []) };
  c.watch = { openCards: () => cards, openCard: (a: string) => cards.find((x) => x.addr === a) ?? null, cardsOf: () => [] };
  const spaces = [{ id: "sp1", name: "shop", folder: "/home/me/dev/shop", machine: null, assistant: null }];
  return c.snapshot({ host: "mini", user: "me", machines: [], spaces, sections: [], rows: [row] }).needs[0];
};

test("Claude's dialog right after its hook question ran out: how long it waited in the app", () => {
  const ends = [{ id: "t7.1.2", terminal: "t7", title: "Approve it?", kind: "questions", at: 3_000_000,
    how: "No answer in the app in 24 hours, so it waits in its terminal", done: 4_997_000 }];
  const q = needOf([card()], ends).question;
  expect(q.title).toBe("Claude Code is waiting for an answer");
  expect(q.onlyTerminal).toBe("This waited 24 hours for an answer in the app, so now only its terminal can answer it.");
});

test("a dialog no hook carried, a start screen, Codex's questions: each says why", () => {
  expect(needOf([card()]).question.onlyTerminal).toBe(ONLY_TERMINAL.dialog("Claude Code"));
  expect(needOf([card({ dialog: false })]).question.onlyTerminal).toBe(ONLY_TERMINAL.start("Claude Code"));
  const cq = codexQuestion({ id: "x1", questions: [{ text: "Which one?", header: "", choices: [{ label: "A" }, { label: "B" }] }] }, "SHOP-1/worker");
  expect(cq.onlyTerminal).toBe("Codex has no hook for its own questions, so only its terminal can answer them.");
});
