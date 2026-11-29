// What the alerts list says (fork #37), as plain functions the tests read: the day an alert falls in, and its state.
// The device check's words are in device-words.ts, so they come with the check, not the first screen.
import type { InboxItem } from '@shared/types.ts'
import { agoShort } from '@shared/view.ts'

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

/** an alert's time as a screen reader says it: "5 minutes ago", where the row shows "5m ago" (UI 16) */
export function agoWords(at: number, now = Date.now()): string {
  const short = agoShort(at, now)
  if (short === 'now') return 'just now'
  const n = Number.parseInt(short, 10)
  const unit = ({ m: 'minute', h: 'hour', d: 'day', w: 'week' } as const)[short.slice(-1) as 'm' | 'h' | 'd' | 'w']
  return `${n} ${unit}${n === 1 ? '' : 's'} ago`
}

/** an alert that waited on you: still waiting, or resolved since; none for one that never waited */
export const stateOf = (x: Pick<InboxItem, 'waits' | 'closed'>): 'Waiting' | 'Resolved' | null => (x.waits ? (x.closed ? 'Resolved' : 'Waiting') : null)
