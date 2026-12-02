// "Late after" (fork Needs you 6b, renamed from "Ask me after" by #883; the design: docs/specs/needs-you.md): how long a
// wait Shepherdr handles stays on time before it shows as late (a stall on its task and in the stall view, amber), counted
// from when the wait was first confirmed. Late, it is still Shepherdr's: it is the person's only once Shepherdr hands it
// up or while no Shepherdr runs in its space (web/shared/attention.ts). Before #883 it handed the wait to the person
// (red, one alert); the developer's words: "only when you can't handle it, then it needs me". Kept as tasks.ask_after
// in the settings file (its key unchanged, so people's settings stand), minutes (0: right away), Everything's or a
// repo's; shepherdr-task reads it when it records a wait (mods/tasks/bin/shepherdr_task/wait_record.py ask_after_ms), so
// a change applies to waits from then on.

/** the row's choices: minutes, and their words */
export const ASK_AFTER: readonly (readonly [number, string])[] = [[0, 'Right away'], [2, '2 minutes'], [5, '5 minutes'], [10, '10 minutes'], [15, '15 minutes'], [30, '30 minutes']]

/** with nothing set */
export const ASK_AFTER_DEFAULT = 5

/** a settings value as minutes, as shepherdr-task reads it: a number of minutes (0 to a day), "now" or "right away" for 0;
 *  anything else: the default */
export function askAfterOf(v: unknown): number {
  if (typeof v === 'string' && ['now', 'right away', '0'].includes(v.trim().toLowerCase().replace(/_/g, ' '))) return 0
  if (typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= 24 * 60) return v
  return ASK_AFTER_DEFAULT
}

/** is it one of the row's own choices */
export const isAskAfter = (v: unknown) => ASK_AFTER.some(([m]) => m === v)

/** a value in words: a choice's, else "<n> minutes" */
export const askAfterWords = (m: number) => ASK_AFTER.find(([x]) => x === m)?.[1] ?? `${m} ${m === 1 ? 'minute' : 'minutes'}`

export const ASK_AFTER_LABEL = 'Late after'

/** who a late wait is: never the person's by the clock (#883) */
export const LATE_IS_NOT_YOURS = "It's yours only when Shepherdr hands it to you or isn't running."

/** the small print under the row */
export const askAfterAbout = (m: number) =>
  m === 0
    ? `A wait Shepherdr hasn't settled shows as late at once. ${LATE_IS_NOT_YOURS}`
    : `How long Shepherdr has to settle a task's wait before it shows as late. ${LATE_IS_NOT_YOURS}`
