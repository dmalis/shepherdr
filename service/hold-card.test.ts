// dmalis/shepherdr#730: an On hold task's card leads with the decision. Its facts carry the hold's why whole (the card's
// heading is its first line, the rest under it) and whether the person added a review round since it went On hold; its
// One more review round is the person's own action, run as their Accept would be: shepherdr-task review-more, from
// the service (no terminal: the person's). Fake data.
import { expect, spyOn, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { act } from "./actions.ts";
import { taskFacts } from "./applies.ts";
import { Compat } from "./compat.ts";
import { WRITES } from "./voice-data.ts";

const WHY = "Its last fix changes the refund rules, and the review didn't check it.\nThe fix rounds down. I recommend one more review round.";
const held = (more: object = {}) => ({ id: "x", state: "ready", head: "abc", on_hold: { why: WHY, head: "abc", at: 1000 }, ...more });

test("an On hold task's facts: its why whole, its lines kept", () => {
  const f = taskFacts(held());
  expect(f.onHoldWhy).toBe(WHY);
  expect(f.onHold).toContain("On hold: Its last fix changes the refund rules");
  expect(f).not.toHaveProperty("onHoldRound");
  // not on hold (a new commit since, or merged): none of it
  expect(taskFacts(held({ head: "def" }))).not.toHaveProperty("onHoldWhy");
  expect(taskFacts(held({ merged: true }))).not.toHaveProperty("onHoldWhy");
});

test("a review round the person added since the hold shows on its card; an earlier one or an agent's doesn't", () => {
  expect(taskFacts(held({ round_grants: [{ by: "person", how: "direct", at: 2000 }] })).onHoldRound).toBe(true);
  expect(taskFacts(held({ round_grants: [{ by: "person", how: "direct", at: 500 }] }))).not.toHaveProperty("onHoldRound");
  expect(taskFacts(held({ round_grants: [{ by: "assistant", how: "asked", at: 2000 }] }))).not.toHaveProperty("onHoldRound");
});

const compat = () => {
  const c = new Compat() as any;
  c.taskOf = (id: string) => (id === "SHOP-26" ? { ref: "SHOP-26", folder: "/srv/shop", machine: null } : null);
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

test("One more review round runs shepherdr-task review-more for that task, as the person", async () => {
  const { ran, spy } = spawned("{}");
  try {
    expect(await act({ terminals: new Map() } as any, { type: "task-review-more", chat: "SHOP-26/worker" }, compat())).toEqual({ ok: true });
  } finally { spy.mockRestore(); }
  const r = ran.find((a) => a[0] === "shepherdr-task")!;
  expect(r.slice(1, 3)).toEqual(["review-more", "SHOP-26"]);
  expect(r).toContain("--json");
  expect(r).not.toContain("--detach");
  expect(WRITES).toContain("task-review-more");
});

test("its refusal is said on the card", async () => {
  const { spy } = spawned(JSON.stringify({ error: "Its review rounds aren't used up yet." }), 1);
  try {
    expect(await act({ terminals: new Map() } as any, { type: "task-review-more", chat: "SHOP-26/worker" }, compat())).toEqual({ ok: false, error: "Its review rounds aren't used up yet." });
  } finally { spy.mockRestore(); }
});

test("review blocker 4: its facts name the commit it went On hold at, and only a commit", () => {
  const head = "e4e59f4a1b2c3d4e5f60718293a4b5c6d7e8f901";
  expect(taskFacts(held({ head, on_hold: { why: WHY, head, at: 1000 } })).onHoldHead).toBe(head);
  expect(taskFacts(held())).not.toHaveProperty("onHoldHead");   // "abc": too short to name one
  expect(taskFacts(held({ head: "def" }))).not.toHaveProperty("onHoldHead");
});

test("review blocker 4: Merge anyway accepts only the commit its card showed (accept --on-hold)", async () => {
  const head = "e4e59f4a1b2c3d4e5f60718293a4b5c6d7e8f901";
  for (const [onHold, want] of [[head, ["--on-hold", head]], [undefined, []], ["; rm -rf /", []], ["abc", []]] as const) {
    const { ran, spy } = spawned("{}");
    try {
      await act({ terminals: new Map() } as any, { type: "accept", task: "SHOP-26", ...(onHold ? { onHold } : {}) }, compat());
    } finally { spy.mockRestore(); }
    const r = ran.find((a) => a[0] === "shepherdr-task")!;
    const at = r.indexOf("accept");
    expect(r[at + 1]).toBe("SHOP-26");
    const i = r.indexOf("--on-hold");
    expect(i < 0 ? [] : r.slice(i, i + 2)).toEqual([...want]);
  }
});

test("layer 8: Merge anyway names the hold its card showed (accept --on-hold-at), so a hold replaced since is refused", async () => {
  const head = "e4e59f4a1b2c3d4e5f60718293a4b5c6d7e8f901";
  for (const [onHoldAt, want] of [[1000, ["--on-hold-at", "1000"]], [undefined, []], ["1000; rm", []], [-1, []]] as const) {
    const { ran, spy } = spawned("{}");
    try {
      await act({ terminals: new Map() } as any, { type: "accept", task: "SHOP-26", onHold: head, onHoldAt }, compat());
    } finally { spy.mockRestore(); }
    const r = ran.find((a) => a[0] === "shepherdr-task")!;
    const i = r.indexOf("--on-hold-at");
    expect(i < 0 ? [] : r.slice(i, i + 2)).toEqual([...want]);
  }
});

test("review blocker 3: a hold's lines reach its facts whole; its row's line is one line", () => {
  const f = taskFacts(held());
  expect(f.onHoldWhy!.split("\n")).toHaveLength(2);
  expect(f.onHold).not.toContain("\n");
});

test("the card's choices go only through the service's own actions, never a terminal's keys", () => {
  const card = readFileSync(join(import.meta.dir, "../web/plugins/tasks/client.tsx"), "utf8");
  const choices = card.slice(card.indexOf("export function HoldChoices"), card.indexOf("export function StoppedCard"));
  expect(choices).toContain("type: 'task-review-more'");
  expect(choices).toContain("type: 'accept'");
  expect(choices).toContain("type: 'close'");
  expect(choices).not.toMatch(/type: '(keys|send|task-keys)'/);
});
