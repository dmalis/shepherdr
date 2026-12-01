// dmalis/shepherdr#741: which reviewers of a task at work wait for the person's word, from shepherdr-task's record.
import { expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { heldWords, reviewerHeld } from "./reviewer-held.ts";

const started = 1000;
const base = (more: any = {}) => ({ state: "running", started, ...more });

test("a refused slot of the open round is held, named by its CLI", () => {
  const t = base({ review_round: { state: "open", slots: [
    { agent: "codex", state: "refused", why: "Its provider refused it." },
    { agent: "claude", state: "running" },
  ] } });
  expect(reviewerHeld(t)).toEqual([{ who: "Codex", why: "Its provider refused it." }]);
  expect(heldWords(reviewerHeld(t)!)).toEqual(["Codex: Its provider refused it."]);
});

test("a later round's held reviewer counts; a waived or older one doesn't", () => {
  expect(reviewerHeld(base({ review_held: { claude: { state: "missing", why: "no findings", at: 2000 } } }))).toEqual([{ who: "Claude Code", why: "no findings" }]);
  expect(reviewerHeld(base({ review_held: { claude: { state: "missing", at: 2000, waived: true } } }))).toBeNull();
  expect(reviewerHeld(base({ review_held: { claude: { state: "missing", at: 10 } } }))).toBeNull();
});

test("the one-reviewer path: its newest code launch ended in an error or never confirmed its start", () => {
  const err = reviewerHeld(base({ review_launches: [{ agent: "codex", state: "failed", why: "an error" }] }));
  expect(err?.[0].who).toBe("Codex");
  expect(err?.[0].why).toContain("refusing");
  expect(reviewerHeld(base({ review_launches: [{ agent: "codex", state: "failed", why: "unconfirmed" }] }))?.[0].why).toContain("confirm");
  // a newer launch that ran, a design review, or a round's own launch: not held here
  expect(reviewerHeld(base({ review_launches: [{ agent: "codex", state: "failed", why: "an error" }, { agent: "codex", state: "done" }] }))).toBeNull();
  expect(reviewerHeld(base({ review_launches: [{ agent: "codex", state: "failed", why: "an error", design: true }] }))).toBeNull();
  expect(reviewerHeld(base({ review_launches: [{ agent: "codex", state: "failed", why: "an error", round_id: "r1" }] }))).toBeNull();
});

test("not at work, or the person said to go on without review: nothing held", () => {
  const slots = { review_round: { state: "open", slots: [{ agent: "codex", state: "refused" }] } };
  expect(reviewerHeld({ ...base(slots), state: "ready" })).toBeNull();
  expect(reviewerHeld(base({ ...slots, review_without: { at: 2000 } }))).toBeNull();
  expect(reviewerHeld(base({ ...slots, review_without: { at: 10 } }))).not.toBeNull();
  expect(reviewerHeld(null)).toBeNull();
});

test("one agent named once", () => {
  const t = base({
    review_round: { state: "open", slots: [{ agent: "codex", state: "failed", why: "a" }] },
    review_held: { codex: { state: "refused", why: "b", at: 2000 } },
  });
  expect(reviewerHeld(t)?.length).toBe(1);
});

test("the states and words match shepherdr-task's", () => {
  const dir = join(import.meta.dir, "..", "mods", "tasks", "bin", "shepherdr_task");
  const slots = readFileSync(join(dir, "review_slots.py"), "utf8");
  expect(slots).toMatch(/THEIRS = .*"refused".*"missing".*"failed"|THEIRS = .*'refused'.*'missing'.*'failed'/);
  const records = readFileSync(join(dir, "review_records.py"), "utf8");
  expect(records).toContain('"unconfirmed"');
});
