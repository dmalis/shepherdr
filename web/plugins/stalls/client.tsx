// The quiet stall view (plugin stalls, dmalis/shepherdr#488; fork/specs/never-stalls.md, "What we build now", step 3).
// First an install the sync recorded as held: a quiet line at the top of Tasks › Now with what holds it and for how
// long, and a tap opens the run that held it. Then each Working task that went quiet or is far past its time says so
// in its own row and header, "With Shepherdr · …" (web/shared/view.ts, from the task's `stall`). Both come only from
// what Shepherdr already recorded (service/stalls.ts). Quiet: never counted, never pushed, never red. Switched off in
// Settings › Plugins, the service sends neither and nothing here shows.
import { definePlugin, openTask, useUI } from '@client/kernel.ts'
import { I } from '@client/ui.tsx'
import { hereOn, type TaskFilter } from '@shared/task-filter.ts'
import { tierLabel } from '@shared/needs-words.ts'
import { agoShort, taskInSpace, taskOf } from '@shared/view.ts'
import type { Snapshot, StallHeld } from '@shared/types.ts'
import './stalls.css'

/** the held installs Tasks › Now shows here: all of them where the list shows every space's tasks; in one space only
 *  those whose run is one of its tasks. Only under All: a view (Needs you, or one from More) lists only its own rows */
export function heldHere(snap: Snapshot, f: TaskFilter, place: string): StallHeld[] {
  if (f.view) return []
  const held = snap.stalls?.held ?? []
  if (!hereOn(snap, f, place)) return held
  return held.filter((h) => {
    const t = taskOf(snap, h.task)
    return !!t && taskInSpace(t, place)
  })
}

export const HELD_LABEL = 'Install held'

function HeldRow({ h, now }: { h: StallHeld; now: number }) {
  const sub = tierLabel('shepherdr', h.what)
  const ago = agoShort(h.since, now)
  const inner = (
    <>
      <I n="pause" />
      <span className="n">
        <span className="l1">{HELD_LABEL}</span>
        <span className="l2">{sub}</span>
      </span>
      <span className="v">
        <time dateTime={new Date(h.since).toISOString()}>{ago}</time>
      </span>
    </>
  )
  const words = `${HELD_LABEL} for ${ago}: ${h.what}. ${sub.split(' · ')[0]}.`
  // a tap opens the run that held it; with its run no longer listed, the line only says it
  return h.task ? (
    <button type="button" className="row row2 stall" data-stall={h.id} aria-label={`${words} Open its run.`} onClick={() => openTask(h.task!)}>
      {inner}
    </button>
  ) : (
    <div className="row row2 stall" data-stall={h.id} role="note" aria-label={words}>
      {inner}
    </div>
  )
}

export function HeldLines({ snap, place }: { snap: Snapshot; place: string }) {
  const f = useUI((u) => u.tf)
  const held = heldHere(snap, f, place)
  if (!held.length) return null
  const now = Date.now()
  return (
    <div className="stalls">
      {held.map((h) => <HeldRow key={h.id} h={h} now={now} />)}
    </div>
  )
}

export default definePlugin({
  name: 'stalls',
  setup(reg) {
    reg.tasksTop.push({ order: 10, View: HeldLines })
  },
})
