// dmalis/shepherdr#731: a hand-up's answer is claimed once in the service for every task the question holds. Two picks
// at once (two devices, Shepherdr not running so the answer waits) end with one answer for all its tasks and the other
// told it lost and what won; a choice Herdr does itself is done on every task's own wait; an answer that didn't go keeps
// its Retry after a restart and after its hand-up is gone, and a Retry never sends what went in. Made-up data.
import { afterAll, beforeEach, expect, test } from "bun:test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { drop, forget, pick, stamp } from "./hand-up-answer.ts";
import { ANSWER_KEEP } from "./send-once.ts";

const was = process.env.SHEPHERDR_DATA;
process.env.SHEPHERDR_DATA = mkdtempSync(join(tmpdir(), "hand-up-answer-"));
afterAll(() => { if (was === undefined) delete process.env.SHEPHERDR_DATA; else process.env.SHEPHERDR_DATA = was; });
beforeEach(() => forget(true));

const NOW = Date.now();
/** a snapshot with one hand-up over tasks a and b (each its own wait), asked at `at` */
const snapOf = (x: { at?: number; acts?: Record<string, string>; open?: boolean } = {}) => ({
  places: [{ id: "p:box:shop", chat: "p:box:shop" }],
  tasks: [{ id: "a", wait: { id: "aaaa01" } }, { id: "b", wait: { id: "bbbb02" } }],
  attention: { actions: x.open === false ? [] : [{ id: "wait:aaaa01", up: "asked", place: "p:box:shop", task: "a", tasks: ["a", "b"],
    handUp: { lead: "aaaa01", at: x.at ?? NOW - 60_000, what: "Which plan?", choices: ["Plan A", "Plan B"], ...(x.acts ? { acts: x.acts } : {}) } }] },
}) as any;
const quiet = () => ({ state: "unknown" });
const answers = (snap: any) => snap.handUpAnswers.map((x: any) => ({ choice: x.choice, tasks: x.tasks, state: x.state }));

test("two picks at once with Shepherdr not running: one answer for every task, and the other told it lost and what won", async () => {
  stamp(snapOf(), quiet);
  const calls: any[] = [];
  let let_go!: () => void;
  const gate = new Promise<void>((r) => (let_go = r));
  // Shepherdr isn't running: the send is slow (it starts Shepherdr), then waits its turn
  const run = async (b: any) => { calls.push(b); if (b.type === "send") { await gate; return { ok: true, waiting: true }; } return { ok: true }; };
  const first = pick({ lead: "aaaa01", choice: "Plan A", task: "a" }, run);
  const second = pick({ lead: "aaaa01", choice: "Plan B", task: "b" }, run);
  let_go();
  const [one, two] = await Promise.all([first, second]);
  expect(one).toEqual({ ok: true, state: "waiting", tasks: ["a", "b"] });
  expect(two).toEqual({ ok: false, error: "“Plan B” wasn’t sent: “Plan A” was picked first, for every task this question holds.", won: "Plan A" });
  // one message, the winner's, under one id
  expect(calls.filter((c) => c.type === "send").map((c) => c.text)).toEqual(["“Which plan?”: Plan A"]);
  // waiting its turn: Shepherdr takes the hand-up back once it has it, not here
  expect(calls.filter((c) => c.type === "task-handup-settled")).toEqual([]);
  const s = snapOf();
  // the service holds it for Shepherdr's turn
  stamp(s, () => ({ state: "waiting" }));
  expect(answers(s)).toEqual([{ choice: "Plan A", tasks: ["a", "b"], state: "waiting" }]);
  // the same pick again (the other device's Retry, or a lost reply) sends nothing more
  expect(await pick({ lead: "aaaa01", choice: "Plan A", task: "b" }, run)).toEqual({ ok: true, state: "waiting", tasks: ["a", "b"] });
  expect(calls.filter((c) => c.type === "send").length).toBe(1);
});

test("a choice that went in is taken back on every task the question holds", async () => {
  stamp(snapOf(), quiet);
  const calls: any[] = [];
  const r = await pick({ lead: "aaaa01", choice: "Plan B", task: "b" }, async (b) => { calls.push(b); return { ok: true }; });
  expect(r).toEqual({ ok: true, state: "went", tasks: ["a", "b"] });
  expect(calls.map((c) => [c.type, c.chat, c.wait ?? c.replyTask])).toEqual([["send", "p:box:shop", "b"], ["task-handup-settled", "a/worker", "aaaa01"], ["task-handup-settled", "b/worker", "aaaa01"]]);
});

test("a choice Herdr does itself is done on each task's own wait; answered already counts only after its own lost reply", async () => {
  stamp(snapOf({ acts: { "Plan A": "review_more" } }), quiet);
  const calls: any[] = [];
  // task a's reply is lost (it was done there); the Retry hears "answered already" from a: this answer's own
  let lost = true;
  const run = async (b: any) => {
    calls.push(b);
    if (b.type === "task-decide" && b.chat === "a/worker") { if (lost) { lost = false; throw new Error("The link dropped."); } return { ok: false, error: "That wait on Task a is answered already: nothing sent again." }; }
    return { ok: true };
  };
  expect(await pick({ lead: "aaaa01", choice: "Plan A", task: "a" }, run)).toMatchObject({ ok: true, state: "failed" });
  expect(await pick({ lead: "aaaa01", choice: "Plan A", task: "a" }, run)).toEqual({ ok: true, state: "went", tasks: ["a", "b"] });
  expect(calls.filter((c) => c.type === "task-decide").map((c) => [c.chat, c.wait, c.act])).toEqual([["a/worker", "aaaa01", "review_more"], ["a/worker", "aaaa01", "review_more"], ["b/worker", "bbbb02", "review_more"]]);
  expect(calls.some((c) => c.type === "send")).toBe(false);
});

test("a task answered another way stops a choice Herdr does: nothing is done on the rest, and it says which", async () => {
  stamp(snapOf({ acts: { "Plan A": "review_more" } }), quiet);
  const calls: any[] = [];
  const run = async (b: any) => { calls.push(b); return b.type === "task-decide" && b.chat === "a/worker" ? { ok: false, error: "That wait on Task a is answered already: nothing sent again." } : { ok: true }; };
  expect(await pick({ lead: "aaaa01", choice: "Plan A", task: "a" }, run)).toMatchObject({ ok: true, state: "failed" });
  const s = snapOf({ acts: { "Plan A": "review_more" } });
  stamp(s, quiet);
  expect(s.handUpAnswers[0].error).toContain("a was answered another way meanwhile");
  // task b got no decision of its own
  expect(calls.filter((c) => c.type === "task-decide").map((c) => c.chat)).toEqual(["a/worker"]);
});

test("a choice Herdr does isn't done on a task no longer waiting on the question: nothing goes, on any task", async () => {
  // a plain no from task a (it isn't reachable): nothing reached it
  stamp(snapOf({ acts: { "Plan A": "review_more" } }), quiet);
  let calls: any[] = [];
  expect(await pick({ lead: "aaaa01", choice: "Plan A" }, async (b) => { calls.push(b); return { ok: false, error: "Task a's agent isn't running." }; })).toMatchObject({ ok: true, state: "failed" });
  // task b leaves the question meanwhile (answered in its own chat): the Retry does nothing on a either
  const s = snapOf({ acts: { "Plan A": "review_more" } });
  s.attention.actions[0].tasks = ["a"];
  stamp(s, quiet);
  calls = [];
  expect(await pick({ lead: "aaaa01", choice: "Plan A" }, async (b) => { calls.push(b); return { ok: true }; })).toMatchObject({ ok: true, state: "failed" });
  expect(calls).toEqual([]);
});

test("an answer that surely went nowhere gives way to another pick; the first confirmed one wins", async () => {
  stamp(snapOf(), quiet);
  const sent: string[] = [];
  // Shepherdr's chat says no outright: nothing reached it
  expect(await pick({ lead: "aaaa01", choice: "Plan A" }, async (b) => (b.type === "send" ? { ok: false, error: "That chat isn't open." } : { ok: true }))).toMatchObject({ ok: true, state: "failed" });
  expect(await pick({ lead: "aaaa01", choice: "Plan B" }, async (b: any) => { if (b.type === "send") sent.push(b.text); return { ok: true }; })).toEqual({ ok: true, state: "went", tasks: ["a", "b"] });
  expect(sent).toEqual(["“Which plan?”: Plan B"]);
  // now Plan A loses
  expect(await pick({ lead: "aaaa01", choice: "Plan A" }, async () => ({ ok: true }))).toMatchObject({ ok: false, won: "Plan B" });
});

test("a waiting answer lost with a restart becomes unknown with Retry; a Retry after its send went in, even hours later, sends nothing", async () => {
  stamp(snapOf(), quiet);
  const sent: string[] = [];
  const run = async (b: any) => { if (b.type === "send") { sent.push(b.cid); return { ok: true, waiting: true }; } return { ok: true }; };
  await pick({ lead: "aaaa01", choice: "Plan A" }, run);
  // the service restarts: what it held for Shepherdr's turn is gone with it
  forget();
  let s = snapOf();
  stamp(s, quiet);
  expect(answers(s)).toEqual([{ choice: "Plan A", tasks: ["a", "b"], state: "unknown" }]);
  // its receipt says it went in after all (held messages are noted on disk, kept as long as the answer's Retry)
  s = snapOf();
  stamp(s, () => ({ state: "went" }));
  expect(answers(s)[0].state).toBe("went");
  expect(sent.length).toBe(1);
  // the same with the Retry pressed before a build saw it go in: the receipt is checked first
  forget(true);
  stamp(snapOf(), quiet);
  await pick({ lead: "aaaa01", choice: "Plan A" }, run);
  forget();
  let receipt = "unknown";
  stamp(snapOf(), () => ({ state: receipt }));
  receipt = "went";
  expect(await pick({ lead: "aaaa01", choice: "Plan A" }, run)).toEqual({ ok: true, state: "went", tasks: ["a", "b"] });
  expect(sent.length).toBe(2);
});

test("a pick whose question was taken back before the service had it goes as the page saw it: words only", async () => {
  stamp(snapOf({ open: false }), quiet);
  const calls: any[] = [];
  const run = async (b: any) => { calls.push(b); return { ok: true }; };
  expect(await pick({ lead: "aaaa01", choice: "Plan A", task: "b", what: "Which plan?", tasks: ["a", "b"], chat: "p:box:shop" }, run)).toEqual({ ok: true, state: "went", tasks: ["a", "b"] });
  expect(calls[0]).toMatchObject({ type: "send", chat: "p:box:shop", text: "“Which plan?”: Plan A", replyTask: "b" });
  // without the chat (a choice Herdr does on a wait), nothing goes
  forget(true);
  stamp(snapOf({ open: false }), quiet);
  expect((await pick({ lead: "aaaa01", choice: "Plan A", what: "Which plan?", tasks: ["a", "b"] }, run)).ok).toBe(false);
});

test("an answer that didn't go keeps its Retry when its hand-up is taken back or reworded, and after a restart", async () => {
  stamp(snapOf(), quiet);
  let down = true;
  const sent: string[] = [];
  const run = async (b: any) => { if (b.type === "send") { if (down) throw new Error("Can’t reach the service."); sent.push(b.cid); } return { ok: true }; };
  expect(await pick({ lead: "aaaa01", choice: "Plan A", task: "a" }, run)).toEqual({ ok: true, state: "failed", tasks: ["a", "b"] });
  // Shepherdr takes the question back meanwhile: the answer stays, failed, for every task
  let s = snapOf({ open: false });
  stamp(s, quiet);
  expect(answers(s)).toEqual([{ choice: "Plan A", tasks: ["a", "b"], state: "failed" }]);
  // and a restart keeps it
  forget();
  s = snapOf({ at: NOW, open: true });
  stamp(s, quiet);
  expect(answers(s)).toEqual([{ choice: "Plan A", tasks: ["a", "b"], state: "failed" }]);
  // another pick still loses to it; its Retry goes, then never again
  expect((await pick({ lead: "aaaa01", choice: "Plan B" }, run)).ok).toBe(false);
  down = false;
  expect((await pick({ lead: "aaaa01", choice: "Plan A" }, run)).ok).toBe(true);
  expect((await pick({ lead: "aaaa01", choice: "Plan A" }, run)).ok).toBe(true);
  expect(sent.length).toBe(1);
});

test("one going when the service stopped is unknown after it starts: Retry, under the same send id", async () => {
  stamp(snapOf(), quiet);
  // the service stops mid-send: the drive never ends
  void pick({ lead: "aaaa01", choice: "Plan A" }, () => new Promise(() => {}));
  await Bun.sleep(0);
  forget();
  const s = snapOf();
  stamp(s, quiet);
  expect(answers(s)).toEqual([{ choice: "Plan A", tasks: ["a", "b"], state: "unknown" }]);
});

test("a waiting answer becomes in or failed as its send does; one confirmed before the question was asked again holds it no more", async () => {
  stamp(snapOf(), quiet);
  await pick({ lead: "aaaa01", choice: "Plan A" }, async (b) => (b.type === "send" ? { ok: true, waiting: true } : { ok: true }));
  let s = snapOf();
  stamp(s, () => ({ state: "went" }));
  expect(answers(s)[0].state).toBe("went");
  // asked again (a new question on the same wait): answered anew
  s = snapOf({ at: Date.now() + 1000 });
  stamp(s, quiet);
  expect(s.handUpAnswers).toEqual([]);
});

test("a pick of a question that isn't open, or not one of its answers, sends nothing; Don't send drops one that didn't go", async () => {
  stamp(snapOf({ open: false }), quiet);
  const run = async () => { throw new Error("nothing should go"); };
  expect((await pick({ lead: "aaaa01", choice: "Plan A" }, run)).ok).toBe(false);
  stamp(snapOf(), quiet);
  expect((await pick({ lead: "aaaa01", choice: "Plan C" }, run)).ok).toBe(false);
  expect(await pick({ lead: "aaaa01", choice: "Plan A" }, run)).toMatchObject({ ok: true, state: "failed" });
  expect(drop({ lead: "aaaa01" })).toEqual({ ok: true });
  const s = snapOf();
  stamp(s, quiet);
  expect(s.handUpAnswers).toEqual([]);
});

test("a Retry while its send is still queued or going in sends nothing: that send is the answer", async () => {
  stamp(snapOf(), quiet);
  const sent: string[] = [];
  // the link to the service dropped on the way back: the page saw no answer, but the send was queued
  let drop = true;
  const run = async (b: any) => { if (b.type === "send") { sent.push(b.cid); if (drop) { drop = false; throw new Error("The link dropped."); } return { ok: true, waiting: true }; } return { ok: true }; };
  expect(await pick({ lead: "aaaa01", choice: "Plan A" }, run)).toMatchObject({ ok: true, state: "failed" });
  for (const going of ["waiting", "sending"]) {
    // its send id is in the held line, or out of it and going in right now
    const s = snapOf();
    stamp(s, () => ({ state: going }));
    expect(answers(s)[0].state).toBe("waiting");
    expect(await pick({ lead: "aaaa01", choice: "Plan A" }, run)).toEqual({ ok: true, state: "waiting", tasks: ["a", "b"] });
    expect(sent.length).toBe(1);
  }
  // the same when the Retry comes before a build sees it queued: the receipt is checked first
  forget(true);
  drop = true;
  let receipt = "unknown";
  stamp(snapOf(), () => ({ state: receipt }));
  await pick({ lead: "aaaa01", choice: "Plan A" }, run);
  receipt = "sending";
  expect(await pick({ lead: "aaaa01", choice: "Plan A" }, run)).toEqual({ ok: true, state: "waiting", tasks: ["a", "b"] });
  expect(sent.length).toBe(2);
});

test("an answer whose claim expired goes again under its first send id, so its receipt stops a second send; a re-ask gets its own", async () => {
  stamp(snapOf(), quiet);
  const cids: string[] = [];
  const run = async (b: any) => { if (b.type === "send") { cids.push(b.cid); throw new Error("Can’t reach the service."); } return { ok: true }; };
  await pick({ lead: "aaaa01", choice: "Plan A" }, run);
  const real = Date.now;
  try {
    Date.now = () => real() + ANSWER_KEEP + 60_000;
    // the claim is gone (a month, unconfirmed), the question is still up: the page picks it again
    const s = snapOf();
    stamp(s, quiet);
    expect(s.handUpAnswers).toEqual([]);
    await pick({ lead: "aaaa01", choice: "Plan A" }, run);
    // and a page whose card was taken back meanwhile, picking from what it saw (the ask's own time with it)
    forget(true);
    stamp(snapOf({ open: false }), quiet);
    await pick({ lead: "aaaa01", choice: "Plan A", what: "Which plan?", tasks: ["a", "b"], chat: "p:box:shop", asked: NOW - 60_000 }, run);
    expect(new Set(cids).size).toBe(1);
    // a re-ask of the same hand-up is a new question: its answer is a new send
    forget(true);
    stamp(snapOf({ at: NOW + 5_000 }), quiet);
    await pick({ lead: "aaaa01", choice: "Plan A" }, run);
    expect(new Set(cids).size).toBe(2);
  } finally {
    Date.now = real;
  }
});
