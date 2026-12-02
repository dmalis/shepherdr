// dmalis/shepherdr#799: a landing decision (shepherdr-task's landing.request: review isn't fully green, Merge / Merge
// and file a follow-up / One targeted fix) is Herdr's own ask (`by: "herdr"`), yet passed on as the task's typed ask
// like a worker's: before its deadline it is its Assistant's, a quiet line; past it, the person's card with the same
// choices (web/plugins/chat/landing-answer.tsx answers it through the Assistant, which runs `--land`). Herdr's other
// asks (a review used up) stay dropped: only their hand-up card and the Assistant answer those.
import type { Landed } from "../web/shared/types.ts";

/** #883's follow-up: the task list's raw `landing_decision`, as the snapshot's Task.landed: the wait it was saved on and
 *  how it lands (shepherdr-task's --land word), else undefined */
export function landedOf(raw: unknown): Landed | undefined {
  const d = raw && typeof raw === "object" ? raw as Record<string, unknown> : null;
  const how = typeof d?.answer === "string" && Object.hasOwn(LANDED, d.answer) ? LANDED[d.answer] : undefined;
  if (!d || typeof d.wait !== "string" || !d.wait || !how) return undefined;
  return { wait: d.wait.slice(0, 64), how };
}

/** shepherdr-task's saved answers (landing.ANSWERS' keys) by their --land word */
const LANDED: Record<string, Landed["how"]> = { merge: "merge", follow_up: "follow-up", fix: "fix", hold: "hold" };

/** is the task list's raw `ask` a landing decision */
export const landingAsk = (a: Record<string, unknown>): boolean =>
  a.by === "herdr" && a.review === "landing" && typeof a.landing === "string" && !!a.landing;
