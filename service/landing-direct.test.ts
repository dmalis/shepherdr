// #883 (VISION promise 6): a landing decision whose Assistant isn't running is answered on its card by the person,
// straight on the task's wait: the service runs `shepherdr-task answer <task> --wait <id> --land <how> <words>`, from
// no terminal (the person's), never a message to the stopped Assistant. Fake data; shepherdr-task is faked.
import { expect, spyOn, test } from "bun:test";
import { act } from "./actions.ts";
import { Compat } from "./compat.ts";
import { WRITES } from "./voice-data.ts";
import { landedOf } from "./landing-ask.ts";

const compat = () => {
  const c = new Compat() as any;
  c.taskOf = (id: string) => (id === "AGEN-11" ? { ref: "AGEN-11", folder: "/srv/agen", machine: null } : null);
  return c;
};
const spawned = (out: string, code = 0) => {
  const ran: string[][] = [];
  const spy = spyOn(Bun, "spawn").mockImplementation(((argv: string[]) => {
    ran.push(argv);
    return { stdout: new Blob([out]).stream(), stderr: new Blob([]).stream(), exited: Promise.resolve(code) } as any;
  }) as any);
  return { ran, spy };
};
const land = (b: object) => act({ terminals: new Map() } as any, { type: "task-land", chat: "AGEN-11/worker", wait: "bd11aa", ...b }, compat());

test("a pick runs shepherdr-task answer --land on the task's wait, its words before the folder, as the person", async () => {
  const { ran, spy } = spawned("{}");
  try {
    expect(await land({ how: "merge" })).toEqual({ ok: true });
    expect(await land({ how: "fix", words: "-1 off the refund: round it down" })).toEqual({ ok: true });
  } finally { spy.mockRestore(); }
  const [merge, fix] = ran.filter((a) => a[0] === "shepherdr-task" && a[1] === "answer");
  expect(merge.slice(1, 8)).toEqual(["answer", "AGEN-11", "--wait", "bd11aa", "--land", "merge", " Merge"]);
  // a leading dash is spaced off, never read as an option; shepherdr-task keeps the words trimmed
  expect(fix.slice(1, 8)).toEqual(["answer", "AGEN-11", "--wait", "bd11aa", "--land", "fix", " -1 off the refund: round it down"]);
  for (const r of [merge, fix]) {
    expect(r).not.toContain("--");
    expect(r.indexOf("--folder")).toBeGreaterThan(6);
    expect(r).toContain("--json");
  }
  expect(WRITES).toContain("task-land");
});

test("only the card's own answers, words where they are needed; a refusal is said on the card", async () => {
  await expect(land({ how: "merge-now" })).rejects.toThrow("Not a choice this card offers.");
  await expect(land({ how: "merge", wait: "not a wait" })).rejects.toThrow("Not a choice this card offers.");
  await expect(land({ how: "hold", words: "  " })).rejects.toThrow("Say why first.");
  const { spy } = spawned(JSON.stringify({ error: "That wait on Doc links is over or was replaced: nothing sent." }), 1);
  try {
    expect(await land({ how: "merge" })).toEqual({ ok: false, error: "That wait on Doc links is over or was replaced: nothing sent." });
  } finally { spy.mockRestore(); }
});

// a fake shepherdr-task that answers each call in turn: [stdout, exit code]
const answering = (...outs: [string, number][]) => {
  const ran: string[][] = [];
  const spy = spyOn(Bun, "spawn").mockImplementation(((argv: string[]) => {
    ran.push(argv);
    const [out, code] = outs.shift() ?? ["{}", 0];
    return { stdout: new Blob([out]).stream(), stderr: new Blob([]).stream(), exited: Promise.resolve(code) } as any;
  }) as any);
  return { ran, spy, calls: () => ran.filter((a) => a[0] === "shepherdr-task").map((a) => a.slice(1, 7)) };
};
const landAgain = (b: object = {}) => act({ terminals: new Map() } as any, { type: "task-land", chat: "AGEN-11/worker", wait: "bd11aa", how: "merge", ...b }, compat());
const ANSWER = ["answer", "AGEN-11", "--wait", "bd11aa", "--land", "merge"];
// taken back once, by the task that asked and the question: shepherdr-task finds every task its records hold it on
const SETTLE = ["alert", "--task", "AGEN-11", "--settled", "--wait", "bd11aa"];

test("answered, then its hand-up taken back by the question's own records, never a task list the page sends", async () => {
  const f = answering();
  // a page's list of the hand-up's tasks (read off Needs you, which can leave a task out) is never used
  try { expect(await landAgain({ up: ["AGEN-12"] })).toEqual({ ok: true }); } finally { f.spy.mockRestore(); }
  expect(f.calls()).toEqual([ANSWER, SETTLE])
});

test("its hand-up not taken back (busy): said, and Retry sends the saved choice again, words saved already", async () => {
  const busy: [string, number] = [JSON.stringify({ error: "Not saved: busy, try again. AGEN-12's task list is busy right now, so AGEN-12 wasn't taken back." }), 1];
  let f = answering(["{}", 0], busy);
  try {
    expect(await landAgain({ how: "hold", words: "Wait for the refund rules" })).toEqual({ ok: false,
      error: "Answered, but its question is still up: Not saved: busy, try again. AGEN-12's task list is busy right now, so AGEN-12 wasn't taken back." });
  } finally { f.spy.mockRestore(); }
  // the retry: shepherdr-task says the same choice is saved already (a success), then the take-back goes again
  f = answering([JSON.stringify({ wait: "bd11aa", how: "answered", sent: false, already: true, land: "hold" }), 0]);
  try { expect(await landAgain({ how: "hold", again: true })).toEqual({ ok: true }); } finally { f.spy.mockRestore(); }
  expect(f.calls()).toEqual([["answer", "AGEN-11", "--wait", "bd11aa", "--land", "hold"], SETTLE]);
  expect(f.ran.find((a) => a[1] === "answer")!.slice(7, 9)).toEqual(["--folder", "/srv/agen"]);   // no words: saved already
});

test("a stale pick after another was saved: refused with what was saved, nothing taken back", async () => {
  const saved = "That wait on Doc links is answered already with “Put it on hold”, so “Merge” wasn’t saved. Nothing was sent again.";
  const f = answering([JSON.stringify({ error: saved }), 1]);
  try { expect(await landAgain()).toEqual({ ok: false, error: saved }); } finally { f.spy.mockRestore(); }
  expect(f.calls()).toEqual([ANSWER]);
});

test("the snapshot says which choice was saved on which wait (Task.landed), so the card keeps that pick and its Retry", () => {
  // as shepherdr-task's landing.keep_decision saves it (its --land word with an underscore)
  expect(landedOf({ head: "e96b609", answer: "follow_up", words: "The stale comment", by: "person", wait: "bd11aa" })).toEqual({ wait: "bd11aa", how: "follow-up" });
  expect(landedOf({ answer: "hold", wait: "bd11aa" })).toEqual({ wait: "bd11aa", how: "hold" });
  // one from before decisions named their wait, or not a landing answer: none
  expect(landedOf({ answer: "merge" })).toBeUndefined();
  expect(landedOf({ answer: "ship", wait: "bd11aa" })).toBeUndefined();
  // a malformed record: none, never coerced or thrown on
  expect(landedOf({ answer: ["hold"], wait: "bd11aa" })).toBeUndefined();
  expect(landedOf({ answer: { toString: 1 }, wait: "bd11aa" })).toBeUndefined();
  expect(landedOf(null)).toBeUndefined();
});
