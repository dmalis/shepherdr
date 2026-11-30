// Not now, as a snooze (dmalis/shepherdr#673; the rule: web/shared/snooze.ts): any Needs you card can put its item off.
// One tap puts it off for Settings › General's length, with an Undo toast (t3code's, Linear's and Gmail's Snooze);
// its card then says until when, with Wake now and Another time (the presets, until you wake it, or a time picked).
// The Ready card is its first user (web/plugins/tasks/client.tsx).
import { useEffect, useRef, useState } from 'react'
import './snooze.css'
import { attempt, notice } from './kernel.ts'
import { openMenu } from './overlay.tsx'
import type { MenuRow } from './kernel.ts'
import { PRESETS, SNOOZE_MAX_MS, snoozeFor, untilWords, type Snooze } from '@shared/snooze.ts'
import { snoozedLine, snoozedToast } from '@shared/ready-words.ts'
import type { Snapshot } from '@shared/types.ts'

/** what a card puts off: its Needs you action's id, and what it is about (to wake it early, and to list it) */
export type Item = { key: string; task?: string; chat?: string; what?: string }

/** the item's snooze while it holds (the service's Needs you says so), else undefined */
export const snoozeOf = (snap: Pick<Snapshot, 'attention'> | null | undefined, key: string): Snooze | undefined =>
  snap?.attention?.snoozed?.find((a) => a.id === key)?.snooze

/** the item this page just put off: its line takes the keyboard Not now had */
let justPut: string | null = null

/** puts it off until `until` (null: until woken); the toast says until when, with Undo. -> an error's words, or null */
export async function snooze(item: Item, until: number | null): Promise<string | null> {
  const no = await attempt({ type: 'snooze', ...item, until })
  if (!no) justPut = item.key
  if (no) return no
  notice(snoozedToast(untilWords(until)), { tone: 'ok', ms: 5000, act: { label: 'Undo', run: () => void wake(item.key, true) } })
  return null
}

/** the item Wake now just brought back: its card gives the keyboard to Not now (tasks' ReviewCard) */
let woke: string | null = null
export const tookWake = (key: string) => { if (woke !== key) return false; woke = null; return true }

/** Wake now, or Undo: back under Needs you at once */
export async function wake(key: string, undo = false): Promise<string | null> {
  const no = await attempt({ type: 'wake', key })
  if (no) notice(no, { tone: 'error' })
  else if (!undo) { woke = key; notice('Back under Needs you', { tone: 'ok' }) }
  return no
}

/** Not now's own length (Settings › General), from now */
export const notNowUntil = (snap: Pick<Snapshot, 'config'> | null | undefined, now = Date.now()) => now + snoozeFor(snap?.config?.snoozeFor)

/** the other times: each preset, until you wake it, or a time picked (as Linear's Snooze menu lists them) */
export function snoozeMenu(anchor: Element | null, item: Item, pick: () => void) {
  const rows: MenuRow[] = [
    ...PRESETS.map((p): MenuRow => ({ icon: 'clock', label: `For ${p.label}`, value: untilWords(Date.now() + p.ms), run: () => void snooze(item, Date.now() + p.ms) })),
    { icon: 'clock', label: 'Until you wake it', run: () => void snooze(item, null) },
    { icon: 'pen', label: 'Pick a time…', line: true, run: pick },
  ]
  openMenu(anchor, rows, { label: 'Put it off' })
}

const local = (ms: number) => {
  const d = new Date(ms - new Date(ms).getTimezoneOffset() * 60_000)
  return d.toISOString().slice(0, 16)
}

/** a card's line while its item is put off: until when, Wake now and Another time; a time picked in place */
export function SnoozedLine({ item, s }: { item: Item; s: Snooze }) {
  const [picking, setPicking] = useState(false)
  const wakeBtn = useRef<HTMLButtonElement>(null)
  const other = useRef<HTMLButtonElement>(null)
  // Not now had the keyboard and is gone (this line took its place): the keyboard goes to Wake now, never the page
  useEffect(() => {
    if (justPut !== item.key) return
    justPut = null
    if (document.activeElement === document.body) wakeBtn.current?.focus()
  }, [])
  // the picker closed (Put off or Cancel): the keyboard goes back to what opened it
  const closed = () => { setPicking(false); requestAnimationFrame(() => other.current?.focus()) }
  return (
    <div className="snz" data-snoozed="">
      <span className="s">{snoozedLine(untilWords(s.until))}</span>
      <span className="snz-acts">
        <button ref={wakeBtn} type="button" className="lk" onClick={() => void wake(item.key)}>Wake now</button>
        <button ref={other} type="button" className="lk" aria-haspopup="menu" onClick={(e) => snoozeMenu(e.currentTarget, item, () => setPicking(true))}>Another time</button>
      </span>
      {picking && <TimePick item={item} done={closed} />}
    </div>
  )
}

/** "Pick a time…": the browser's own date and time field (iOS's wheel on a phone), then Put off */
export function TimePick({ item, done }: { item: Item; done: () => void }) {
  const now = Date.now()
  const [v, setV] = useState(local(now + 24 * 3_600_000))
  const at = new Date(v).getTime()
  const ok = Number.isFinite(at) && at > now && at <= now + SNOOZE_MAX_MS
  // it opens from the menu's Pick a time…: the keyboard goes to its field (the menu gave it back to Another time)
  const field = useRef<HTMLInputElement>(null)
  useEffect(() => { const r = requestAnimationFrame(() => field.current?.focus()); return () => cancelAnimationFrame(r) }, [])
  return (
    <form className="snz-pick" onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); done() } }} onSubmit={(e) => { e.preventDefault(); if (ok) void snooze(item, at).then((no) => (no ? notice(no, { tone: 'error' }) : done())) }}>
      <label className="fld">
        <span>Back on</span>
        <input ref={field} className="inp" type="datetime-local" name="snooze-until" autoComplete="off" value={v} min={local(now)} max={local(now + SNOOZE_MAX_MS)} onChange={(e) => setV(e.target.value)} />
      </label>
      <button type="submit" className="btn pri" disabled={!ok}>Put off</button>
      <button type="button" className="lk" onClick={done}>Cancel</button>
    </form>
  )
}
