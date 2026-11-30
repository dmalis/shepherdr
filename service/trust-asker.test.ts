// The trust card names who asks (fork patch, "Work never stalls unseen" 2(b)): the role and task of the exact terminal
// that shows the prompt, from its own shepherdr.role and shepherdr.task labels, never its parent's. Unsure: the plain words.
// The same card id, count, alerts and link as before. Fake data, made-up paths.
import { expect, test } from "bun:test";
import { Compat } from "./compat.ts";
import { alertsOf } from "./push.ts";
import { TRUST } from "../core/screens.js";

const card = (addr: string) => ({ id: `scr-${addr}-1`, addr, cli: "Codex", state: "open", opened: 1000, words: "Trust this folder?",
  all: "/home/me/dev/shop\n\nTrust this folder? Codex can read, edit, and run files here.\n\n› 1. Trust and continue\n  2. Quit",
  choices: [{ label: "Trust and continue" }, { label: "Quit" }], at: 0 });
const row = (o: any = {}) => ({ ref: "SHOP-1", slug: "dev-shop", id: 1, title: "Fix login", section: "working", machine: null,
  folder: "/home/me/dev/shop", list: "shop", kind: "repo", space: "sp1", worker: "t7", started: 500, ...o });
const snapOf = (terms: any[], cards: any[], rows: any[] = [row()]) => {
  const c = new Compat() as any;
  c.terminalsOf = (a: string) => terms.find((k) => k.address === a) ?? null;
  c.terminalsAll = () => terms;
  c.agents = { cached: () => null, fresh: () => ({ sel: null, words: "", label: "", effort: "" }) };
  c.assistantPick = () => null;
  c.watch = { openCards: () => cards, openCard: () => null, cardsOf: () => [] };
  const spaces = [{ id: "sp1", name: "shop", folder: "/home/me/dev/shop", machine: null, assistant: null }];
  return c.snapshot({ host: "mini", user: "me", machines: [], spaces, sections: [], rows });
};
const worker = (labels: Record<string, string> = { "shepherdr.task": "dev-shop#1" }) => ({ address: "t7", labels, state: "live" });
const reviewer = (labels: Record<string, string> = { "shepherdr.task": "dev-shop#1", "shepherdr.role": "reviewer" }, parent = "t7") =>
  ({ address: "t9", parent, labels, state: "live" });
const titles = (snap: any) => snap.needs.map((n: any) => n.question.title);

test("the words: a task's agent by its task's title, a helper by its role and task, unsure the plain title", () => {
  expect(TRUST.titleFor({ role: "worker", task: "Fix login" })).toBe("Fix login asks to trust this folder");
  expect(TRUST.titleFor({ role: "reviewer", task: "Fix login" })).toBe("A reviewer of Fix login asks to trust this folder");
  expect(TRUST.titleFor({ role: "helper", task: "Fix login" })).toBe("A helper of Fix login asks to trust this folder");
  expect(TRUST.titleFor(null)).toBe(TRUST.title);
  expect(TRUST.titleFor({ role: "reviewer", task: " " })).toBe(TRUST.title);
  expect(TRUST.title).toBe("Trust this folder?");
  expect(TRUST.rowFor({ role: "reviewer", task: "Fix login" })).toBe("A reviewer asks to trust this folder");
  expect(TRUST.rowFor({ role: "worker", task: "Fix login" })).toBe(TRUST.title);
  expect(TRUST.rowFor(null)).toBe(TRUST.title);
});

test("its worker's own labels name the task", () => {
  const snap = snapOf([worker()], [card("t7")]);
  expect(titles(snap)).toEqual(["Fix login asks to trust this folder"]);
  // its own row already names the task: the plain words there, as before
  expect(snap.tasks[0].sub).toBe("Trust this folder?");
});

test("a reviewer, the worker's child, is named by its own reviewer label, and its link opens its own terminal", () => {
  const snap = snapOf([worker(), reviewer()], [card("t9")]);
  expect(snap.needs).toHaveLength(1);
  expect(snap.needs[0]).toMatchObject({ id: "scr-t9-1", chat: "SHOP-1/worker", task: "SHOP-1" });
  expect(snap.needs[0].question).toMatchObject({ title: "A reviewer of Fix login asks to trust this folder", terminalChat: "t:t9" });
  // the task's own row names only the role
  expect(snap.tasks[0]).toMatchObject({ status: "need", sub: "A reviewer asks to trust this folder" });
});

test("a worker and its reviewer both asking: two cards, each named by its own terminal", () => {
  const snap = snapOf([worker(), reviewer()], [card("t7"), card("t9")]);
  expect(snap.needs.map((n: any) => [n.id, n.question.title])).toEqual([
    ["scr-t7-1", "Fix login asks to trust this folder"],
    ["scr-t9-1", "A reviewer of Fix login asks to trust this folder"],
  ]);
});

test("on another machine: a reviewer still asking after its worker was replaced keeps its name, alert and link", () => {
  const far = row({ machine: "vm", worker: "vm/t6" });
  const orphan = { address: "vm/t5", parent: "t4", labels: { "shepherdr.task": "dev-shop#1", "shepherdr.role": "reviewer" }, state: "live" };
  const before = snapOf([{ ...orphan, labels: { "shepherdr.role": "reviewer" } }], [card("vm/t5")], [far]);
  const after = snapOf([orphan], [card("vm/t5")], [far]);
  expect(titles(before)).toEqual(["Trust this folder?"]);
  expect(titles(after)).toEqual(["A reviewer of Fix login asks to trust this folder"]);
  expect(after.needs.map((n: any) => [n.id, n.chat])).toEqual([["scr-vm/t5-1", "t:vm/t5"]]);
  expect([...alertsOf(after).keys()]).toEqual([...alertsOf(before).keys()]);
  expect([...alertsOf(after).values()].map((x: any) => x.url)).toEqual([...alertsOf(before).values()].map((x: any) => x.url));
  // the same task key on this machine is another task: never borrowed across machines
  const here = { ...orphan, address: "t5" };
  expect(titles(snapOf([here], [card("t5")], [far]))).toEqual(["Trust this folder?"]);
});

test("unsure stays generic: no labels, another task's label, a label on the parent only, a role that disagrees", () => {
  const generic = (terms: any[], addr: string, rows?: any[]) => expect(titles(snapOf(terms, [card(addr)], rows))).toEqual(["Trust this folder?"]);
  generic([], "t7"); // no terminal known
  generic([worker({})], "t7"); // no shepherdr.task label
  generic([worker({ "shepherdr.task": "dev-shop#2" })], "t7"); // another task's label
  generic([worker({ "shepherdr.task": "dev-shop#1", "shepherdr.role": "reviewer" })], "t7"); // the task's agent labelled a reviewer
  generic([worker(), reviewer({ "shepherdr.role": "reviewer" })], "t9"); // its task label only on its parent, never borrowed
  generic([worker(), reviewer({ "shepherdr.task": "dev-shop#2", "shepherdr.role": "reviewer" })], "t9"); // another task's reviewer
  generic([worker(), reviewer()], "t7", [row({ title: "" })]); // a task with no title
});

test("named or not: the same card id, count, alerts and link", () => {
  const before = snapOf([], [card("t7")]), after = snapOf([worker()], [card("t7")]);
  const strip = (s: any) => s.needs.map((n: any) => ({ ...n, question: { ...n.question, title: "" } }));
  expect(strip(after)).toEqual(strip(before));
  const a = alertsOf(before), b = alertsOf(after);
  expect([...b.keys()]).toEqual([...a.keys()]);
  expect([...b.values()].map((x: any) => x.url)).toEqual([...a.values()].map((x: any) => x.url));
  expect([...b.values()].map((x: any) => x.body)).toEqual(["Fix login asks to trust this folder"]);
});
