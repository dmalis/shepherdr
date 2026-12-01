// dmalis/shepherdr#775: a held reviewer's Try again is the person's own tap: the service runs shepherdr-task
// review-retry for that task with no terminal (the person's), names only a CLI id, and says a refusal on the card.
// Never retried on its own: the card's tap is the only caller. Fake data.
import { expect, spyOn, test } from "bun:test";
import { act } from "./actions.ts";
import { Compat } from "./compat.ts";
import { WRITES } from "./voice-data.ts";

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
const tap = (more: object = {}) =>
  act({ terminals: new Map() } as any, { type: "task-reviewer-retry", chat: "SHOP-26/worker", ...more }, compat());

test("Try again runs review-retry for that task and that reviewer, as the person", async () => {
  const { ran, spy } = spawned("{}");
  try {
    expect(await tap({ reviewer: "claude" })).toEqual({ ok: true });
  } finally { spy.mockRestore(); }
  const r = ran.find((a) => a[0] === "shepherdr-task")!;
  expect(r.slice(1, 5)).toEqual(["review-retry", "SHOP-26", "--reviewer", "claude"]);
  expect(r).toContain("--json");
  expect(r).not.toContain("--detach");
  expect(WRITES).toContain("task-reviewer-retry");
});

test("one reviewer: no --reviewer; a name that isn't a CLI id runs nothing", async () => {
  const { ran, spy } = spawned("{}");
  try {
    expect(await tap()).toEqual({ ok: true });
    expect(ran.find((a) => a[0] === "shepherdr-task")!.slice(1, 3)).toEqual(["review-retry", "SHOP-26"]);
    ran.length = 0;
    await expect(tap({ reviewer: "claude; rm -rf ~" })).rejects.toThrow("Not a reviewer of this task.");
    expect(ran).toEqual([]);
  } finally { spy.mockRestore(); }
});

test("its refusal is said on the card", async () => {
  const { spy } = spawned(JSON.stringify({ error: "Claude Code: nothing was started. Herdr doesn't try it again on its own." }), 1);
  try {
    expect(await tap({ reviewer: "claude" })).toEqual({ ok: false, error: "Claude Code: nothing was started. Herdr doesn't try it again on its own." });
  } finally { spy.mockRestore(); }
});
