// Asking the person never stops the Assistant answering its tasks (dmalis/shepherdr#756): an Assistant's own question
// (shepherdr-task alert --ask) is one card under Needs you, on every surface, until it is answered or withdrawn; its
// plain words then add no second one; its answer goes back by shepherdr-task ask-answer. Made-up data.
import { expect, test } from "bun:test";
import { attend } from "./attention.ts";
import { alertsOf } from "./push.ts";
import { glanceOf } from "./glance.ts";
import { answerAsk, askWhere, personAsksOf, readAsks } from "./person-asks.ts";
import { attentionOf } from "../web/shared/attention.ts";
import { waiting } from "../web/shared/alerts.ts";
import { needsChats, needsItems } from "../web/shared/needs-open.ts";
import { acceptable, askingPlaces } from "../web/shared/person-asks.ts";
import { needsCount } from "../web/shared/view.ts";

const NOW = 1_800_000_000_000;
const min = 60_000;
const place = (id: string, x: any = {}) => ({ id, name: id.split(":").pop(), machine: "box", level: 0, status: "idle", mode: "regular", chat: id, shepherdr: "running", ...x });
const snapOf = (x: any = {}) => ({ name: "", host: "box", user: "", demo: false, everything: "p:box:root", machines: [{ id: "m:box", machine: "box", name: "box", status: "idle", here: true }],
  places: [place("p:box:root", { home: true }), place("p:box:shop")], tasks: [], needs: [], automations: {}, artifacts: [], asks: {}, settings: [], last: { "p:box:root": 4, "p:box:shop": 7 }, read: {}, ...x });

/** a task list as the service reads it, with its asks */
const listOf = (asks: any[], x: any = {}) => ({ folder: "/w/shop", name: "shop", tasks: [], person_asks: asks, ...x });
const ask = (x: any = {}) => ({ id: "a1b2c3", q: "Ship the new checkout today, or wait for the review?", space: "p:box:shop", at: NOW - 20 * min, ...x });

function surfaces(s: any) {
  const snap = attend(structuredClone(s), NOW, new Map());
  const alerts = alertsOf(snap);
  return {
    snap, alerts,
    count: needsCount(snap),
    space: needsCount(snap, "p:box:shop"),
    items: needsItems(snap),
    rows: needsChats(snap, [""]).length,
    badge: waiting(snap, NOW).count,
    glance: glanceOf(snap, alerts, NOW).counts.needs,
    pushes: [...alerts.values()].filter((a: any) => !a.muted && a.waits),
  };
}

test("the service reads the open asks of each list: the answered and withdrawn ones are gone, another machine's carry its name", () => {
  const { asks, where } = personAsksOf([
    listOf([ask({ why: "The review found nothing yet.", choices: ["Ship today", "Wait", "", "a", "b", "c"] }), ask({ id: "old", answered: { at: NOW, text: "Yes" } }), ask({ id: "gone", withdrawn: NOW })]),
    listOf([ask({ id: "far", space: "p:shop", accept: { task: "k#1", ref: "SD-1", name: "Fix the total" }, asked_again: NOW - min })], { machine: "vm", folder: "/w/far" }),
    listOf([{ id: "x" }, null, ask({ id: "nowords", q: " " })]),
  ]);
  expect(asks.map((a) => a.id)).toEqual(["a1b2c3", "vm:far"]);
  expect(asks[0]).toEqual({ id: "a1b2c3", q: "Ship the new checkout today, or wait for the review?", why: "The review found nothing yet.", place: "p:box:shop", at: NOW - 20 * min,
    choices: ["Ship today", "Wait", "a", "b"] });
  expect(asks[1]).toMatchObject({ place: "vm/p:shop", again: NOW - min, accept: { task: "vm:SD-1", name: "Fix the total" } });
  expect(where.get("vm:far")).toEqual({ folder: "/w/far", machine: "vm", ask: "far" });
});

test("an open ask is one action of the person's on every surface, its card in its space's chat, and it pushes", () => {
  const s = surfaces(snapOf({ personAsks: personAsksOf([listOf([ask()])]).asks }));
  expect([s.count, s.space, s.items.length, s.rows, s.badge, s.glance]).toEqual([1, 1, 1, 1, 1, 1]);
  expect(s.items[0]).toEqual({ place: "p:box:shop", card: "ask:a1b2c3", title: "Ship the new checkout today, or wait for the review?", sub: "Shepherdr asks" });
  const a = attentionOf(s.snap).actions.find((x) => x.kind === "ask")!;
  expect(a).toMatchObject({ id: "ask:a1b2c3", owner: "you", chat: "p:box:shop", card: "ask:a1b2c3" });
  expect(s.pushes.map((p: any) => [p.title, p.body, p.topic])).toEqual([["#shop · Needs you", "Ship the new checkout today, or wait for the review?", "needs"]]);
});

test("its space's Notify Off keeps its push in the bell, quiet", () => {
  const settings = [{ name: "Notifications", level: "p:box:shop", rows: [{ key: "notify", value: "Off" }] }];
  const s = surfaces(snapOf({ settings, personAsks: personAsksOf([listOf([ask()])]).asks }));
  expect(s.count).toBe(1);
  expect([...s.alerts.values()].filter((a: any) => a.action === "ask:a1b2c3").map((a: any) => !!a.muted)).toEqual([true]);
});

test("a re-ask keeps one card: the same id, the new words", () => {
  const s = surfaces(snapOf({ personAsks: personAsksOf([listOf([ask({ q: "Ship it today?", asked_again: NOW - min })])]).asks }));
  expect(s.count).toBe(1);
  expect(s.items[0]!.card).toBe("ask:a1b2c3");
  expect(s.items[0]!.title).toBe("Ship it today?");
});

test("answered or withdrawn, or from a space this machine doesn't list: no card, nothing counts", () => {
  for (const x of [{ answered: { at: NOW, text: "Ship today", how: "text" } }, { withdrawn: NOW }, { space: "p:box:gone" }]) {
    const s = surfaces(snapOf({ personAsks: personAsksOf([listOf([ask(x)])]).asks }));
    expect([s.count, s.items.length, s.pushes.length]).toEqual([0, 0, 0]);
  }
});

test("its plain words add no second action: the card says it", () => {
  // the Assistant also ended its turn on a question in plain words, as before the card
  const asked = { what: "Ship the new checkout today?", turn: 7 };
  const plain = snapOf({ places: [place("p:box:root", { home: true }), place("p:box:shop", { asks: asked })] });
  expect(surfaces(plain).count).toBe(1);
  const both = { ...plain, personAsks: personAsksOf([listOf([ask()])]).asks };
  expect(askingPlaces(both).has("p:box:shop")).toBe(true);
  const s = surfaces(both);
  expect(s.count).toBe(1);
  expect(s.items[0]!.card).toBe("ask:a1b2c3");
});

test("an Accept card's button shows only while the task is Ready and not being accepted", () => {
  const a = personAsksOf([listOf([ask({ accept: { task: "k#1", ref: "SD-1", name: "Fix the total" } })])]).asks[0]!;
  const t = (x: any) => [{ id: "SD-1", status: "ready", ...x }];
  expect(acceptable(a, t({}) as any)).toBe(true);
  expect(acceptable(a, t({ accepting: true }) as any)).toBe(false);
  expect(acceptable(a, t({ status: "done" }) as any)).toBe(false);
  expect(acceptable(a, [])).toBe(false);
  const s = surfaces(snapOf({ personAsks: [a] }));
  expect(s.items[0]!.sub).toBe("Accept Fix the total");
});

test("the answer goes back by shepherdr-task ask-answer, where the ask's list lives", async () => {
  readAsks([listOf([ask()]), listOf([ask({ id: "far", space: "p:shop" })], { machine: "vm", folder: "/w/far" })]);
  const calls: any[] = [];
  const ok = async (args: string[], folder: string, machine: string | null) => { calls.push([args, folder, machine]); return { code: 0, stdout: '{"ask":"a1b2c3","answered":true}\n', stderr: "" }; };
  expect(await answerAsk({ ask: "a1b2c3", text: " Ship today " }, ok)).toEqual({ ok: true });
  expect(await answerAsk({ ask: "vm:far", accept: true }, ok)).toEqual({ ok: true });
  expect(calls).toEqual([[["ask-answer", "a1b2c3", "Ship today"], "/w/shop", null], [["ask-answer", "far", "--accept"], "/w/far", "vm"]]);
  // refused: a closed one, no words, too many words, and shepherdr-task's own no
  expect(await answerAsk({ ask: "nope", text: "x" }, ok)).toEqual({ ok: false, error: "That question isn't open any more." });
  expect(await answerAsk({ ask: "a1b2c3", text: "  " }, ok)).toMatchObject({ ok: false, error: "Nothing to send." });
  expect((await answerAsk({ ask: "a1b2c3", text: "x".repeat(2001) }, ok) as any).ok).toBe(false);
  const no = async () => ({ code: 1, stdout: '{"error":"Not accepted: its checks failed. The question stays open."}\n', stderr: "" });
  expect(await answerAsk({ ask: "a1b2c3", accept: true }, no)).toEqual({ ok: false, error: "Not accepted: its checks failed. The question stays open." });
  expect(calls.length).toBe(2);
  expect(askWhere("a1b2c3")).toEqual({ folder: "/w/shop", machine: null, ask: "a1b2c3" });
});
