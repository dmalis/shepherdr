import { expect, test } from "bun:test";

// dmalis/shepherdr#730: On hold is Working (out of Ready), so its card has no waitsWhy: the task's facts carry its why
// and its next step, at its commit only.
const { taskFacts } = await import("./applies.ts");
const { ON_HOLD_NEXT, onHoldLine, readyWait } = await import("../core/tasks.js");

test("On hold: its why and next step, at its own commit only", () => {
  const t = { id: "x", state: "ready", head: "abc", on_hold: { why: "a blocker remains after its one fix", head: "abc" } };
  expect(readyWait(t)).toBe("On hold: a blocker remains after its one fix");
  expect(taskFacts(t)).toMatchObject({ onHold: "On hold: a blocker remains after its one fix", onHoldNext: ON_HOLD_NEXT });
  expect(ON_HOLD_NEXT).toMatch(/Accept merges it/);
  // a new commit since: not on hold any more (a new decision is asked for it)
  const moved = { ...t, head: "def" };
  expect(onHoldLine(moved)).toBeNull();
  expect(taskFacts(moved)).not.toHaveProperty("onHold");
  expect(taskFacts(moved)).not.toHaveProperty("onHoldNext");
  // merged: no hold
  expect(taskFacts({ ...t, merged: true })).not.toHaveProperty("onHoldNext");
});
