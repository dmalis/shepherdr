// The quiet stall view (plugin stalls, dmalis/shepherdr#488; docs/specs/never-stalls.md, "What we build now", step 3).
// First an install the sync recorded as held: a quiet line at the top of Tasks › Now with what holds it and for how
// long, and a tap opens the run that held it. Then each Working task that went quiet or is far past its time says so
// in its own row and header, "With Shepherdr · …" (web/shared/view.ts, from the task's `stall`). Last, one row per
// overdue wait (dmalis/shepherdr#597), oldest first: what waits, its kind and its recorded cause or "cause unknown", and
// since when. All come only from what Shepherdr already recorded (service/stalls.ts). Quiet: never counted, never
// pushed, never red. Switched off in Settings › Plugins, the service sends none of them and nothing here shows.
import { Fragment, useId, useState } from 'react'
import { definePlugin, go, openTask, useUI } from '@client/kernel.ts'
import { I } from '@client/ui.tsx'
import { placeFits, taskFits, type TaskFilter } from '@shared/task-filter.ts'
import { tierLabel } from '@shared/needs-words.ts'
import { attentionOf } from '@shared/attention.ts'
import { agoShort, taskOf } from '@shared/view.ts'
import type { Need, Snapshot, StallHeld, StallWait, WaitKind } from '@shared/types.ts'
import { stableCards } from './stable-card.tsx'
import './stalls.css'

/** a view (Needs you, or one from More), or a red count's "Needs you in …" (f.needs), lists only its own rows: these
 *  quiet lines are nobody's Needs you (task "Handoff rows say what": a held request is its receiving Assistant's) */
const quietOff = (f: TaskFilter) => !!f.view || !!f.needs?.length

/** the held installs Tasks › Now shows here: all of them where the list shows every space's tasks; in one space only
 *  those whose run is one of its tasks. Only under All (quietOff) */
export function heldHere(snap: Snapshot, f: TaskFilter, place: string): StallHeld[] {
  if (quietOff(f)) return []
  return (snap.stalls?.held ?? []).filter((h) => fits(snap, f, place, h.task))
}

/** dmalis/shepherdr#1176: a line shows where its task would (task-filter's one rule: the open space, the Space,
 *  Machine, Project and State picked), a line of no task where it was said (lineAt; none: Shepherdr's own) */
function fits(snap: Snapshot, f: TaskFilter, at: string, task?: string, lineAt?: string): boolean {
  const t = taskOf(snap, task)
  return t ? taskFits(snap, f, at, t) : placeFits(snap, f, at, lineAt)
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
  return (snap.attention ?? attentionOf(snap)).actions
    .flatMap((a) => (a.need?.question?.menu && a.task && taskOf(snap, a.task) ? [a.need] : []))
    .filter((n) => fits(snap, f, place, n.task))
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

/** dmalis/shepherdr#597: the overdue waits Tasks › Now shows here, oldest first, as the service sent them (only those
 *  past their kind's limit): all of them where the list shows every space's tasks; in a space those of its tasks, or
 *  of its own Assistant. Only under All */
export function waitsHere(snap: Snapshot, f: TaskFilter, place: string): StallWait[] {
  if (quietOff(f)) return []
  return (snap.stalls?.waits ?? []).filter((w) => fits(snap, f, place, w.task, w.place))
}

/** what each kind of wait is, first on its second line */
export const WAIT_LABEL: Record<WaitKind, string> = {
  stopped: 'Stopped', waiting: 'Waiting', after: 'Waiting on another project', quiet: 'Gone quiet', late: 'Past its time',
  reviewer: 'Reviewer waiting', held: 'Message held', ask: 'Request held', schedule: 'Schedule run held',
}
/** a wait with no recorded cause says so, never a guess */
export const CAUSE_UNKNOWN = 'cause unknown'
export const FIRST_SEEN = 'first seen by Shepherdr'
const WAIT_ICON: Record<WaitKind, 'stop' | 'pause' | 'clock' | 'send'> = {
  stopped: 'stop', waiting: 'pause', after: 'pause', reviewer: 'pause', schedule: 'pause', quiet: 'clock', late: 'clock',
  held: 'send', ask: 'send',
}

/** its second line: what kind of wait, its recorded cause or "cause unknown", and, with no start time on record, that
 *  its age counts from when Shepherdr first saw it */
export const waitLine = (w: StallWait) => [...(w.request ? requestHead(w.request) : [WAIT_LABEL[w.kind]]), w.cause ?? CAUSE_UNKNOWN,
  ...(w.observed ? [FIRST_SEEN] : []), ...(w.request?.by ? [`asked by “${w.request.by}”`] : [])].join(' · ')

/** task "Handoff rows say what": a request's last confirmed step. It is a wait only until it is delivered */
export const REQUEST_STEP = 'Sent, not delivered'
/** a request from another space: who asked and whose Assistant it goes to, then its step (the row's time is since
 *  when it was sent); the task that asked comes last, where a phone's two lines may cut it */
const requestHead = (r: NonNullable<StallWait['request']>) =>
  [`Request from ${r.from}${r.to ? ` to ${r.to}` : ''}`, REQUEST_STEP]

// as MenuRow: its name is what waits, its second line and how long its description (docs/design.md, "Names for
// screen readers"). A tap opens its task, else its space's chat; with neither the line only says it
function WaitRow({ w, now }: { w: StallWait; now: number }) {
  const id = useId()
  const ago = agoShort(w.since, now)
  const open = w.task ? () => openTask(w.task!) : w.place ? () => go(w.place!) : null
  const inner = (
    <>
      <I n={WAIT_ICON[w.kind]} />
      <span className="n">
        <span id={`${id}t`} className="l1">{w.what || WAIT_LABEL[w.kind]}</span>
        <span id={`${id}s`} className="l2">{waitLine(w)}</span>
      </span>
      <span className="v">
        <time id={`${id}a`} dateTime={new Date(w.since).toISOString()}>
          <span aria-hidden="true">{ago}</span>
          <span className="vh">{forWords(ago)}</span>
        </time>
      </span>
    </>
  )
  const named = { 'aria-labelledby': `${id}t`, 'aria-describedby': `${id}s ${id}a` }
  return open ? (
    <button type="button" className="row row2 stall" data-wait={w.id} {...named} onClick={open}>{inner}</button>
  ) : (
    <div className="row row2 stall" data-wait={w.id} role="note" {...named}>{inner}</div>
  )
}

/** the one command that lists every overdue wait on each machine that counted some past the list's bound (shepherdr-task
 *  overdue, on a linked machine through --on): its row ids start with the machine, "" for this one */
export function overdueCommands(waits: StallWait[]): string[] {
  const on = [...new Set(waits.filter((w) => (w.more ?? 0) > 0).map((w) => w.id.slice(0, Math.max(0, w.id.indexOf('|')))))]
  return on.sort().map((m) => (m ? `shepherdr-task --on ${m} overdue` : 'shepherdr-task overdue'))
}

/** the waits shown before "Show more": the oldest, so the list never pushes the tasks far down */
export const WAITS_FIRST = 5

export function HeldLines({ snap, place }: { snap: Snapshot; place: string }) {
  const f = useUI((u) => u.tf)
  const [all, setAll] = useState(false)
  const held = heldHere(snap, f, place)
  const menus = menusHere(snap, f, place)
  const waits = waitsHere(snap, f, place)
  if (!held.length && !menus.length && !waits.length) return null
  const now = Date.now()
  const rest = waits.length - WAITS_FIRST
  // each machine keeps its oldest waits of each kind in each space (service/stalls.ts WAITS_KEPT): the newer ones
  // past it, counted, and the command that lists every one on each machine that counted some
  const over = waits.reduce((n, w) => n + (w.more ?? 0), 0)
  const cmds = overdueCommands(waits)
  return (
    <div className="stalls">
      {held.map((h) => <HeldRow key={h.id} h={h} now={now} />)}
      {menus.map((n) => <MenuRow key={n.id} n={n} now={now} />)}
      {(all ? waits : waits.slice(0, WAITS_FIRST)).map((w) => <WaitRow key={w.id} w={w} now={now} />)}
      {rest > 0 && (
        <button type="button" className="fold stall-more" aria-expanded={all} onClick={() => setAll(!all)}>
          <I n={all ? 'up' : 'down'} c="s16" />
          {all ? 'Show fewer' : `Show ${rest} more`}
        </button>
      )}
      {over > 0 && (all || rest <= 0) && (
        <p className="stall-over">
          {over} newer {over === 1 ? 'wait' : 'waits'} not listed. To see {over === 1 ? 'it' : 'them all'}, run{' '}
          {cmds.map((c, i) => <Fragment key={c}>{i > 0 && ' and '}<code>{c}</code></Fragment>)}.
        </p>
      )}
    </div>
  )
}

export default definePlugin({
  name: 'stalls',
  setup(reg) {
    reg.tasksTop.push({ order: 10, View: HeldLines })
    reg.chatCards.push({ order: 46, cards: stableCards })
  },
})
