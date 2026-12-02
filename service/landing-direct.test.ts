// #883 (VISION promise 6): a landing decision whose Assistant isn't running is answered on its card by the person,
// straight on the task's wait: the service runs `shepherdr-task answer <task> --wait <id> --land <how> <words>`, from
// no terminal (the person's), never a message to the stopped Assistant. Fake data; shepherdr-task is faked.
import { expect, spyOn, test } from "bun:test";
import { act } from "./actions.ts";
import { Compat } from "./compat.ts";
import { WRITES } from "./voice-data.ts";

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
  const [merge, fix] = ran.filter((a) => a[0] === "shepherdr-task");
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
const group = () => {
  const c = compat();
  c.taskOf = (id: string) => (["AGEN-11", "AGEN-12"].includes(id) ? { ref: id, folder: "/srv/agen", machine: null } : null);
  return c;
};
const landUp = (b: object = {}) => act({ terminals: new Map() } as any, { type: "task-land", chat: "AGEN-11/worker", wait: "bd11aa", how: "merge", up: ["AGEN-11", "AGEN-12"], ...b }, group());
const ANSWER = ["answer", "AGEN-11", "--wait", "bd11aa", "--land", "merge"];
const settle = (id: string) => ["alert", "--task", id, "--settled", "--wait", "bd11aa"];

test("a landing handed up before its Assistant stopped: answered, then its hand-up taken back on every task it holds", async () => {
  const f = answering();
  try { expect(await landUp()).toEqual({ ok: true }); } finally { f.spy.mockRestore(); }
  expect(f.calls()).toEqual([ANSWER, settle("AGEN-11"), settle("AGEN-12")]);
});

test("its hand-up not taken back (busy): said, and the same pick again takes it back instead of stopping at 'answered already'", async () => {
  const busy: [string, number] = [JSON.stringify({ error: "The task list is busy: try again." }), 1];
  let f = answering(["{}", 0], ["{}", 0], busy);
  try {
    expect(await landUp()).toEqual({ ok: false, error: "Answered, but its hand-up is still up on AGEN-12: try again." });
  } finally { f.spy.mockRestore(); }
  f = answering([JSON.stringify({ error: "That wait on Doc links is answered already: nothing sent again." }), 1]);
  try { expect(await landUp()).toEqual({ ok: true }); } finally { f.spy.mockRestore(); }
  expect(f.calls()).toEqual([ANSWER, settle("AGEN-11"), settle("AGEN-12")]);
  // not handed up: answered already stays a no, said on the card
  f = answering([JSON.stringify({ error: "That wait on Doc links is answered already: nothing sent again." }), 1]);
  try {
    expect(await landUp({ up: undefined })).toEqual({ ok: false, error: "That wait on Doc links is answered already: nothing sent again." });
  } finally { f.spy.mockRestore(); }
});
