// Not now, as a snooze (dmalis/shepherdr#673; the rule: web/shared/snooze.ts): any Needs you card can put its item off.
// One tap puts it off for Settings › General's length, with an Undo toast (t3code's, Linear's and Gmail's Snooze);
// its card then says until when, with Wake now and Another time (the presets, until you wake it, or a time picked).
// The Ready card is its first user (web/plugins/tasks/client.tsx). This is what the first screen keeps; the rest comes
// later (snooze-line.tsx, later.tsx).
import { later, laterFailed, laterView } from './later.tsx'
import { SNOOZE_DEFAULT, type Snooze } from '@shared/snooze.ts'
import type { Snapshot } from '@shared/types.ts'

/** what a card puts off: its Needs you action's id, and what it is about (to wake it early, and to list it) */
export type Item = { key: string; task?: string; chat?: string; what?: string }

/** the item's snooze while it holds (the service's Needs you says so), else undefined */
export const snoozeOf = (snap: Pick<Snapshot, 'attention'> | null | undefined, key: string): Snooze | undefined =>
  snap?.attention?.snoozed?.find((a) => a.id === key)?.snooze

/** Not now's own length (Settings › General; the service sends it checked, service/next.ts), from now */
export const notNowUntil = (snap: Pick<Snapshot, 'config'> | null | undefined, now = Date.now()) => now + (snap?.config?.snoozeFor ?? SNOOZE_DEFAULT)

const part = later(() => import('./snooze-line.tsx'))

/** puts it off until `until` (null: until woken); the toast says until when, with Undo. -> an error's words, or null */
export const snooze = (item: Item, until: number | null): Promise<string | null> =>
  part.load().then((m) => m.snooze(item, until), (e: unknown) => (laterFailed(e), "Not now couldn't load. Nothing was put off."))

/** Wake now just brought this item back (its card gives the keyboard to Not now) */
export const tookWake = (key: string) => part()?.tookWake(key) ?? false

/** a card's line while its item is put off: until when, Wake now and Another time */
export const SnoozedLine = laterView(() => part.load().then((m) => m.SnoozedLine))
