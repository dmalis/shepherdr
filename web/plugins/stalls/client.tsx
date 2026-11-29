// The quiet stall view (plugin stalls, dmalis/shepherdr#488; fork/specs/never-stalls.md, "What we build now", step 3).
// First an install the sync recorded as held: a quiet line at the top of Tasks › Now with what holds it and for how
// long, and a tap opens the run that held it. Then each Working task that went quiet or is far past its time says so
// in its own row and header, "With Shepherdr · …" (web/shared/view.ts, from the task's `stall`). Both come only from
// what Shepherdr already recorded (service/stalls.ts). Quiet: never counted, never pushed, never red. Switched off in
// Settings › Plugins, the service sends neither and nothing here shows.
import { useId } from 'react'
import { definePlugin, openTask, useUI } from '@client/kernel.ts'
import { I } from '@client/ui.tsx'
import { hereOn, type TaskFilter } from '@shared/task-filter.ts'
import { tierLabel } from '@shared/needs-words.ts'
import { attentionOf } from '@shared/attention.ts'
import { agoShort, taskInSpace, taskOf } from '@shared/view.ts'
import type { Need, Snapshot, StallHeld } from '@shared/types.ts'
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

/** never-stalls 4a: the agents waiting on their own menu (Codex's rate-limit switch) Tasks › Now shows here, from the
 *  snapshot's own open Needs you actions (no read of its own; a done or archived task's is none): their red items stay
 *  where they are, and these quiet lines only say where work stands still. Only under All, and in a space only its own
 *  tasks' */
export function menusHere(snap: Snapshot, f: TaskFilter, place: string): Need[] {
  if (f.view) return []
  const menus = (snap.attention ?? attentionOf(snap)).actions
    .flatMap((a) => (a.need?.question?.menu && a.task && taskOf(snap, a.task) ? [a.need] : []))
  if (!hereOn(snap, f, place)) return menus
  return menus.filter((n) => taskInSpace(taskOf(snap, n.task)!, place))
}

export const MENU_LABEL = 'On its own menu'

/** a short age read in words ("6m" -> "for 6 minutes") */
export function forWords(short: string): string {
  const k = Number.parseInt(short, 10)
  const unit = ({ m: 'minute', h: 'hour', d: 'day', w: 'week' } as Record<string, string>)[short.slice(-1)]
  return unit && k ? `for ${k} ${unit}${k === 1 ? '' : 's'}` : 'just now'
}

// its name is its title, what it shows under it and how long its description (docs/design.md, "Names for screen
// readers"; the alerts list's rows)
function MenuRow({ n, now }: { n: Need; now: number }) {
  const q = n.question!
  const id = useId()
  const sub = tierLabel('person', q.title)
  const ago = agoShort(n.at, now)
  return (
    <button type="button" className="row row2 stall" data-stall-menu={n.id} aria-labelledby={`${id}t`} aria-describedby={`${id}s ${id}a`}
      onClick={() => openTask(n.task!)}>
      <I n="pause" />
      <span className="n">
        <span id={`${id}t`} className="l1">{MENU_LABEL}</span>
        <span id={`${id}s`} className="l2">{sub}</span>
      </span>
      <span className="v">
        <time id={`${id}a`} dateTime={new Date(n.at).toISOString()}>
          <span aria-hidden="true">{ago}</span>
          <span className="vh">{forWords(ago)}</span>
        </time>
      </span>
    </button>
  )
}

export function HeldLines({ snap, place }: { snap: Snapshot; place: string }) {
  const f = useUI((u) => u.tf)
  const held = heldHere(snap, f, place)
  const menus = menusHere(snap, f, place)
  if (!held.length && !menus.length) return null
  const now = Date.now()
  return (
    <div className="stalls">
      {held.map((h) => <HeldRow key={h.id} h={h} now={now} />)}
      {menus.map((n) => <MenuRow key={n.id} n={n} now={now} />)}
    </div>
  )
}

export default definePlugin({
  name: 'stalls',
  setup(reg) {
    reg.tasksTop.push({ order: 10, View: HeldLines })
  },
})
