// dmalis/shepherdr#592 (open questions stay pinned until answered): a worker's typed ask (shepherdr-task ask) as shepherdr-task
// keeps it on its task (`ask`: mods/tasks/bin/shepherdr_task/asks.py cmd_ask, wait_record.open_typed). It is passed on as
// the task's `typedAsk` while it waits on its answer, also while a later wait holds the task's one wait record (the
// ask is hidden then, and `shepherdr-task answer --wait <its id>` still takes it), so the question tray finds it whatever
// the task shows now. Herdr's own decisions (a review used up: `by: "herdr"`) are not passed on: their answers are
// commands (--review-more, --follow-up), which only their hand-up card and the Assistant give; a landing decision is
// passed on (dmalis/shepherdr#799: service/landing-ask.ts).
import type { TypedAsk } from "../web/shared/types.ts";
import { CARD_MAX, shown } from "./whole-words.ts";
import { landingAsk } from "./landing-ask.ts";

/** how long an ask from before open_typed kept its times waits before it is the person's (Ask me after's default) */
const ASK_AFTER_MS = 5 * 60_000;

/** the task's open typed ask, checked: raw is the task list's `ask`, running whether its task is being worked on */
export function typedAskOf(raw: unknown, running: boolean): TypedAsk | undefined {
  if (!running || !raw || typeof raw !== "object") return undefined;
  const a = raw as Record<string, unknown>;
  if (a.outcome || (a.by === "herdr" && !landingAsk(a)) || typeof a.id !== "string" || !a.id) return undefined;   // dmalis/shepherdr#799
  // dmalis/shepherdr#598: the question whole (shepherdr-task's ask refuses one past ASK_MAX code points, which a
  // UTF-16 slice of 300 could cut mid-emoji); past CARD_MAX, a broken list's, only the card is shortened, marked
  const q = typeof a.q === "string" ? shown(a.q.replace(/\s+/g, " ").trim(), CARD_MAX) : "";
  if (!q) return undefined;
  const first = Number(a.first) > 0 ? Number(a.first) : Number(a.at);
  if (!Number.isFinite(first) || first <= 0) return undefined;
  const deadline = Number.isFinite(Number(a.deadline)) && Number(a.deadline) > 0 ? Number(a.deadline) : first + ASK_AFTER_MS;
  // dmalis/shepherdr#598: each choice whole (a tap sends it as the answer; shepherdr-task's ask refuses a longer one)
  const choices = Array.isArray(a.choices) ? [...new Set(a.choices.filter((c): c is string => typeof c === "string").map((c) => c.trim()).filter(Boolean))].slice(0, 4) : [];
  return { id: a.id.slice(0, 64), q, ...(choices.length ? { choices } : {}), first, deadline, ...(a.hidden ? { hidden: true as const } : {}), ...(landingAsk(a) ? { landing: true as const } : {}) };
}
