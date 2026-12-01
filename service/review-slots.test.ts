import { expect, test } from "bun:test";

// dmalis/shepherdr#730: the glance feed's review word for a task with several reviewers. A round with one skipped on
// the person's word never reads "passed", nor does an older round while a newer round of several is still open.
test("a skipped reviewer or a newer open round is no passed review", async () => {
  const { Model } = await import("./model.ts");
  const rec = (at: number, more: any = {}) => ({ round: 1, result: "report", launch: "rv-1", head: "a", verdict: "clear", at, ...more });
  const stored = [
    { id: 1, title: "One reviewer", state: "ready", mode: "worktree", worktree: "/wt1", reviews: [rec(5)] },
    { id: 2, title: "Skipped", state: "ready", mode: "worktree", worktree: "/wt2", reviews: [rec(5, { waived: ["claude"] })] },
    { id: 3, title: "Open round", state: "running", mode: "worktree", worktree: "/wt3", reviews: [rec(5)],
      review_round: { id: "rd-2", state: "open", at: 9, slots: [] } },
    { id: 4, title: "Older open", state: "ready", mode: "worktree", worktree: "/wt4", reviews: [rec(9)],
      review_round: { id: "rd-1", state: "open", at: 5, slots: [] } },
    { id: 5, title: "Must fix", state: "running", mode: "worktree", worktree: "/wt5", reviews: [rec(5, { verdict: "must_fix" })],
      review_round: { id: "rd-2", state: "open", at: 9, slots: [] } },
    // review round 3: both reviewers skipped after an earlier pass: "No review ran" beside a passed badge, never
    { id: 6, title: "Skipped after", state: "ready", mode: "worktree", worktree: "/wt6", reviews: [rec(5)],
      review_without: { at: 9, words: "Hand it in" }, details: "- did it\n- No review ran: none of its reviewers gave its findings" },
    { id: 7, title: "Reviewed after", state: "ready", mode: "worktree", worktree: "/wt7", reviews: [rec(9)],
      review_without: { at: 5, words: "Hand it in" } },
    // dmalis/shepherdr#775: a report without a recorded verdict (no Verdict line, or a worker's own words) is no pass,
    // as shepherdr-task's one reader says (review_slots.reviewers: "it gave no Verdict line")
    { id: 8, title: "No verdict", state: "ready", mode: "worktree", worktree: "/wt8", reviews: [rec(5, { verdict: null })] },
    { id: 9, title: "Own report", state: "ready", mode: "worktree", worktree: "/wt9",
      reviews: [{ round: 1, result: "report", head: "a", text: "Looks fine", at: 5 }] },
  ];
  const m = new Model({ terminals: new Map(), on: () => () => {} } as any, { put: () => {} } as any) as any;
  m.lists = new Map([[null, [{ slug: "app", name: "app", prefix: "APP", folder: "/srv/app", machine: null, tasks: stored }]]]);
  m.value = () => undefined;
  let rows: any[] = [];
  m.onBuild = (b: any) => { rows = b.rows; };
  try { m.build(); } catch { /* the spaces half needs more of the service; the rows are made first */ }
  rows = rows.length ? rows : m.rows;
  if (m.settleTimer) clearTimeout(m.settleTimer);
  const by = (id: number) => rows.find((r: any) => r.id === id)?.review;
  expect(by(1)).toBe("passed"); // one reviewer: as before
  expect(by(2)).toBeNull();
  expect(by(3)).toBeNull();
  expect(by(4)).toBe("passed"); // its open round is older than the record: the record speaks
  expect(by(5)).toBe("changes");
  expect(by(6)).toBeNull();
  expect(by(7)).toBe("passed"); // a round recorded after the hand-in: it speaks
  expect(by(8)).toBeNull();
  expect(by(9)).toBeNull();
  // the card's details are shepherdr-task's own, kept current by reviewed (review_without.refresh): shown as kept
  expect(rows.find((r: any) => r.id === 6)?.details).toBe("- did it\n- No review ran: none of its reviewers gave its findings");
});
