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
  const how = typeof d?.answer === "string" ? d.answer.replace("_", "-") : "";
  if (!d || typeof d.wait !== "string" || !d.wait || !["merge", "follow-up", "fix", "hold"].includes(how)) return undefined;
  return { wait: d.wait.slice(0, 64), how: how as Landed["how"] };
}

/** is the task list's raw `ask` a landing decision */
export const landingAsk = (a: Record<string, unknown>): boolean =>
  a.by === "herdr" && a.review === "landing" && typeof a.landing === "string" && !!a.landing;
