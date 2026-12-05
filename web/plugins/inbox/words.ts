// What the alerts list says (fork #37), as plain functions the tests read: the day an alert falls in, and its state.
// The device check's words are in device-words.ts, so they come with the check, not the first screen.
import type { InboxItem } from '@shared/types.ts'
import type { Action } from '@shared/attention.ts'
import { STALLED, TIER_WORDS, WAITING_ON, cantCheck, lateWords } from '@shared/needs-words.ts'
import { agoWords } from '@shared/view.ts'
import { day } from '../../../core/tasks.js'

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

/** the Open view's sections (the bell's first view, GitHub's notifications filtered by reason and Linear's inbox):
 *  every open action of the Needs record (web/shared/attention.ts), its owner's first, each in the record's own order
 *  (oldest first). No section without rows. */
export function openSections<A extends Pick<Action, 'owner'>>(actions: A[]): { name: string; items: A[] }[] {
  return [
    { name: TIER_WORDS.person, items: actions.filter((a) => a.owner === 'you') },
    { name: WAITING_ON, items: actions.filter((a) => a.owner !== 'you') },
  ].filter((g) => g.items.length)
}

/** the Open view's count line, by owner, so its first number is the red Needs you count: "2 need you · 1 waiting on
 *  Shepherdr"; none open: none */
export function openCount(actions: Pick<Action, 'owner'>[]): string {
  const you = actions.filter((a) => a.owner === 'you').length
  const shep = actions.length - you
  return [you && `${you} ${you === 1 ? 'needs' : 'need'} you`, shep && `${shep} waiting on Shepherdr`].filter(Boolean).join(' · ')
}

/** whose turn an open action is and since when, as its task's row says it: "Needs you since 14:02", "Waiting on
 *  Shepherdr since 14:02" (amber once late, #883), "Stalled since 14:02" (#965); a machine that can't be read now
 *  says so after it. tone: you (amber, as the bell's waiting rows), late (amber), quiet */
export function turnWords(a: Pick<Action, 'owner' | 'since'> & Partial<Pick<Action, 'late' | 'stalled' | 'stale'>>, now = Date.now()): { text: string; tone: 'you' | 'late' | 'quiet' } {
  const since = day(a.since, now)
  const [text, tone]: [string, 'you' | 'late' | 'quiet'] = a.owner === 'you' ? [`${TIER_WORDS.person} since ${since}`, 'you']
    : a.stalled ? [`${STALLED} since ${since}`, 'late']
    : [lateWords(since), a.late ? 'late' : 'quiet']
  return { text: a.stale ? `${text} · ${cantCheck(a.stale)}` : text, tone }
}

/** routine news that never outweighs what still waits (done and merged, a wait resolved): it reads as read, faded, in
 *  All and Unread, as Linear's inbox fades done items; its unread dot stays until it is read */
export const quiet = (x: Pick<InboxItem, 'topic' | 'waits' | 'closed'>) => doneNews(x) || stateOf(x) === 'Resolved'

/** a task's Done (or Done and merged) alert (service/push.ts alertsOf's "done" topic): its icon and its fading read it */
export function doneNews(x: Pick<InboxItem, 'topic'>) {
  return x.topic === 'done'
}
