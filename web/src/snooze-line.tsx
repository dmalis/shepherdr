// Not now's own code (dmalis/shepherdr#673; snooze.tsx is what the first screen keeps): putting an item off with an
// Undo toast, Wake now, and a card's line while its item is put off: until when, Wake now and Another time (the
// presets, until you wake it, or a time picked in place). It comes after the first screen (later.tsx): only a tap or a
// card already put off needs it, and the page fetches it while idle soon after it opens.
import { useEffect, useRef, useState } from 'react'
import './snooze.css'
import { attempt, notice } from './kernel.ts'
import { openMenu } from './overlay.tsx'
import type { MenuRow } from './kernel.ts'
import { PRESETS, SNOOZE_MAX_MS, untilWords, type Snooze } from '@shared/snooze.ts'
import type { Item } from './snooze.tsx'

/** a card put off, said on the card itself ("back … tomorrow at 2:05 PM") */
export const snoozedLine = (when: string) =>
  when === 'until you wake it' ? 'Put off until you wake it. Something new about it brings it back sooner.'
    : `Back under Needs you ${when}, or sooner if something new comes up.`
export const snoozedToast = (when: string) => (when === 'until you wake it' ? 'Put off until you wake it' : `Put off until ${when}`)

/** the item this page just put off: its line takes the keyboard Not now had */
let justPut: string | null = null
/** the item Wake now just brought back: its card gives the keyboard to Not now (tasks' ReviewCard) */
let woke: string | null = null
export const tookWake = (key: string) => { if (woke !== key) return false; woke = null; return true }

/** puts it off until `until` (null: until woken); the toast says until when, with Undo. -> an error's words, or null */
export async function snooze(item: Item, until: number | null): Promise<string | null> {
  const no = await attempt({ type: 'snooze', ...item, until })
  if (no) return no
  justPut = item.key
  notice(snoozedToast(untilWords(until)), { tone: 'ok', ms: 5000, act: { label: 'Undo', run: () => void wake(item.key, true) } })
  return null
}

/** Wake now, or Undo: back under Needs you at once */
export async function wake(key: string, undo = false): Promise<string | null> {
  const no = await attempt({ type: 'wake', key })
  if (no) notice(no, { tone: 'error' })
  else if (!undo) { woke = key; notice('Back under Needs you', { tone: 'ok' }) }
  return no
}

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
