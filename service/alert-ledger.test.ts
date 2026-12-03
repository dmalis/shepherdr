// fork Needs you 4/6, exact links: what the service remembers of its alerts (service/alert-ledger.ts). Each alert goes
// once per action, never again after a restart or a reconnect; one that came while the service was down still goes; a
// task Ready again is a new alert; a closed action says how it ended. Built on push.ts alertsOf and pushChanges (pinned
// here too).
import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { AlertLedger, CLOSE_AFTER_MS, GONE_GRACE_MS, eventOf } from "./alert-ledger.ts";
import { Inbox } from "./inbox.ts";
import { alertsOf, pushChanges } from "./push.ts";
import { withAttention } from "../web/shared/attention.ts";

const fileIn = () => join(mkdtempSync(join(tmpdir(), "ledger-")), "alerted.json");
const T0 = 1_800_000_000_000;
const q = (id: string) => ({ id, kind: "Question", title: "Deploy now?", choices: [{ label: "Yes" }, { label: "No" }] });
/** a space with one task: asking a question (q), Ready for review (since: its round), or working */
const snapOf = (o: { ask?: string; ready?: number; done?: boolean } = {}, now = T0) => withAttention({
  places: [{ id: "sp1", name: "shop", chat: "sp1", shepherdr: "running" }],
  tasks: [{ id: "SHOP-1", name: "Fix login", status: o.done ? "done" : o.ready ? "ready" : o.ask ? "need" : "work", place: "sp1", at: T0, ...(o.ready ? { needsAt: o.ready } : {}) }],
  needs: o.ask ? [{ id: o.ask, chat: "SHOP-1/worker", place: "sp1", task: "SHOP-1", at: T0, question: q(o.ask) }] : [],
  settings: [], machines: [], last: {}, read: {},
} as any, now);

/** one tick of the service (main.ts alertNew): the alerts made, what goes out, what is kept */
function tick(l: AlertLedger, snap: any, away: (r: { task?: string }) => boolean = () => false) {
  const now = alertsOf(snap);
  const before = l.prior(now);
  let out = before ? pushChanges(before as any, now, 1) : [];
  l.track(snap.attention, away);
  l.keep(now);
  if (!l.save()) { l.unsend(out.map((a) => a.key)); out = []; }
  return out.map((a) => a.key);
}

test("the first run ever sends nothing for what already waits; then what is new goes once", () => {
  let at = T0;
  const l = new AlertLedger(fileIn(), () => at);
  expect(tick(l, snapOf({ ask: "q1" }))).toEqual([]);
  expect(tick(l, snapOf({ ask: "q1" }))).toEqual([]);
  at += 1000;
  expect(tick(l, snapOf({ ask: "q2" }))).toEqual(["need:SHOP-1/worker:q2"]);
  expect(tick(l, snapOf({ ask: "q2" }))).toEqual([]);
});

test("a restart sends nothing again, and what came while it was down still goes", () => {
  const file = fileIn();
  let at = T0;
  const l1 = new AlertLedger(file, () => at);
  tick(l1, snapOf());
  at += 1000;
  expect(tick(l1, snapOf({ ask: "q1" }))).toEqual(["need:SHOP-1/worker:q1"]);
  // kept owner-only, before anything went out
  expect(statSync(file).mode & 0o777).toBe(0o600);
  expect(Object.keys(JSON.parse(readFileSync(file, "utf8")).sent)).toContain("need:SHOP-1/worker:q1");
  // started again: the same question is not new
  const l2 = new AlertLedger(file, () => at);
  expect(tick(l2, snapOf({ ask: "q1" }))).toEqual([]);
  // started again while a new question came meanwhile: that one goes
  const l3 = new AlertLedger(file, () => at);
  expect(tick(l3, snapOf({ ask: "q9" }))).toEqual(["need:SHOP-1/worker:q9"]);
});

test("an alert that blinks out and back within 10 minutes is the same alert; after that it is new", () => {
  let at = T0;
  const l = new AlertLedger(fileIn(), () => at);
  tick(l, snapOf());
  expect(tick(l, snapOf({ ask: "q1" }))).toEqual(["need:SHOP-1/worker:q1"]);
  // its card read again a moment later (a snapshot without it, then with it): nothing again
  at += 5000;
  tick(l, snapOf());
  at += 5000;
  expect(tick(l, snapOf({ ask: "q1" }))).toEqual([]);
  // gone past the grace: a new one
  tick(l, snapOf());
  at += GONE_GRACE_MS + 1;
  tick(l, snapOf());
  expect(tick(l, snapOf({ ask: "q1" }))).toEqual(["need:SHOP-1/worker:q1"]);
});

test("a task Ready again (a new round) is a new alert, though its key is the same", () => {
  let at = T0;
  const l = new AlertLedger(fileIn(), () => at);
  tick(l, snapOf());
  expect(tick(l, snapOf({ ready: T0 + 1 }))).toEqual(["ready:SHOP-1"]);
  at += 60_000;
  tick(l, snapOf());
  at += 60_000;
  expect(tick(l, snapOf({ ready: T0 + 120_000 }))).toEqual(["ready:SHOP-1"]);
});

test("a closed action says how it ended: answered when the person acted on its chat or task, else moved on", () => {
  let at = T0;
  const l = new AlertLedger(fileIn(), () => at);
  tick(l, snapOf({ ask: "q1" }));
  expect(l.outcome("need:SHOP-1/worker:q1")).toBeNull();
  // answered from its card (main.ts: an answer touches its card)
  at += 1000;
  l.touch(["SHOP-1/worker#q1"]);
  at += 1000;
  tick(l, snapOf());
  expect(l.outcome("need:SHOP-1/worker:q1")).toMatchObject({ outcome: "answered", what: "Deploy now?", task: "SHOP-1", card: "q1", place: "sp1" });
  // a second question the agent dropped by itself
  at += 1000;
  tick(l, snapOf({ ask: "q2" }));
  at += 1000;
  tick(l, snapOf());
  expect(l.outcome("need:SHOP-1/worker:q2")?.outcome).toBe("moved");
  // it stays closed past the 20 seconds a snapshot may lack it, and across a restart
  at += CLOSE_AFTER_MS;
  tick(l, snapOf());
  const again = new AlertLedger((l as any).file, () => at);
  expect(again.outcome("need:SHOP-1/worker:q2")?.outcome).toBe("moved");
  expect(again.outcome("need:SHOP-1/worker:q1")?.outcome).toBe("answered");
});

test("an action back within 20 seconds was never closed", () => {
  let at = T0;
  const l = new AlertLedger(fileIn(), () => at);
  tick(l, snapOf({ ask: "q1" }));
  at += 1000;
  tick(l, snapOf());
  at += 1000;
  tick(l, snapOf({ ask: "q1" }));
  at += CLOSE_AFTER_MS + 1;
  tick(l, snapOf({ ask: "q1" }));
  expect(l.outcome("need:SHOP-1/worker:q1")).toBeNull();
});

test("an alert said on screen: its uncut words, its action, its task; an agent's own stays until closed", () => {
  const ready = [...alertsOf(snapOf({ ready: T0 + 1 }))].find(([k]) => k === "ready:SHOP-1")![1];
  expect(eventOf("ready:SHOP-1", ready, 5)).toMatchObject({ key: "ready:SHOP-1", action: "review:SHOP-1:1800000000001", at: 5, topic: "ready", task: "SHOP-1", place: "sp1" });
  expect(eventOf("ready:SHOP-1", ready).sticky).toBeUndefined();
  expect(eventOf("alert:a1", { title: "Fix login · Approve", body: "Code 1234", topic: "needs" }).sticky).toBe(true);
  expect(eventOf("k", { title: "cut…", body: "cut…", full: { title: "Whole title", body: "Whole body" } })).toMatchObject({ title: "Whole title", body: "Whole body" });
});

test("a broken file starts as the first run (nothing is sent for what waits)", () => {
  const file = fileIn();
  require("node:fs").writeFileSync(file, "{not json");
  const l = new AlertLedger(file, () => T0);
  expect(l.known).toBe(false);
  expect(tick(l, snapOf({ ask: "q1" }))).toEqual([]);
});

test("a card answered is answered; another card of the same task that went by itself moved on", () => {
  let at = T0;
  const l = new AlertLedger(fileIn(), () => at);
  tick(l, snapOf({ ask: "q1" }));
  at += 1000;
  // the person answered another card (q0) of this chat, and accepted nothing: q1 went by itself
  l.touch(["SHOP-1/worker#q0", "SHOP-1"]);
  at += 1000;
  tick(l, snapOf());
  expect(l.outcome("need:SHOP-1/worker:q1")?.outcome).toBe("moved");
  // a message in its chat answers what it asked
  at += 1000;
  tick(l, snapOf({ ask: "q2" }));
  at += 1000;
  l.touch(["SHOP-1/worker"]);
  at += 1000;
  tick(l, snapOf());
  expect(l.outcome("need:SHOP-1/worker:q2")?.outcome).toBe("answered");
});

test("a machine away for long: its question isn't closed, nor sent again when it's back", () => {
  let at = T0;
  const l = new AlertLedger(fileIn(), () => at);
  tick(l, snapOf());
  expect(tick(l, snapOf({ ask: "q1" }))).toEqual(["need:SHOP-1/worker:q1"]);
  // its machine can't be read: the snapshot lacks the question for an hour (a restart lost its last read too)
  const away = () => true;
  for (let i = 0; i < 6; i++) { at += GONE_GRACE_MS; tick(l, snapOf(), away); }
  expect(l.outcome("need:SHOP-1/worker:q1")).toBeNull();
  // back, the same question still waiting: nothing again
  at += 1000;
  expect(tick(l, snapOf({ ask: "q1" }))).toEqual([]);
});

test("nothing goes while what was sent can't be kept; it goes once it can", () => {
  let at = T0;
  const dir = mkdtempSync(join(tmpdir(), "ledger-"));
  const l = new AlertLedger(join(dir, "alerted.json"), () => at);
  tick(l, snapOf());
  // the folder can't be written (a full disk, a read-only folder)
  (l as any).file = join(dir, "missing", "alerted.json");
  at += 1000;
  expect(tick(l, snapOf({ ask: "q1" }))).toEqual([]);
  (l as any).file = join(dir, "alerted.json");
  at += 1000;
  expect(tick(l, snapOf({ ask: "q1" }))).toEqual(["need:SHOP-1/worker:q1"]);
});

// Layer 7, part 2 (docs/specs/layers/7-alerts-then-the-outbox.md): an alert is owed from the moment it is kept until its
// bell row is saved and its push has gone (main.ts alertNew). A restart in between tells it again, once.
function tellTick(l: AlertLedger, snap: any, box: Inbox, crash = false, away: (r: { task?: string; place?: string }) => boolean = () => false) {
  const now = alertsOf(snap);
  const before = l.prior(now);
  // one whose push went already (its bell row not yet confirmed) isn't pushed again
  let out = before ? l.unpushed(pushChanges(before as any, now, 1)) : [];
  l.track(snap.attention, away);
  l.keep(now, away);
  l.owe([...out.map((a) => a.key), ...(before ? [...now.keys()].filter((k) => !before.has(k)) : [])], now);
  if (!l.save()) { l.unsend(out.map((a) => a.key)); out = []; }
  if (crash) return out.map((a) => a.key);   // stopped here: kept and owed, its bell row and push never made
  box.record(before as any, now, () => false, l.owing());
  if (!box.saved) return [];
  const going = new Set(out.map((a) => a.key));
  if (box.confirmed) l.paid([...l.owing().keys()].filter((k) => now.has(k) && !going.has(k)));
  // each push settles: paid only once its bell row is confirmed on disk too
  for (const k of going) l.pushed(k, box.confirmed);
  l.save();
  return out.map((a) => a.key);
}

test("an alert kept but never told (a restart came between) goes once after the restart, one bell row", () => {
  const file = fileIn();
  const bell = join(mkdtempSync(join(tmpdir(), "ledger-")), "inbox.json");
  let at = T0;
  const l1 = new AlertLedger(file, () => at);
  tellTick(l1, snapOf(), new Inbox(bell, () => at));
  at += 1000;
  expect(tellTick(l1, snapOf({ ask: "q1" }), new Inbox(bell, () => at), true)).toEqual(["need:SHOP-1/worker:q1"]);
  expect(Object.keys(JSON.parse(readFileSync(file, "utf8")).owed)).toEqual(["need:SHOP-1/worker:q1"]);
  // started again: still owed, so it goes, and only once
  at += 1000;
  const l2 = new AlertLedger(file, () => at);
  const box = new Inbox(bell, () => at);
  expect(tellTick(l2, snapOf({ ask: "q1" }), box)).toEqual(["need:SHOP-1/worker:q1"]);
  expect(box.list().filter((x) => x.key === "need:SHOP-1/worker:q1")).toHaveLength(1);
  expect(tellTick(l2, snapOf({ ask: "q1" }), box)).toEqual([]);
  expect(new AlertLedger(file, () => at).owing().size).toBe(0);
  // stopped after the bell row, before the push: told again once, still one row
  at += 1000;
  expect(tellTick(l2, snapOf({ ask: "q2" }), box, true)).toEqual(["need:SHOP-1/worker:q2"]);
  box.record(l2.prior(alertsOf(snapOf({ ask: "q2" }))) as any, alertsOf(snapOf({ ask: "q2" })), () => false, l2.owing());
  const l3 = new AlertLedger(file, () => at);
  const box3 = new Inbox(bell, () => at);
  expect(tellTick(l3, snapOf({ ask: "q2" }), box3)).toEqual(["need:SHOP-1/worker:q2"]);
  expect(box3.list().filter((x) => x.key === "need:SHOP-1/worker:q2")).toHaveLength(1);
});

test("nothing goes before its bell row is kept; it goes once the list can be saved", () => {
  let at = T0;
  const d = mkdtempSync(join(tmpdir(), "ledger-"));
  const l = new AlertLedger(fileIn(), () => at);
  const box = new Inbox(join(d, "missing", "inbox.json"), () => at);
  tellTick(l, snapOf(), box);
  at += 1000;
  expect(tellTick(l, snapOf({ ask: "q1" }), box)).toEqual([]);
  (box as any).file = join(d, "inbox.json");
  at += 1000;
  expect(tellTick(l, snapOf({ ask: "q1" }), box)).toEqual(["need:SHOP-1/worker:q1"]);
  expect(tellTick(l, snapOf({ ask: "q1" }), box)).toEqual([]);
});

test("an owed alert its machine can't show after a restart stays owed, and goes once when it shows again", () => {
  const file = fileIn();
  const bell = join(mkdtempSync(join(tmpdir(), "ledger-")), "inbox.json");
  let at = T0;
  const l1 = new AlertLedger(file, () => at);
  tellTick(l1, snapOf(), new Inbox(bell, () => at));
  at += 1000;
  tellTick(l1, snapOf({ ask: "q1" }), new Inbox(bell, () => at), true);
  // started again while its machine is away: the first read can't see it
  at += 1000;
  const l2 = new AlertLedger(file, () => at);
  const box = new Inbox(bell, () => at);
  expect(tellTick(l2, snapOf(), box)).toEqual([]);
  expect(new AlertLedger(file, () => at).owing().has("need:SHOP-1/worker:q1")).toBe(true);
  // back: told once, one bell row
  at += 1000;
  expect(tellTick(l2, snapOf({ ask: "q1" }), box)).toEqual(["need:SHOP-1/worker:q1"]);
  expect(tellTick(l2, snapOf({ ask: "q1" }), box)).toEqual([]);
  expect(box.list().filter((x) => x.key === "need:SHOP-1/worker:q1")).toHaveLength(1);
  // one its source cleared (its machine reachable, the question gone for 10 minutes) is owed no more
  at += 1000;
  tellTick(l2, snapOf({ ask: "q2" }), box, true);
  tellTick(l2, snapOf(), box);
  at += GONE_GRACE_MS - 1000;
  tellTick(l2, snapOf(), box);
  expect(l2.owing().has("need:SHOP-1/worker:q2")).toBe(true);
  at += 2000;
  tellTick(l2, snapOf(), box);
  expect(l2.owing().has("need:SHOP-1/worker:q2")).toBe(false);
});

// Codex's audit of the rebuild (2026-12-03): an owed alert was let go after a week whatever its source said, a machine
// that couldn't be reached included. Its debt stays until it is told or its source, reachable, cleared it.
test("an owed alert from a machine away for over a week is still owed when it returns, and goes once", () => {
  const file = fileIn();
  const bell = join(mkdtempSync(join(tmpdir(), "ledger-")), "inbox.json");
  let at = T0;
  const l1 = new AlertLedger(file, () => at);
  tellTick(l1, snapOf(), new Inbox(bell, () => at));
  at += 1000;
  tellTick(l1, snapOf({ ask: "q1" }), new Inbox(bell, () => at), true);
  // started again while its machine is away, and it stays away for over a week
  const away = () => true;
  at += 1000;
  const l2 = new AlertLedger(file, () => at);
  const box = new Inbox(bell, () => at);
  for (let i = 0; i < 8; i++) { at += 86_400_000; expect(tellTick(l2, snapOf(), box, false, away)).toEqual([]); }
  expect(at - T0).toBeGreaterThan(7 * 86_400_000);
  expect(new AlertLedger(file, () => at).owing().has("need:SHOP-1/worker:q1")).toBe(true);
  // back, the question still waiting: told once, one bell row, then paid
  at += 1000;
  expect(tellTick(l2, snapOf({ ask: "q1" }), box)).toEqual(["need:SHOP-1/worker:q1"]);
  expect(tellTick(l2, snapOf({ ask: "q1" }), box)).toEqual([]);
  expect(box.list().filter((x) => x.key === "need:SHOP-1/worker:q1")).toHaveLength(1);
  expect(new AlertLedger(file, () => at).owing().size).toBe(0);
});

// Codex's audit: a push that settled paid its alert while its bell row's save was still unconfirmed, so a crash then
// lost the row with nothing owed. It stays owed (never pushed again) until the row is confirmed.
test("a push whose bell write isn't confirmed stays owed across a restart, and isn't pushed again", () => {
  const file = fileIn();
  const bell = join(mkdtempSync(join(tmpdir(), "ledger-")), "inbox.json");
  let at = T0;
  const l = new AlertLedger(file, () => at);
  const box = new Inbox(bell, () => at);
  tellTick(l, snapOf(), box);
  at += 1000;
  const real = (box as any).save.bind(box);
  (box as any).save = () => { real(); box.confirmed = false; };
  expect(tellTick(l, snapOf({ ask: "q1" }), box)).toEqual(["need:SHOP-1/worker:q1"]);
  // restarted: still owed; the bell's row is confirmed now, and nothing is pushed a second time
  (box as any).save = real;
  at += 1000;
  const l2 = new AlertLedger(file, () => at);
  expect(l2.owing().has("need:SHOP-1/worker:q1")).toBe(true);
  const box2 = new Inbox(bell, () => at);
  expect(tellTick(l2, snapOf({ ask: "q1" }), box2)).toEqual([]);
  expect(box2.list().filter((x) => x.key === "need:SHOP-1/worker:q1")).toHaveLength(1);
  expect(new AlertLedger(file, () => at).owing().size).toBe(0);
});

test("a bell row whose save isn't confirmed stays owed (told again after a restart); confirmed, it's paid", () => {
  const file = fileIn();
  const bell = join(mkdtempSync(join(tmpdir(), "ledger-")), "inbox.json");
  let at = T0;
  const l = new AlertLedger(file, () => at);
  const box = new Inbox(bell, () => at);
  tellTick(l, snapOf(), box);
  at += 1000;
  const real = (box as any).save.bind(box);
  (box as any).save = () => { real(); box.confirmed = false; };
  tellTick(l, snapOf({ ask: "q1" }), box);
  expect(new AlertLedger(file, () => at).owing().has("need:SHOP-1/worker:q1")).toBe(true);
  (box as any).save = real;
  at += 1000;
  tellTick(l, snapOf({ ask: "q1" }), box);
  expect(new AlertLedger(file, () => at).owing().size).toBe(0);
  expect(box.list().filter((x) => x.key === "need:SHOP-1/worker:q1")).toHaveLength(1);
});

// Review round 1: a machine's own alert names no space or task, so nothing can say its machine is reachable again; and
// an owed alert kept by an older version has no source noted. Neither is let go by time: each stays owed until told.
test("an owed alert whose source can't be asked (a machine's own) stays owed however long it is gone", () => {
  const file = fileIn();
  let at = T0;
  const l = new AlertLedger(file, () => at);
  l.keep(new Map());
  l.owe(["machine:m1:down"], new Map([["machine:m1:down", {}]]));
  l.save();
  for (let i = 0; i < 9; i++) { at += 86_400_000; l.keep(new Map()); }
  expect(l.owing().has("machine:m1:down")).toBe(true);
  expect(new AlertLedger(file, () => at).owing().has("machine:m1:down")).toBe(true);
});

// Review round 1: a Ready alert keeps its key across rounds. Round A's push went while its bell row wasn't confirmed;
// round B is a new alert: it is pushed, and gets its own bell row.
test("a new Ready round is pushed and gets its row, though the last round's push left it owed", () => {
  const file = fileIn();
  const bell = join(mkdtempSync(join(tmpdir(), "ledger-")), "inbox.json");
  let at = T0;
  const l = new AlertLedger(file, () => at);
  const box = new Inbox(bell, () => at);
  tellTick(l, snapOf(), box);
  at += 1000;
  const real = (box as any).save.bind(box);
  (box as any).save = () => { real(); box.confirmed = false; };
  expect(tellTick(l, snapOf({ ready: T0 + 1 }), box)).toEqual(["ready:SHOP-1"]);
  at += 60_000;
  (box as any).save = real;
  expect(tellTick(l, snapOf({ ready: T0 + 60_000 }), box)).toEqual(["ready:SHOP-1"]);
  expect(box.list().filter((x) => x.key === "ready:SHOP-1")).toHaveLength(2);
  expect(l.owing().size).toBe(0);
});
