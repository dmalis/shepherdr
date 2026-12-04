// Jump to the newest message (#1504): scrolled up away from a chat's end, a round ↓ above the box takes you back,
// with how many messages came since you left; End does the same. Back at the end, the chat follows again (stick.ts).
import { useSyncExternalStore } from 'react'

/** how far from its end a chat must be before the button shows: a little scroll never brings it up */
export const OFF_PX = 240

export interface OffEnd {
  /** messages from the agent (and the app's own rows) that came after you left the end */
  count: number
}

/** how many of these rows are new: those after the row that was last when you left, never what you sent yourself.
 *  Earlier pages loading at the top change nothing; a last row no longer there counts none. */
export function newSince(rows: { id: string; mine: boolean }[], last: string | null): number {
  if (last == null) return 0
  const i = rows.findIndex((r) => r.id === last)
  if (i < 0) return 0
  return rows.slice(i + 1).filter((r) => !r.mine).length
}

const now = new Map<string, OffEnd | null>()
const ends = new Map<string, () => void>()
const fns = new Set<() => void>()

/** what the chat's button shows now (null: at its end); the same answer keeps the same object */
export function setOffEnd(chat: string, a: OffEnd | null) {
  const was = now.get(chat) ?? null
  if (was?.count === a?.count && !was === !a) return
  now.set(chat, a)
  for (const fn of fns) fn()
}

export function useOffEnd(chat: string): OffEnd | null {
  return useSyncExternalStore(
    (fn) => (fns.add(fn), () => void fns.delete(fn)),
    () => now.get(chat) ?? null,
  )
}

/** the open chat says how it goes back to its end; the button and End call it */
export function onEnd(chat: string, go: () => void) {
  ends.set(chat, go)
  return () => {
    if (ends.get(chat) === go) ends.delete(chat)
  }
}

export function toEnd(chat: string | undefined): boolean {
  const go = chat ? ends.get(chat) : undefined
  go?.()
  return !!go
}

/** is the chat away from its end now (End's command shows only then) */
export const isOffEnd = (chat: string | undefined) => !!chat && !!now.get(chat)

/** room kept under a jumped-to card, so its last line (a card's buttons) is never under the ↓ button
 *  that floats over the chat's foot once its highlight ends (ds.css .toend: 40px high, 12px above the box), with 8px
 *  to spare */
export const JUMP_PAD = 60

/** how far to scroll so a jumped-to row shows (a tap on a red count, a link to a message): centred when it fits with
 *  JUMP_PAD to spare on each side, else its end in view, JUMP_PAD above the view's bottom, its top cut off instead.
 *  A card's buttons are at its end (Feedback 41a72cfa85: a tall Triage card opened on a phone hid its Yes and No). */
export function jumpBy(target: { top: number; height: number }, view: { top: number; height: number }): number {
  if (target.height <= view.height - 2 * JUMP_PAD) return target.top - view.top + (target.height - view.height) / 2
  return target.top + target.height - (view.top + view.height - JUMP_PAD)
}

/** keeps a jumped-to row where jumpBy put it while holds() says so and the reader hasn't touched the chat: the view
 *  shrinks after the jump as the box's reply line comes in, and the row grows as its card fills in, either of
 *  which pushed a tall card's buttons back below the fold (Feedback 41a72cfa85). -> stop. */
export function keepPlaced(sc: HTMLElement, el: HTMLElement, holds: () => boolean): () => void {
  if (typeof ResizeObserver === 'undefined') return () => {}
  const INPUT = ['wheel', 'touchstart', 'pointerdown', 'keydown'] as const
  const ro = new ResizeObserver(() => {
    if (!holds() || !sc.contains(el)) return stop()
    const by = jumpBy(el.getBoundingClientRect(), sc.getBoundingClientRect())
    if (Math.abs(by) >= 1) sc.scrollBy({ top: by, behavior: 'instant' })
  })
  function stop() {
    ro.disconnect()
    for (const e of INPUT) sc.removeEventListener(e, stop)
  }
  ro.observe(sc)
  ro.observe(el)
  for (const e of INPUT) sc.addEventListener(e, stop, { passive: true })
  return stop
}
