// Asking the person never stops the Assistant answering its tasks (dmalis/shepherdr#756): an Assistant's own question
// (shepherdr-task alert --ask) is one card under Needs you, on every surface, until it is answered or withdrawn; its
// plain words then add no second one; its answer goes back by shepherdr-task ask-answer. Made-up data.
import { expect, test } from "bun:test";
import { attend } from "./attention.ts";
import { alertsOf } from "./push.ts";
import { glanceOf } from "./glance.ts";
import { answerAsk, askWhere, NO_REV, personAsksOf, readAsks, SET_WITHIN, setAsk, SETTABLE } from "./person-asks.ts";
import { PLUGINS, pluginOn } from "./next.ts";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { attentionOf } from "../web/shared/attention.ts";
import { waiting } from "../web/shared/alerts.ts";
import { needsChats, needsItems } from "../web/shared/needs-open.ts";
import { askingPlaces, asksSent, asksShown, settingAct, settingAnswer } from "../web/shared/person-asks.ts";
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
    // a card saved before Accept left it keeps no Accept
    listOf([ask({ id: "far", space: "p:shop", accept: { task: "k#1", ref: "SD-1", name: "Fix the total" }, asked_again: NOW - min })], { machine: "vm", folder: "/w/far" }),
    listOf([{ id: "x" }, null, ask({ id: "nowords", q: " " })]),
  ]);
  expect(asks.map((a) => a.id)).toEqual(["a1b2c3", "vm:far"]);
  expect(asks[0]).toEqual({ id: "a1b2c3", q: "Ship the new checkout today, or wait for the review?", why: "The review found nothing yet.", place: "p:box:shop", at: NOW - 20 * min,
    choices: ["Ship today", "Wait", "a", "b"] });
  expect(asks[1]).toEqual({ id: "vm:far", q: ask().q, place: "vm/p:shop", at: NOW - 20 * min, again: NOW - min });
  expect(where.get("vm:far")).toEqual({ folder: "/w/far", machine: "vm", ask: "far" });
});

test("an open ask is one action of the person's on every surface, its card in its space's chat, and it pushes", () => {
  const s = surfaces(snapOf({ personAsks: personAsksOf([listOf([ask()])]).asks }));
  expect([s.count, s.space, s.items.length, s.rows, s.badge, s.glance]).toEqual([1, 1, 1, 1, 1, 1]);
  expect(s.items[0]).toEqual({ place: "p:box:shop", card: "ask:a1b2c3", title: "Ship the new checkout today, or wait for the review?", sub: "#shop · Shepherdr asks", since: expect.any(Number) });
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
  // Shepherdr's targeted fix for #756: answered, its reply still on its way to the Assistant (whose last words are
  // still that question): its plain words never come back under Needs you meanwhile
  const pending = { ...plain, personAsks: personAsksOf([listOf([ask({ answered: { at: NOW, text: "Yes", how: "words", told: false } })])]).asks };
  expect(askingPlaces(pending).has("p:box:shop")).toBe(true);
  expect(surfaces(pending).count).toBe(0);
});

test("switched off in Settings › Plugins, a question already asked stays a card and takes its answer", async () => {
  // review of #756: Question cards off stops only new asks (shepherdr-task alert --ask refuses them); one already asked
  // stays under Needs you, answerable, until it is answered or withdrawn, and its chat's plain question adds nothing
  const p = PLUGINS.find((x) => x.id === "person-asks");
  expect(p && !p.always && !p.offByDefault && !p.demo).toBe(true);
  const dir = mkdtempSync(join(tmpdir(), "shep-asks-off-")), file = join(dir, "shepherdr.json");
  writeFileSync(file, JSON.stringify({ everywhere: { plugins_off: ["person-asks"] } }));
  const was = process.env.SHEPHERDR_TASK_SETTINGS;
  process.env.SHEPHERDR_TASK_SETTINGS = file;
  try {
    expect(pluginOn("person-asks")).toBe(false);
    const asked = { what: "Ship the new checkout today?", turn: 7 };
    const plain = snapOf({ places: [place("p:box:root", { home: true }), place("p:box:shop", { asks: asked })] });
    const s = surfaces({ ...plain, personAsks: readAsks([listOf([ask()])]) });
    expect([s.count, s.items[0]!.card]).toEqual([1, "ask:a1b2c3"]);
    const ran: string[][] = [];
    expect(await answerAsk({ ask: "a1b2c3", text: "Yes", rev: NOW - 20 * min }, async (a) => (ran.push(a), { code: 0, stdout: "{}", stderr: "" })))
      .toEqual({ ok: true });
    expect(ran).toEqual([["ask-answer", "a1b2c3", "--rev", String(NOW - 20 * min), "--text=Yes"]]);
  } finally {
    if (was === undefined) delete process.env.SHEPHERDR_TASK_SETTINGS;
    else process.env.SHEPHERDR_TASK_SETTINGS = was;
  }
});

test("the cards' page part has no switch of its own, so the page never leaves an open one out", () => {
  // the page leaves out each plugin named in Settings › Plugins' off list (web/src/boot.ts): the cards' part is named
  // apart from the person-asks switch
  const listed = JSON.parse(readFileSync(join(import.meta.dir, "../web/plugins.json"), "utf8")).plugins as string[];
  expect(listed).toContain("open-asks");
  expect(listed).not.toContain("person-asks");
  expect(PLUGINS.map((x) => x.id)).not.toContain("open-asks");
  expect(readFileSync(join(import.meta.dir, "../web/plugins/open-asks/client.tsx"), "utf8")).toContain("name: 'open-asks',");
});

test("the answer goes back by shepherdr-task ask-answer, where the ask's list lives", async () => {
  readAsks([listOf([ask()]), listOf([ask({ id: "far", space: "p:shop" })], { machine: "vm", folder: "/w/far" })]);
  const calls: any[] = [];
  const ok = async (args: string[], folder: string, machine: string | null) => { calls.push([args, folder, machine]); return { code: 0, stdout: '{"ask":"a1b2c3","answered":true}\n', stderr: "" }; };
  expect(await answerAsk({ ask: "a1b2c3", text: " Ship today ", rev: NOW }, ok)).toEqual({ ok: true });
  expect(await answerAsk({ ask: "vm:far", text: "Wait", rev: NOW }, ok)).toEqual({ ok: true });
  expect(calls).toEqual([[["ask-answer", "a1b2c3", "--rev", String(NOW), "--text=Ship today"], "/w/shop", null], [["ask-answer", "far", "--rev", String(NOW), "--text=Wait"], "/w/far", "vm"]]);
  // refused: a closed one, no words, too many words, and shepherdr-task's own no
  expect(await answerAsk({ ask: "nope", text: "x" }, ok)).toEqual({ ok: false, error: "That question isn't open any more." });
  expect(await answerAsk({ ask: "a1b2c3", text: "  " }, ok)).toMatchObject({ ok: false, error: "Nothing to send." });
  expect((await answerAsk({ ask: "a1b2c3", text: "x".repeat(2001) }, ok) as any).ok).toBe(false);
  const no = async () => ({ code: 1, stdout: '{"error":"That card changed since you saw it."}\n', stderr: "" });
  expect(await answerAsk({ ask: "a1b2c3", text: "Yes", rev: NOW }, no)).toEqual({ ok: false, error: "That card changed since you saw it." });
  // a card that offers no Accept sends none: an Accept on it is words or nothing
  expect(await answerAsk({ ask: "a1b2c3", accept: true }, ok)).toEqual({ ok: false, error: "Nothing to send." });
  expect(calls.length).toBe(2);
  expect(askWhere("a1b2c3")).toEqual({ folder: "/w/shop", machine: null, ask: "a1b2c3" });
});

test("the answer is bound to the card as it showed, and words stay words", async () => {
  // review of #756: its revision goes with it; the words go as one --text= option, so a reply "--accept" is never a
  // flag. Shepherdr's hold on #756: an Accept, a task or a vision pair sent with it is never passed on, and its review:
  // an answer without a revision is refused, never sent unbound
  readAsks([listOf([ask()]), listOf([ask({ id: "far", space: "p:shop" })], { machine: "vm", folder: "/w/far" })]);
  const calls: string[][] = [];
  const ok = async (args: string[]) => { calls.push(args); return { code: 0, stdout: "{}\n", stderr: "" }; };
  const head = "a".repeat(40), base = "b".repeat(40);
  await answerAsk({ ask: "a1b2c3", text: "--accept", rev: NOW - 20 * min }, ok);
  await answerAsk({ ask: "vm:far", text: "Yes", accept: true, rev: NOW, task: "vm:SD-1", head, base }, ok);
  for (const rev of ["1; rm", undefined, 0, -5, 1.5]) expect(await answerAsk({ ask: "a1b2c3", text: "No", rev }, ok)).toEqual({ ok: false, error: NO_REV });
  expect(calls).toEqual([
    ["ask-answer", "a1b2c3", "--rev", String(NOW - 20 * min), "--text=--accept"],
    ["ask-answer", "far", "--rev", String(NOW), "--text=Yes"],
  ]);
});

test("a card that offers a task's Accept: one tap sends only the card and its revision, never a task or commit (layer 10d part 6)", async () => {
  // Feedback ba8f231713: the Accept is bound where the card was asked (person_ask.accepts_of: the task's record as it
  // showed); the page names nothing of the task, so a stale page can't point the tap at another one
  const offers = ask({ id: "acc", accepts: { task: "SD-1", title: "Fix the total", commit: "a".repeat(40), into: "main" } });
  readAsks([listOf([offers])]);
  const { asks } = personAsksOf([listOf([offers])]);
  expect(asks[0]!.accepts).toEqual({ title: "Fix the total" });
  const calls: string[][] = [];
  const ok = async (args: string[]) => { calls.push(args); return { code: 0, stdout: "{}\n", stderr: "" }; };
  expect(await answerAsk({ ask: "acc", accept: true, rev: NOW, task: "SD-9", head: "b".repeat(40), text: "ignored" }, ok)).toEqual({ ok: true });
  expect(await answerAsk({ ask: "acc", accept: true }, ok)).toEqual({ ok: false, error: NO_REV });
  expect(calls).toEqual([["ask-answer", "acc", "--rev", String(NOW), "--accept"]]);
  const no = async () => ({ code: 1, stdout: '{"error":"\\"Fix the total\\" isn\'t accepted. Its card showed commit aaaaaaa into main; it is commit bbbbbbb into main now: nothing accepted."}\n', stderr: "" });
  expect(((await answerAsk({ ask: "acc", accept: true, rev: NOW }, no)) as any).error).toContain("nothing accepted");
});

test("an answer its Assistant hasn't got yet: a quiet card in its space, never counted or pushed", () => {
  // review of #756: no Assistant ran in the space when it was answered, so shepherdr-task keeps it until one does
  const kept = ask({ answered: { at: NOW - min, text: "Ship today", how: "words", told: false } });
  const { asks } = personAsksOf([listOf([kept, ask({ id: "told", answered: { at: NOW, text: "x", how: "words", told: NOW } })])]);
  expect(asks).toEqual([expect.objectContaining({ id: "a1b2c3", sent: { at: NOW - min, text: "Ship today" } })]);
  const snap = snapOf({ personAsks: asks });
  expect(asksSent(snap).map((a) => a.id)).toEqual(["a1b2c3"]);
  expect(asksShown(snap)).toEqual([]);
  const s = surfaces(snap);
  expect([s.count, s.items.length, s.pushes.length, s.badge]).toEqual([0, 0, 0, 0]);
  // held for a busy Assistant (queued), its delivery not confirmed yet: still shown, as on its way
  const going = ask({ answered: { at: NOW - min, text: "Ship today", how: "words", told: false, queued: { to: "t5", at: NOW } } });
  expect(personAsksOf([listOf([going])]).asks[0]!.sent).toEqual({ at: NOW - min, text: "Ship today", waiting: true });
  // its hold failing: said as retried
  const failing = ask({ answered: { at: NOW - min, text: "Ship today", how: "words", told: false, retrying: NOW } });
  expect(personAsksOf([listOf([failing])]).asks[0]!.sent).toEqual({ at: NOW - min, text: "Ship today", retrying: true });
});

test("#928: a setting request carries its setting in its Settings row's words, its project, and where Set writes it", () => {
  const { asks } = personAsksOf([
    listOf([ask({ id: "r1", setting: { key: "tasks.review_rounds", value: 2, was: 1 } }),
      ask({ id: "r2", setting: { key: "tasks.merge", value: "checks", was: "ask" } }),
      // not one shepherdr-task asks for, or garbled: a plain question still, never dropped
      ask({ id: "r3", setting: { key: "tasks.base", value: "dev", was: "" } }), ask({ id: "r4", setting: { key: "tasks.proof", value: { x: 1 }, was: true } })]),
    listOf([ask({ id: "r5", space: "p:shop", setting: { key: "tasks.proof", value: false, was: true } })], { machine: "vm", folder: "/w/far/" }),
  ]);
  const by = Object.fromEntries(asks.map((a) => [a.id, a.setting]));
  expect(by.r1).toEqual({ key: "tasks.review_rounds", label: "Review rounds", value: 2, was: 1, valueWords: "2", wasWords: "1", project: "shop", repo: "/w/shop" });
  expect([by.r2?.label, by.r2?.valueWords, by.r2?.wasWords]).toEqual(["Merge", "On its own when checks pass", "Ask the developer first"]);
  expect([by.r3, by.r4]).toEqual([undefined, undefined]);
  expect(asks.map((a) => a.id)).toContain("r3");
  expect([by["vm:r5"]?.valueWords, by["vm:r5"]?.wasWords, by["vm:r5"]?.project, by["vm:r5"]?.repo]).toEqual(["Off", "On", "far", "vm:/w/far/"]);
  // Set is Settings' own write (the config action Settings › Tasks sends), with the page's own Merge value
  expect(settingAct(by.r1!)).toEqual({ type: "config", place: "repo:/w/shop", key: "review_rounds", value: 2 });
  expect(settingAct(by.r2!)).toEqual({ type: "config", place: "repo:/w/shop", key: "merge", value: "checks" });
  expect(settingAct({ ...by.r2!, value: "ask" }).value).toBe("done");
  expect([settingAnswer(by.r1!, true), settingAnswer(by.r1!, false)]).toEqual(["Set Review rounds to 2.", "Keep Review rounds at 1."]);
});

test("#1154: a card may ask for Land only up to date: its row's words, and Settings' own write of it", () => {
  const { asks } = personAsksOf([listOf([ask({ id: "r6", setting: { key: "tasks.land_up_to_date", value: false, was: true } })])]);
  const s = asks[0]!.setting!;
  expect([s.label, s.valueWords, s.wasWords]).toEqual(["Land only up to date", "Off", "On"]);
  expect(settingAct(s)).toEqual({ type: "config", place: "repo:/w/shop", key: "land_up_to_date", value: false });
  expect([settingAnswer(s, true), settingAnswer(s, false)]).toEqual(["Set Land only up to date to Off.", "Keep Land only up to date at On."]);
});

test("#928: a setting request is the developer's on every surface, as any question card is: one count, one push", () => {
  const s = surfaces(snapOf({ personAsks: readAsks([listOf([ask({ setting: { key: "tasks.review_rounds", value: 2, was: 1 } })])]) }));
  expect([s.count, s.space, s.badge, s.glance, s.pushes.length]).toEqual([1, 1, 1, 1, 1]);
});

test("#928: the keys a card may ask for are the ones shepherdr-task asks for", () => {
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/person_ask.py"), "utf8");
  const keys = [...(py.match(/SETTABLE = \(([^)]*)\)/s)?.[1] ?? "").matchAll(/"([\w.]+)"/g)].map((m) => m[1]);
  expect(keys).toEqual([...SETTABLE]);
});

test("#928's follow-up: Set claims the card, writes only the value it was asked over, then answers with its claim", async () => {
  // the page's copy of the card says Merge to checks; the saved request (what the claim reads under its list's lock) is
  // what is written, never the page's
  readAsks([listOf([ask({ id: "r1", asked_again: NOW, setting: { key: "tasks.merge", value: "checks", was: "ask" } }), ask({ id: "plain" })])]);
  const calls: string[][] = [], wrote: unknown[][] = [];
  let refuse: string | null = null, writeFails: string | null = null;
  const saved = { key: "tasks.merge", value: "decides", was: "ask" };
  const run = async (args: string[]) => {
    calls.push(args);
    if (args.includes("--claim")) return refuse ? { code: 1, stdout: JSON.stringify({ error: refuse }), stderr: "" }
      : { code: 0, stdout: JSON.stringify({ ask: "r1", claim: "c0ffee", space: "p:box:shop", setting: saved }), stderr: "" };
    return { code: 0, stdout: "{}", stderr: "" };
  };
  const write: Parameters<typeof setAsk>[2] = async (a, expected) => { wrote.push([a, expected]); return writeFails ? { ok: false, error: writeFails } : { ok: true }; };
  expect(await setAsk({ ask: "a1b2c3", rev: NOW }, run, write)).toEqual({ ok: false, error: "That question isn't open any more." });
  expect(await setAsk({ ask: "r1", rev: NOW }, run, write)).toEqual({ ok: true });
  expect(calls).toEqual([["ask-answer", "r1", "--rev", String(NOW), "--claim"],
    ["ask-answer", "r1", "--rev", String(NOW), "--claimed", "c0ffee", "--text=Set Merge to Your Assistant decides."]]);
  // Settings' own write (the page's Merge value), bound to the value the card was asked over, checked by the writer
  expect(wrote).toEqual([[{ type: "config", place: "repo:/w/shop", key: "merge", value: "decides" },
    { key: "tasks.merge", was: "ask", repo: "/w/shop", space: "p:box:shop", until: expect.any(Number) }]]);
  // its write lands within SET_WITHIN of the claim, or not at all, well inside the claim's own two minutes
  const until = (wrote[0]![1] as any).until;
  expect(until - Date.now()).toBeGreaterThan(SET_WITHIN - 5_000);
  expect(until - Date.now()).toBeLessThanOrEqual(SET_WITHIN);
  // withdrawn, asked again, already being set or moved before the claim: nothing written, nothing answered
  calls.length = 0; wrote.length = 0; refuse = "That question was withdrawn already: nothing was set.";
  expect(await setAsk({ ask: "r1", rev: NOW }, run, write)).toEqual({ ok: false, error: refuse });
  expect([calls.length, wrote.length]).toEqual([1, 0]);
  // a newer setting between the claim and the write: the writer refuses in the developer's words, the card is freed
  // and nothing is answered
  calls.length = 0; refuse = null; writeFails = "This setting changed since the card showed: Merge is On its own when checks pass now. Nothing was set.";
  expect(await setAsk({ ask: "r1", rev: NOW }, run, write)).toEqual({ ok: false, error: writeFails });
  expect(calls.map((c) => c.slice(2))).toEqual([["--rev", String(NOW), "--claim"], ["--release", "c0ffee"]]);
  // Keep: no claim and no write, only its answer in the row's words
  calls.length = 0; wrote.length = 0; writeFails = null;
  expect(await setAsk({ ask: "r1", rev: NOW, keep: true }, run, write)).toEqual({ ok: true });
  expect(calls).toEqual([["ask-answer", "r1", "--rev", String(NOW), "--text=Keep Merge at Ask the developer first."]]);
  expect(wrote).toEqual([]);
  // no revision, or a plain question: nothing at all
  calls.length = 0;
  expect((await setAsk({ ask: "r1" }, run, write)).ok).toBe(false);
  expect((await setAsk({ ask: "plain", rev: NOW }, run, write)).ok).toBe(false);
  expect(calls).toEqual([]);
});

test("#928's follow-up: a Set's write deadline stays well inside its card's claim (person_ask.py CLAIM_MS)", () => {
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/person_ask.py"), "utf8");
  const m = py.match(/^CLAIM_MS = (\d+) \* (\d+) \* (\d+)$/m);
  const claim = m ? Number(m[1]) * Number(m[2]) * Number(m[3]) : 0;
  expect(claim).toBeGreaterThan(0);
  expect(SET_WITHIN * 2).toBeLessThanOrEqual(claim);
});
