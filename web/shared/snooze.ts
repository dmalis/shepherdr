// Not now, as a snooze (dmalis/shepherdr#673): one way to put any Needs you item off until a time, its first user the
// Ready card's Not now. The pattern of t3code's thread snooze, Linear's Snooze and Gmail's Snooze: the item leaves Needs
// you until its wake time, a toast offers Undo, and it wakes early when something new about it needs the person (a
// question, a failure, an alert, a new message from its agent). Presets and the length Not now uses are a setting
// (Settings › General, Snooze). The service keeps the snoozes, one list for every device (service/snooze.ts); this is
// the one rule that reads them (web/shared/attention.ts projectAttention).
import type { Action } from './attention.ts'

/** one snoozed item: the Needs you action's id (a Ready task's names its hand-in: Ready again is a new one), when it was
 *  snoozed, its wake time (null: until the person wakes it), and what it is about, to wake it early and list it */
export interface Snooze {
  key: string
  at: number
  until: number | null
  task?: string
  chat?: string
  what?: string
}

const H = 3_600_000
export const DAY = 24 * H
/** the lengths Settings offers, and what Not now's menu lists, in the order Linear's Snooze lists them */
export const PRESETS: { ms: number; label: string }[] = [
  { ms: H, label: '1 hour' },
  { ms: 3 * H, label: '3 hours' },
  { ms: DAY, label: '1 day' },
  { ms: 7 * DAY, label: '1 week' },
]
/** Not now's length when Settings sets none: a day (the person's call, #673) */
export const SNOOZE_DEFAULT = DAY
export const snoozeFor = (ms: unknown) => (PRESETS.some((p) => p.ms === ms) ? (ms as number) : SNOOZE_DEFAULT)
export const presetLabel = (ms: number) => PRESETS.find((p) => p.ms === ms)?.label ?? `${Math.round(ms / H)} hours`
/** the longest a picked time may be away (a year): a typo never hides an item for ever */
export const SNOOZE_MAX_MS = 365 * DAY
export const SNOOZE_KEY = 'snooze.for'

type Snap = { last?: Record<string, number>; tasks?: { id: string; mergeFailed?: string; status?: string }[] }

/** why a snooze is over now (its time came, or something new about it), else null: it still holds */
export function woken(s: Snooze, actions: Action[], snap: Snap, now: number): 'time' | 'new' | null {
  if (s.until !== null && now >= s.until) return 'time'
  const same = (a: Action) => a.id !== s.key && ((s.task && (a.task === s.task || a.tasks?.includes(s.task))) || (!s.task && s.chat && a.chat === s.chat))
  // a new question, alert, prompt or failure about the same task or chat, since it was snoozed
  if (actions.some((a) => same(a) && a.since > s.at)) return 'new'
  // a new message from its agent (its chat moved on since)
  if (s.chat && (snap.last?.[s.chat] ?? 0) > s.at) return 'new'
  // its merge failed meanwhile (a Ready card's own problem)
  if (s.task && snap.tasks?.some((t) => t.id === s.task && t.mergeFailed)) return 'new'
  return null
}

/** the actions split: those Needs you shows now, and those a snooze holds (each with its snooze), at `now` */
export function applySnoozes(actions: Action[], snoozes: Snooze[] | undefined, snap: Snap, now: number): { shown: Action[]; snoozed: (Action & { snooze: Snooze })[] } {
  if (!snoozes?.length) return { shown: actions, snoozed: [] }
  const by = new Map(snoozes.map((s) => [s.key, s]))
  const shown: Action[] = []
  const snoozed: (Action & { snooze: Snooze })[] = []
  for (const a of actions) {
    const s = by.get(a.id)
    // only the person's own items are put off (a wait Shepherdr handles isn't theirs to snooze)
    if (s && a.owner === 'you' && !woken(s, actions, snap, now)) snoozed.push({ ...a, snooze: s })
    else shown.push(a)
  }
  return { shown, snoozed }
}

/** the snoozes over now (woken: their time came, or something new about them), and those whose item isn't among the
 *  actions (gone: merged, answered; or not read yet, as just after a restart, which is why the store waits before
 *  letting one go: service/snooze.ts) */
export function settled(snoozes: Snooze[], actions: Action[], snap: Snap, now: number): { woke: string[]; gone: string[] } {
  const ids = new Set(actions.map((a) => a.id))
  const woke = snoozes.filter((s) => woken(s, actions, snap, now))
  return { woke: woke.map((s) => s.key), gone: snoozes.filter((s) => !woke.includes(s) && !ids.has(s.key)).map((s) => s.key) }
}

/** the next wake time among them (ms), or undefined */
export const nextWake = (snoozes: Snooze[] | undefined) =>
  (snoozes ?? []).reduce<number | undefined>((m, s) => (s.until !== null && (m === undefined || s.until < m) ? s.until : m), undefined)

/** "tomorrow at 14:05", "today at 18:30", "Mon 2 Dec at 09:00", or "until you wake it" */
export function untilWords(until: number | null, now = Date.now()): string {
  if (until === null) return 'until you wake it'
  const d = new Date(until), n = new Date(now)
  const time = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime()
  const diff = Math.round((day(d) - day(n)) / DAY)
  if (diff === 0) return `today at ${time}`
  if (diff === 1) return `tomorrow at ${time}`
  return `${d.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' })} at ${time}`
}

/** a Snooze from the page's call, checked (the service's own check of what a page sends) */
export function snoozeOf(b: any, now: number): Snooze | null {
  if (!b || typeof b.key !== 'string' || !/^[\w:./@-]{1,200}$/.test(b.key)) return null
  const until = b.until === null ? null : typeof b.until === 'number' && b.until > now && b.until <= now + SNOOZE_MAX_MS ? Math.round(b.until) : undefined
  if (until === undefined) return null
  const str = (v: unknown, n: number) => (typeof v === 'string' && v ? v.slice(0, n) : undefined)
  const task = str(b.task, 200), chat = str(b.chat, 200), what = str(b.what, 200)
  return { key: b.key, at: now, until, ...(task ? { task } : {}), ...(chat ? { chat } : {}), ...(what ? { what } : {}) }
}
