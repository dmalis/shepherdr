// dmalis/shepherdr#731: a hand-up's answer is claimed once in the service for every task the question holds. Two picks
// at once (two devices, Shepherdr not running so the answer waits) end with one answer for all its tasks and the other
// told it lost and what won; a choice Herdr does itself is done on every task's own wait; an answer that didn't go keeps
// its Retry after a restart and after its hand-up is gone, and a Retry never sends what went in. Made-up data.
import { afterAll, beforeEach, expect, test } from "bun:test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { drop, forget, pick, stamp } from "./hand-up-answer.ts";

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
  stamp(s, quiet);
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

test("a choice Herdr does itself is done on each task's own wait; one answered already counts as done", async () => {
  stamp(snapOf({ acts: { "Plan A": "review_more" } }), quiet);
  const calls: any[] = [];
  const run = async (b: any) => { calls.push(b); return b.type === "task-decide" && b.chat === "a/worker" ? { ok: false, error: "That wait on Task a is answered already: nothing sent again." } : { ok: true }; };
  expect(await pick({ lead: "aaaa01", choice: "Plan A", task: "a" }, run)).toEqual({ ok: true, state: "went", tasks: ["a", "b"] });
  expect(calls.filter((c) => c.type === "task-decide").map((c) => [c.chat, c.wait, c.act])).toEqual([["a/worker", "aaaa01", "review_more"], ["b/worker", "bbbb02", "review_more"]]);
  expect(calls.some((c) => c.type === "send")).toBe(false);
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
