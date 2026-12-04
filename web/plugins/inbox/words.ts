// What the alerts list says (fork #37), as plain functions the tests read: the day an alert falls in, and its state.
// The device check's words are in device-words.ts, so they come with the check, not the first screen.
import type { InboxItem } from '@shared/types.ts'
import { agoWords } from '@shared/view.ts'

/** an alert's time as a screen reader says it: kept in view.ts beside its short form, as the decision card says it too */
export { agoWords }

/** the list's sections, as GitHub's and Linear's: Today, Yesterday, Earlier */
export function byDay<T extends { at: number }>(items: T[], now = Date.now()): { name: string; items: T[] }[] {
  const start = new Date(now)
  start.setHours(0, 0, 0, 0)
  const today = start.getTime()
  const yesterday = today - 24 * 3600_000
  const out: { name: string; items: T[] }[] = []
  for (const x of items) {
    const name = x.at >= today ? 'Today' : x.at >= yesterday ? 'Yesterday' : 'Earlier'
    const last = out[out.length - 1]
    if (last?.name === name) last.items.push(x)
    else out.push({ name, items: [x] })
  }
  return out
}

/** an alert that waited on you: still waiting, or resolved since; none for one that never waited */
export const stateOf = (x: Pick<InboxItem, 'waits' | 'closed'>): 'Waiting' | 'Resolved' | null => (x.waits ? (x.closed ? 'Resolved' : 'Waiting') : null)
