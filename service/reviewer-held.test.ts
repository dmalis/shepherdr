// dmalis/shepherdr#741: which reviewers of a task at work wait for the person's word, from shepherdr-task's record.
import { expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { exitWords, heldWords, reviewerHeld } from "./reviewer-held.ts";

const started = 1000;
const base = (more: any = {}) => ({ state: "running", started, ...more });

test("a refused slot of the open round is held, named by its CLI", () => {
  const t = base({ review_round: { state: "open", slots: [
    { agent: "codex", state: "refused", why: "Its provider refused it." },
    { agent: "claude", state: "running" },
  ] } });
  expect(reviewerHeld(t)).toEqual([{ who: "Codex", why: "Its provider refused it.", agent: "codex" }]);
  expect(heldWords(reviewerHeld(t)!)).toEqual(["Codex: Its provider refused it."]);
});

test("a later round's held reviewer counts; a waived or older one doesn't", () => {
  expect(reviewerHeld(base({ review_held: { claude: { state: "missing", why: "no findings", at: 2000 } } }))).toEqual([{ who: "Claude Code", why: "no findings", agent: "claude" }]);
  expect(reviewerHeld(base({ review_held: { claude: { state: "missing", at: 2000, waived: true } } }))).toBeNull();
  expect(reviewerHeld(base({ review_held: { claude: { state: "missing", at: 10 } } }))).toBeNull();
});

test("the one-reviewer path: its newest code launch ended in an error or never confirmed its start", () => {
  const err = reviewerHeld(base({ review_launches: [{ agent: "codex", state: "failed", why: "an error", at: 2000 }] }));
  expect(err?.[0].who).toBe("Codex");
  expect(err?.[0].why).toContain("refusing");
  expect(reviewerHeld(base({ review_launches: [{ agent: "codex", state: "failed", why: "unconfirmed", at: 2000 }] }))?.[0].why).toContain("confirm");
  // a newer launch that ran, a design review, or a round's own launch: not held here
  expect(reviewerHeld(base({ review_launches: [{ agent: "codex", state: "failed", why: "an error", at: 2000 }, { agent: "codex", state: "done" }] }))).toBeNull();
  expect(reviewerHeld(base({ review_launches: [{ agent: "codex", state: "failed", why: "an error", at: 2000, design: true }] }))).toBeNull();
  expect(reviewerHeld(base({ review_launches: [{ agent: "codex", state: "failed", why: "an error", at: 2000, round_id: "r1" }] }))).toBeNull();
});

test("One wait, one since: a review recorded after a reviewer held closes its Try again", () => {
  const held = { review_held: { codex: { state: "failed", why: "it couldn't run here", at: 2000 } } };
  expect(reviewerHeld(base(held))?.[0].agent).toBe("codex");
  // another reviewer gave its verdict after it: the retry no longer applies
  expect(reviewerHeld(base({ ...held, reviews: [{ at: 3000, result: "report" }] }))).toBeNull();
  // a verdict from before it held changes nothing
  expect(reviewerHeld(base({ ...held, reviews: [{ at: 1500, result: "report" }] }))?.[0].agent).toBe("codex");
  // the one-reviewer path too
  const launch = { review_launches: [{ agent: "codex", state: "failed", why: "no log", at: 2000 }] };
  expect(reviewerHeld(base(launch))).not.toBeNull();
  expect(reviewerHeld(base({ ...launch, reviews: [{ at: 2500, result: "changes" }] }))).toBeNull();
});

test("not at work, or the person said to go on without review: nothing held", () => {
  const slots = { review_round: { state: "open", slots: [{ agent: "codex", state: "refused" }] } };
  expect(reviewerHeld({ ...base(slots), state: "ready" })).toBeNull();
  expect(reviewerHeld(base({ ...slots, review_without: { at: 2000 } }))).toBeNull();
  expect(reviewerHeld(base({ ...slots, review_without: { at: 10 } }))).not.toBeNull();
  expect(reviewerHeld(null)).toBeNull();
});

test("an empty end says how it ended; the card's Try again names only a CLI id (dmalis/shepherdr#775)", () => {
  const t = base({ review_round: { state: "open", slots: [
    { agent: "claude", state: "failed", why: "it ended with no words",
      exit: { ran_s: 41, status: "its terminal had ended (exit code 0)", tail: "Error: 429  rate limited" } },
    { agent: "codex", state: "missing", why: "Codex isn't installed here." },
  ] } });
  const h = reviewerHeld(t)!;
  expect(h[0]).toEqual({ who: "Claude Code", why: "it ended with no words", agent: "claude",
                         exit: "ran 41 s; Herdr says its terminal had ended (exit code 0); its last words: “Error: 429 rate limited”" });
  expect(h[1]).toEqual({ who: "Codex", why: "Codex isn't installed here.", agent: "codex" });
  expect(heldWords(h)[0]).toBe("Claude Code: it ended with no words (ran 41 s; Herdr says its terminal had ended (exit code 0); its last words: “Error: 429 rate limited”).");
  expect(exitWords({ ran_s: 600 })).toBe("ran 10 min");
  expect(exitWords(null)).toBe("");
  expect(exitWords({ ran_s: "x", status: 3 })).toBe("");
  // an agent that isn't a CLI id gets no Try again; with no why, never "no findings"
  const odd = reviewerHeld(base({ review_round: { state: "open", slots: [{ agent: "Codex; rm -rf", state: "failed" }] } }))!;
  expect(odd[0].agent).toBeUndefined();
  expect(odd[0].why).toBe("it ended without a verdict");
});

test("one reviewer that ended with no words this run waits for the person too (review_records.retryable)", () => {
  // dmalis/shepherdr#775: the review found it got no card, so the person had no Try again for it
  const t = base({ review_reviewer: { agent: "claude" }, review_launches: [{ agent: "claude", state: "failed", why: "no words", at: 2000 }] });
  expect(reviewerHeld(t)).toEqual([{ who: "Claude Code", why: "it ended with no words", agent: "claude" }]);
  expect(reviewerHeld(base({ review_launches: [{ state: "failed", why: "no log", at: 2000 }], review_reviewer: { agent: "codex" } }))?.[0])
    .toEqual({ who: "Codex", why: "Herdr found no log of it", agent: "codex" });
  // an earlier run's is not this run's
  expect(reviewerHeld(base({ review_launches: [{ agent: "claude", state: "failed", why: "no words", at: 10 }] }))).toBeNull();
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
