// dmalis/shepherdr#741: the reviewers of a task at work that wait for the person's word (refused, maybe by their
// provider; ended without findings; never confirmed their start; can't run here). shepherdr-task keeps them (its review
// slots, its held reviewers, the one-reviewer path's newest launch) and never starts one again on its own; the Tasks
// plugin's card says so while the task works or waits (info only: its agent asks the person what next).

/** The CLI a reviewer runs, as the person knows it (review_slots.CLI). */
const CLI: Record<string, string> = { codex: "Codex", claude: "Claude Code" };
/** review_slots.THEIRS */
const THEIRS = ["refused", "missing", "failed"];
/** review_records.WHY, the one-reviewer path's words for why it ended */
const WHY: Record<string, string> = {
  "an error": "it ended in an error, which can be its provider refusing it",
  unconfirmed: "it didn't confirm its start (Herdr couldn't tell whether it began)",
  "cut off": "its turn was cut off",
  "no words": "it ended with no words",
  "not this launch": "its log is another run's",
  "no log": "Herdr found no log of it",
  "no answer yet": "it ended before its answer",
  restarted: "it ended with the agent it belonged to (a restart)",
};

/** agent: its CLI's id, for the card's Try again (review-retry --reviewer); exit: how an empty end ended
 *  (review_records.exit_of, dmalis/shepherdr#775), in words */
export type HeldReviewer = { who: string; why: string; agent?: string; exit?: string };

const said = (v: unknown) => (typeof v === "string" ? v.replace(/\s+/g, " ").trim().slice(0, 300) : "");

/** -> the reviewers that wait for the person, or null. Only for a task at work (Working, or waiting on a question). */
export function reviewerHeld(task: any): HeldReviewer[] | null {
  if (!task || task.state !== "running") return null;
  const since = Number(task.started) || 0;
  // the person already said to hand it in without review (review_without.holds)
  if ((Number(task.review_without?.at) || 0) >= since && task.review_without) return null;
  // "One wait, one since": a review recorded after a reviewer held (another reviewer's, or its own run after a retry)
  // means its Try again no longer applies: the card closes then, never left offering a retry nobody needs
  const reviewed = Math.max(0, ...(Array.isArray(task.reviews) ? task.reviews : []).map((r: any) => Number(r?.at) || 0));
  const out: HeldReviewer[] = [], seen = new Set<string>();
  const add = (agent: unknown, why: unknown, exit?: unknown) => {
    const a = typeof agent === "string" ? agent : "";
    if (seen.has(a)) return;
    seen.add(a);
    const e = exitWords(exit);
    out.push({ who: CLI[a] ?? (a || "Its reviewer"), why: said(why) || "it ended without a verdict",
               ...(/^[a-z][a-z0-9-]{0,19}$/.test(a) ? { agent: a } : {}), ...(e ? { exit: e } : {}) });
  };
  const rnd = task.review_round;
  if (rnd && rnd.state === "open" && Array.isArray(rnd.slots)) {
    for (const x of rnd.slots) if (x && THEIRS.includes(x.state)) add(x.agent, x.why, x.exit);
  }
  // a later round keeps them too (review_slots.held: this run's, not skipped on the person's word)
  for (const [a, h] of Object.entries(task.review_held ?? {}) as [string, any][]) {
    if (h && typeof h === "object" && (Number(h.at) || 0) >= since && (Number(h.at) || 0) > reviewed && !h.waived && THEIRS.includes(h.state)) add(a, h.why, h.exit);
  }
  // one reviewer (no round): its newest code-round launch this run, when it ended without a verdict in any way
  // (review_records.retryable, dmalis/shepherdr#775: the same rule its Try again is taken on)
  const rows = (Array.isArray(task.review_launches) ? task.review_launches : []).filter((x: any) => x && typeof x === "object" && !x.design);
  const last = rows[rows.length - 1];
  if (last && !last.round_id && last.state === "failed" && (Number(last.at) || 0) >= since && (Number(last.at) || 0) > reviewed)
    add(last.agent ?? task.review_reviewer?.agent, WHY[last.why] ?? (said(last.why) || "it ended without a verdict"), last.exit);
  return out.length ? out : null;
}

/** An empty end's record (review_records.exit_of: ran_s, status, tail) in words, or "" (dmalis/shepherdr#775). */
export function exitWords(e: any): string {
  if (!e || typeof e !== "object") return "";
  const out: string[] = [];
  const s = Number(e.ran_s);
  if (e.ran_s != null && Number.isFinite(s) && s >= 0) out.push(s < 120 ? `ran ${Math.round(s)} s` : `ran ${Math.round(s / 60)} min`);
  if (said(e.status)) out.push(`Herdr says ${said(e.status)}`);
  if (said(e.tail)) out.push(`its last words: “${said(e.tail).slice(0, 200)}”`);
  return out.join("; ");
}

/** The card's words: who waits, and why, one line each. */
export function heldWords(h: HeldReviewer[]) {
  return h.map((x) => `${x.who}: ${x.why.replace(/[.\s]+$/, "")}${x.exit ? ` (${x.exit})` : ""}.`);
}
