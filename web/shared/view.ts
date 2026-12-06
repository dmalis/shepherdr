// What the person sees, worked out from the server's data by plain rules (no model in this path): the list (Everything,
// machines as headings, groups, spaces), a task's status from its agent's report and the facts Shepherdr knows, its
// row's words and time, a space's "needs you" count. The app, the alerts and the voice all read it from here.
import type { Artifact, Automation, Machine, Place, Section, Snapshot, Task } from './types.ts'
import { yours } from './attention.ts'
import { lateWords, stallCause, stalledWords, tierLabel, NEUTRAL_WORDS, STALLED, WAITING_ON, WAITS_ON_WORDS } from './needs-words.ts'
import { afterMergeNote } from './after-merge.ts'
import { inSlots, type Slotted } from './group-slots.ts'
import { answeredWords } from './answered.ts'
import { checksLine } from './checks-wait.ts'
import { day } from '../../core/tasks.js'
import { redAccept } from './main-breaks.ts'

export type Space = Place

/* ---------- spaces ---------- */

/** Everything: the root space, one agent in a home folder on the serving machine */
export function everything(snap: Snapshot): Place | undefined {
  return snap.places.find((p) => p.id === snap.everything) ?? snap.places.find((p) => p.home && p.machine === snap.host)
}

export const isEverything = (snap: Snapshot, id: string) => everything(snap)?.id === id

/** a machine's home space: its home folder's. The main machine's sits beside Everything in the same folder (3.2.8), a
 *  space of its own. A space like any other: renamed, grouped, archived or removed; New space at ~ there brings it back. */
export const isHomeSpace = (snap: Snapshot, p: Pick<Place, 'id' | 'home' | 'machine'>) => !!p.home && !isEverything(snap, p.id)

/** a home space nobody named: it shows as ~ with a folder icon (a name given shows as any space's, with #) */
export const isTilde = (snap: Snapshot, p: Pick<Place, 'id' | 'home' | 'machine' | 'unnamed'>) => isHomeSpace(snap, p) && !!p.unnamed

/** a space the app shows: Everything, every machine's home space or a space */
export function placeOf(snap: Snapshot, id: string | null | undefined): Place | undefined {
  if (!id) return undefined
  return snap.places.find((x) => x.id === id)
}

/** the spaces of the list: every space but Everything (every machine's home space among them) */
export const spacesOf = (snap: Snapshot) => snap.places.filter((p) => !isEverything(snap, p.id))

/** a space's name as its row shows it: ~ for a machine's home space nobody named */
export const spaceName = (snap: Snapshot, p: Pick<Place, 'id' | 'home' | 'machine' | 'name' | 'unnamed'>) => (isTilde(snap, p) ? '~' : p.name)

/** "#shop", "~ on vm" (another machine's home space, unnamed), or "Everything" */
export function spaceLabel(snap: Snapshot, id: string): string {
  if (isEverything(snap, id)) return 'Everything'
  const p = snap.places.find((x) => x.id === id)
  if (p && isTilde(snap, p)) return `~ on ${machineLabel(snap, p.machine)}`
  return p ? `#${p.name}` : ''
}

export const machineOf = (snap: Snapshot, key: string): Machine | undefined => snap.machines.find((m) => m.machine === key)

/** A space's folder (SHEP-302): `short` as it shows, its own machine's home as ~ (the service gives it so); `full` the
 *  whole path on its machine; `machine` named when it is not the one Shepherdr runs on. */
export function folderOf(snap: Snapshot, p: Pick<Place, 'machine' | 'where' | 'folder'>): { short: string; full: string; machine: string | null } {
  const short = (p.where || p.folder || '').replace(/(.)\/+$/, '$1')
  return { short, full: p.folder || short, machine: p.machine && p.machine !== snap.host ? machineLabel(snap, p.machine) : null }
}

/** a folder as it shows: its path as it is, ~ for the home folder and / for the root, never a made-up name */
export const folderName = (path: string) => path || '/'
/** what a chat's header says of where it is (SHEP-360): the folder as it is (~ and / too, never a made-up name; a
 *  path's start gives way: `cut`), and its machine when that adds something: another machine, or Everything's home */
export function headerWhere(snap: Snapshot, p: Pick<Place, 'id' | 'machine' | 'where' | 'folder'>): { path: string; cut: boolean; full: string; machine: string | null } | null {
  const f = folderOf(snap, p)
  const every = isEverything(snap, p.id)
  if (!f.short && !every) return null
  const short = every && !f.short ? '~' : f.short
  return { path: short, cut: short !== '~' && short !== '/', full: f.full || '~', machine: f.machine ?? (every ? machineLabel(snap, p.machine) : null) }
}
export const machineLabel = (snap: Snapshot, key: string) => machineOf(snap, key)?.name ?? key

/** a machine the serving one can't reach now */
export const unreachable = (m: Machine | undefined) => !!m && m.status === 'off' && !m.connecting

/** SHEP-310: herdr-core's why for a link whose far side answers with another core than the one it holds */
export const staleLink = (why: string | undefined) => !!why && /a different core answers there/.test(why)
/** what the Machines page says of such a link (shepherdr-task's words: machines.STALE_WORDS) */
export const STALE_LINK = 'A different herdr-core answers there now (it was set up again since it was linked), so nothing gets through. ' +
  'Run shepherdr-task carry-over on the computer that serves this app to link it again.'

/** the machine a space is on can't be reached */
export function placeDown(snap: Snapshot, id: string): Machine | undefined {
  const p = snap.places.find((x) => x.id === id)
  const m = p && machineOf(snap, p.machine)
  return unreachable(m) ? m : undefined
}

/** "Can't reach vm · last seen 14:02" */
export function downWords(m: Machine): string {
  return `Can't reach ${m.name}${m.unreachableSince ? ` · last seen ${m.unreachableSince}` : ''}${m.linkWhy ? ' · its link is broken' : ''}`
}

/** "#shop · mac-mini", or "Everything · mac-mini" */
export function whereWords(snap: Snapshot, placeId: string): string {
  const p = snap.places.find((x) => x.id === placeId)
  if (!p) return ''
  return `${spaceLabel(snap, placeId)} · ${machineLabel(snap, p.machine)}`
}

export interface ListGroup {
  id: string
  name: string
  spaces: Place[]
  /** the loose spaces above it, as last dragged (web/shared/group-slots.ts) */
  after?: string[]
}
/** which spaces a machine's heading shows */
export type ListFilter = 'Active' | 'Archived' | 'All'

export interface ListMachine {
  machine: Machine
  /** a few words when it needs attention (a warning mark that opens Settings › Machines) */
  warn: string
  /** what its filter shows, and how many of its spaces are archived (the filter's menu says) */
  filter: ListFilter
  archived: number
  /** the groups as the person ordered them, and the spaces in no group */
  groups: ListGroup[]
  spaces: Place[]
  /** both in one order, as the list shows them (web/shared/group-slots.ts) */
  items: Slotted<ListGroup>[]
}

/** why a machine carries a warning mark: out of reach, or disk or memory over 90% */
export function machineWarn(m: Machine): string {
  if (unreachable(m)) return "Can't reach"
  const hot = m.health?.meters.find((x) => /disk|memory/i.test(x.name) && x.pct > 90)
  return hot ? `${/disk/i.test(hot.name) ? 'Disk' : 'Memory'} nearly full` : ''
}

/** the list under Everything: machines as headings, their groups and spaces, as each machine's filter says (one for
 *  all, or by machine key); every machine stays, with how many archived spaces it has */
export function listOf(snap: Snapshot, filter: ListFilter | ((machine: string) => ListFilter)): ListMachine[] {
  const sections: Section[] = (snap.sections ?? []).filter((s) => s.id !== 'pinned')
  return snap.machines.map((machine) => {
    const f = typeof filter === 'function' ? filter(machine.machine) : filter
    // its home space (the main machine's beside Everything) is one of its spaces, first in the service's order until
    // moved: grouped, archived or removed like any
    const all = snap.places.filter((p) => p.machine === machine.machine && (!p.home || isHomeSpace(snap, p)))
    const mine = all.filter((p) => f === 'All' || (f === 'Archived') === !!p.archived)
    const groups = sections
      .filter((s) => (s.machine ?? snap.host) === machine.machine)
      .map((s) => ({ id: s.id, name: s.name, spaces: s.spaces.map((id) => mine.find((p) => p.id === id)).filter((p): p is Place => !!p), ...(s.after ? { after: s.after } : {}) }))
    const grouped = new Set(groups.flatMap((g) => g.spaces.map((p) => p.id)))
    // the archived view lists spaces only
    const shown = f === 'Archived' ? [] : groups
    const spaces = mine.filter((p) => f === 'Archived' || !grouped.has(p.id))
    return { machine, warn: machineWarn(machine), filter: f, archived: all.filter((p) => p.archived).length, groups: shown, spaces, items: inSlots(shown, spaces) }
  })
}

/** the group a space is in */
export function groupOf(snap: Snapshot, placeId: string): Section | undefined {
  return (snap.sections ?? []).find((s) => s.id !== 'pinned' && s.spaces.includes(placeId))
}

/* ---------- a task's status ---------- */

/** the groups of Tasks › Now */
export type TaskState = 'ask' | 'ready' | 'working' | 'next' | 'done' | 'archived'

/** Which group a task is in. First match wins, as the plan's status table: a fact before the agent's report. */
export function tstate(t: Task): TaskState {
  if (t.archived) return 'archived'
  if (t.status === 'done') return 'done'
  if (t.status === 'merging' || t.accepting) return 'working'
  if (t.status === 'ready') return 'ready'
  // Statements never ask: a wait on words that ask nothing is its agent's own work, never a wait (attention.ts)
  if (t.status === 'need' && t.action?.statement) return 'working'
  if (t.status === 'need' || t.stopped) return 'ask'
  if (t.status === 'work') return 'working'
  return 'next'
}

/** a status's colour (docs/design.md, Colour): `ask` is red, kept for what a person has to act on; `warn` amber, a
 *  failed check its agent fixes (UI 11) */
export type Tone = 'ask' | 'ready' | 'working' | 'warn' | 'mute'

/** on a branch or worktree: Mark as done merges it, and closing it without merging says so */
export const onBranch = (t: Task) => t.repo === 'branch' || (t.repo === undefined && !!(t.branch || t.pr))

/** fork Needs you 5/6: stopped by the person: Paused, a group of its own (and under the Stopped view), never counted
 *  (web/shared/attention.ts; dmalis/shepherdr#756) */
export const paused = (t: Task) => tstate(t) === 'ask' && t.stopped?.by === 'you' && t.action?.owner !== 'you'

/** Tasks grouped by who's up: the developer parked it on purpose (its Assistant's answer --waits-on parked): Paused's
 *  group, never Working's, Needs you's or overdue, and its chat offers no reply bubbles */
export const parked = (t: Task) => !!t.action?.on && t.action.on in PARKED
const PARKED = { parked: true } as const

/** fork Needs you 5/6: its wait is one the space's Shepherdr handles first: quiet, never counted */
export const withShepherdr = (t: Task) => t.action?.owner === 'shepherdr' && !t.action.statement

/** Statements never ask: its agent stayed idle past its limit after words that asked nothing: a stall that is nobody's
 *  turn, said in amber with since when and its words ("Stalled since 14:02 · Its agent stopped after saying …") */
export const statementStalled = (t: Task) => t.action?.statement === 'stalled'
const statementLine = (t: Task) => `${STALLED} since ${day(t.action!.since)} · ${t.action!.what}`

/** #883: Shepherdr's own wait past its Late after: a stall, said in amber (waiting, docs/design.md), never Needs you's
 *  red. "Waiting for Shepherdr since 14:02", since the wait began */
export const lateWait = (t: Task) => withShepherdr(t) && !!t.action?.late
const lateLine = (t: Task) => lateWords(day(t.action!.since))

/** #965: late, its question sent once more with no answer, or not to be sent at all: stalled, said in amber with its
 *  cause ("Stalled · Shepherdr hasn't answered since 13:37 · it is idle: …"), never Needs you's red */
export const stalledWait = (t: Task) => withShepherdr(t) && !!t.action?.stalled
/** the stall's cause alone, for the stall view's row */
export const stallCauseOf = (t: Task) => (t.action?.stalled ? stallCause(t.action.stalled, day) : undefined)
const stalledLine = (t: Task) => stalledWords(day(t.action!.since), stallCauseOf(t)!)
/** #965: a wait Shepherdr settles, whom it waits on and since when, then its own words unless they only say the same
 *  ("Waiting for Shepherdr's decision") */
const waitingOnLine = (t: Task) => [lateLine(t), ...(t.action!.what && !/^waiting (?:for|on) shepherdr\b/i.test(t.action!.what) ? [t.action!.what] : [])].join(' · ')

/** fork Needs you 5/6: the group a task is in: Needs you only while an action of yours holds it (a Working task with a
 *  hand-up standing too); a wait Shepherdr handles and Paused go under Working. A task without its projection
 *  (no `action` known, an old snapshot) by its status alone. */
export function taskGroup(t: Task): TaskState {
  const s = tstate(t)
  if (s === 'done' || s === 'archived') return s
  if (t.action?.owner === 'you') return s === 'ready' ? 'ready' : 'ask'
  if ((s === 'ask' || s === 'ready') && t.action) return 'working'
  if (s === 'ask' && t.stopped?.by === 'you') return 'working'
  return s
}

/** the status word of a task's status line */
export function statusWord(t: Task): { word: string; tone: Tone } {
  const s = tstate(t)
  if (s === 'done' || s === 'archived') return { word: doneWords(t).split(' · ').slice(0, t.merged ? 1 : 2).join(' · '), tone: 'mute' }
  if (t.status === 'merging' || t.accepting) return { word: 'Merging', tone: 'working' }
  if (t.checksWait) return { word: t.checksWait.state === 'failed' ? 'A check failed' : 'Waiting for checks', tone: t.checksWait.state === 'failed' ? 'warn' : 'mute' }
  if (s === 'ready') return { word: 'Ready for review', tone: 'ready' }
  // fork Needs you 5/6: stopped by the person is Paused, no one's; a wait Shepherdr handles first is quiet
  if (paused(t)) return { word: NEUTRAL_WORDS.paused, tone: 'mute' }
  // Tasks grouped by who's up: its Assistant said the step is another task's, project's or a Shepherdr fix's
  if (t.action?.on) return { word: WAITS_ON_WORDS[t.action.on], tone: 'mute' }
  if (stalledWait(t) || statementStalled(t)) return { word: STALLED, tone: 'warn' }
  if (lateWait(t)) return { word: lateLine(t), tone: 'warn' }
  if (s === 'ask' && withShepherdr(t)) return { word: WAITING_ON, tone: 'mute' }
  if (t.stopped) return { word: 'Stopped', tone: stoppedTone(t) }
  if (s === 'ask') return { word: 'Needs you', tone: 'ask' }
  if (s === 'working') return { word: t.waitsDesktop ? 'Waiting for the desktop' : 'Working', tone: 'mute' }
  return { word: 'Up next', tone: 'mute' }
}

/** UI 11: red is Needs you (docs/design.md, Colour): a stopped task is red only while it waits on the person, quiet
 *  while someone else's action holds it */
const stoppedTone = (t: Task) => (taskGroup(t) === 'ask' ? 'ask' : 'mute')

/** how a finished task ended: "Done and merged · 1 link fixed", "Done · not merged", "Done · nothing to do" */
export function doneWords(t: Task): string {
  if (t.quiet === 'nothing') return 'Done · nothing to do'
  // dmalis/shepherdr#48: what came after its merge, offered as a follow-up (after-merge.ts)
  if (t.merged) return `Done and merged${t.doneNote ? ` · ${t.doneNote}` : ''}${afterMergeNote(t.afterMerge) ? ` · ${afterMergeNote(t.afterMerge)}` : ''}`
  if (t.quiet === 'told') return `Done · ${t.doneNote ?? 'told you in its chat'}`
  if (t.nothingToMerge) return 'Done · nothing to merge'
  if (onBranch(t)) return 'Done · not merged'
  return `Done${t.doneNote ? ` · ${t.doneNote}` : ''}`
}

/** a task row's second line: what it says now (nothing for a plain task not started yet) */
/** A report that says the agent needs a decision is only a waiting line when it actually stops. */
export const waitingReport = (text?: string | null) => /^needs\b/i.test(text?.trim() ?? '')

/** a Working task whose agents are all idle (their live state), with no line of their own: what it waits for */
export const IDLE = 'Its agent is idle, waiting for a message'
/** the same with no agent of its own running at all (it ended: waiting on checks, say) */
export const GONE = 'No agent running'

/** a task's row words; just after its prompt was answered, that answer first (dmalis/shepherdr#45) */
export const taskLine = (t: Task): string => answeredWords(t, rowLine(t))

function rowLine(t: Task): string {
  const s = tstate(t)
  // dmalis/shepherdr#706: queued (archived too), why it can't start; a Needs you one says it from its attention
  if (t.queueHeld && (s === 'next' || s === 'archived')) return t.queueHeld
  if (s === 'done' || s === 'archived') return doneWords(t)
  if (t.status === 'merging' || t.accepting) return 'Merging…'
  if (s === 'ready') return 'Ready for review'
  // dmalis/shepherdr#756: since when, and what it keeps for its resume (its base moved), as a stopped row says why
  if (paused(t)) return [t.stopped?.at ? `${NEUTRAL_WORDS.paused} since ${day(t.stopped.at)}` : NEUTRAL_WORDS.paused, ...(t.stopped?.kept?.length ? [t.stopped.kept.join(", ")] : [])].join(" · ")
  // Tasks grouped by who's up: whom it waits on, then what, as its Assistant said it (shepherdr-task answer --waits-on)
  if (parked(t)) return `${WAITS_ON_WORDS.parked} since ${day(t.action!.since)} · ${t.action!.what}`
  if (t.action?.on) return `${WAITS_ON_WORDS[t.action.on]} · ${t.action.what}`
  // #883: late, with its cause after it unless the cause only says the same ("Waiting for Shepherdr's decision")
  if (stalledWait(t)) return stalledLine(t)
  if (statementStalled(t)) return statementLine(t)
  // #965: whom it waits on and since when, late (amber) or not (quiet)
  if (lateWait(t) || (s === 'ask' && withShepherdr(t))) return waitingOnLine(t)
  // #883: a wait that is the person's (handed up, or no Shepherdr runs to settle it: its need says so first) names
  // the question they must answer, never the worker's own "Waiting for Shepherdr's decision" (only a wait is handed up)
  if (t.action?.up) return t.action.what
  if (s === 'ask' && t.queueHeld) return t.queueHeld  // dmalis/shepherdr#706: in Needs you, still why, never a reply
  if (t.stopped) return `Stopped${t.stopped.why ? ` · ${t.stopped.why}` : ''}`
  // #934: under Needs you for its red main's Accept: what that Accept does, as its card and pin say it
  if (t.action?.owner === 'you' && redAccept(t)) return redAccept(t)!.words
  if (s === 'ask') return t.report?.msg || (t.blocked === 'prompt' ? 'Waiting at a prompt' : t.blocked === 'permission' ? 'Wants to run a command' : 'Waits for your reply')
  if (t.checksWait) return checksLine(t.checksWait)
  if (s === 'working') {
    // dmalis/shepherdr#488 (plugin stalls): went quiet, or far past its time, as Shepherdr's news found it: quiet
    if (t.stall) return tierLabel('shepherdr', t.stall.words)
    if (t.waitsDesktop) return 'Waiting for the desktop'
    if (t.queuedQuestions) return `Working · ${t.queuedQuestions} ${t.queuedQuestions === 1 ? 'question' : 'questions'} for you`
    const report = t.report?.msg
    const idle = t.agentGone ? GONE : IDLE
    if (waitingReport(report)) return t.agentIdle ? idle : 'Working'
    // dmalis/shepherdr#48: its agent idle (or none running), no line of its own: says so, never a bare Working
    return report || (t.agentIdle ? idle : t.schedule ? 'Started by its schedule' : '')
  }
  // layer 3d: added for later: nothing starts it (its tasks before it named, never "Starts after")
  if (t.addedBy !== undefined) return ['Not started', ...(t.addedBy ? [`added by ${ADDERS[t.addedBy]}`] : []), ...(t.afterTitle ? [`after ${t.afterTitle}`] : [])].join(' · ')
  return t.afterTitle ? afterWords(t) : t.startsAt ? `Starts ${dayTime(t.startsAt)}` : ''
}
const ADDERS = { person: 'you', assistant: 'your Assistant', agent: 'an agent', schedule: 'its schedule', triage: "Shepherdr's Triage" }

/** an open task's header line (#1473): its list row's words, else its state in a word ("Working", "Up next"), and the
 *  time left; one line, cut with … where it doesn't fit */
export function headLine(t: Task): string {
  const words = taskLine(t) || statusWord(t).word
  const left = leftWords(etaOf(t))
  return left && !words.includes(left) ? `${words} · ${left}` : words
}

/** what an Up next task waits for, short: "Starts after Fix typo", or "Starts after 6 tasks" when it waits for several
 *  (a long title then a cut-off line said less than the count) */
/** "One wait, one since": a task whose prerequisites are all done, in its Start dialog and brief */
export const AFTER_DONE = 'What it waited for is done, so it can start now'

export function afterWords(t: Pick<Task, 'afterTitle' | 'afterMore'>): string {
  if (!t.afterTitle) return ''
  return t.afterMore ? `Starts after ${t.afterMore + 1} tasks` : `Starts after ${t.afterTitle}`
}

/** "2h", "5m", "1w": how long ago, short */
export function agoShort(ms: number, now = Date.now()): string {
  const m = Math.max(0, Math.round((now - ms) / 60000))
  if (m < 1) return 'now'
  if (m < 60) return `${m}m`
  const h = Math.round(m / 60)
  if (h < 24) return `${h}h`
  const d = Math.round(h / 24)
  return d < 7 ? `${d}d` : `${Math.round(d / 7)}w`
}

/** how long ago as a screen reader says it: "5 minutes ago", where a row shows "5m ago" (UI 16) */
export function agoWords(at: number, now = Date.now()): string {
  const short = agoShort(at, now)
  if (short === 'now') return 'just now'
  const n = Number.parseInt(short, 10)
  const unit = ({ m: 'minute', h: 'hour', d: 'day', w: 'week' } as const)[short.slice(-1) as 'm' | 'h' | 'd' | 'w']
  return `${n} ${unit}${n === 1 ? '' : 's'} ago`
}

/** "Fri 9:00" */
export function dayTime(ms: number): string {
  const d = new Date(ms)
  const today = new Date().toDateString() === d.toDateString()
  const time = `${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`
  return today ? `today ${time}` : `${d.toLocaleDateString('en', { weekday: 'short' })} ${time}`
}

/** A task's time left as its agent reports it (shepherdr-task status --left, counted down by the service), in minutes:
 *  only while it works (frozen and not shown while it waits on you); none when it gave none. 0: under a minute. */
export function etaOf(t: Task): number | null {
  const eta = t.report?.eta
  if (tstate(t) !== 'working' || t.status === 'merging' || t.accepting || t.checksWait || t.waitsDesktop || t.report?.paused) return null
  return typeof eta === 'number' && eta >= 0 ? eta : null
}

/** "10 min left", "2 h left" */
export function leftWords(min: number | null): string {
  if (min === null) return ''
  return min < 1 ? 'under a minute left' : min < 60 ? `${min} min left` : `${Math.round(min / 60)} h left`
}

/** the time left as few letters as fit under a task's status icon: "<1m", "13m", "59m", "1h", "2h"; nothing unknown */
export function leftShort(min: number | null | undefined): string {
  if (min === null || min === undefined || !Number.isFinite(min) || min < 0) return ''
  if (min < 1) return '<1m'
  if (min < 60) return `${Math.round(min)}m`
  return `${Math.round(min / 60)}h`
}

/** How a task's status icon draws (SHEP-321, as before 3.2.0: a ring filled by the % done its agent reports, the time
 *  left under it). `check`: finished (Ready for review, merging, Done). Otherwise the ring: `pct` its share done
 *  (0-100; null: none reported yet, an alive indeterminate ring while it works), `tone` its colour, `mark` the small
 *  sign that tells states apart without colour (needs you: the ring's inside softly tinted; stopped: a square; not started, waiting for the person's Start: a dotted ring, as
 *  Linear's Backlog; Up next and Scheduled are a plain empty ring, as its Todo). `fail`: a check failed, its agent
 *  fixing it: an amber disc with a cross, as GitHub's failed check, never Needs you's red (UI 11). */
export interface Ring {
  /** pending: a still dot, never a turning ring: a ready task waiting on its pull request's checks (dmalis/shepherdr#42),
   *  or its agent idle on a Working task (#48), as GitHub's and Vercel's pending mark */
  kind: 'check' | 'ring' | 'pending' | 'fail'
  tone: 'working' | 'ask' | 'warn' | 'ready' | 'mute'
  pct: number | null
  mark?: 'tint' | 'stop' | 'unstarted'
  /** the words a screen reader says for it */
  label: string
}

export function ringOf(t: Task): Ring {
  const s = tstate(t)
  if (s === 'done' || s === 'archived') return { kind: 'check', tone: 'mute', pct: 100, label: 'Done' }
  if (t.checksWait) return t.checksWait.state === 'failed' ? { kind: 'fail', tone: 'warn', pct: null, label: checksLine(t.checksWait) } : { kind: 'pending', tone: 'working', pct: null, label: checksLine(t.checksWait) }
  if (s === 'ready' || t.status === 'merging' || t.accepting) return { kind: 'check', tone: 'ready', pct: 100, label: s === 'ready' ? 'Ready for review' : 'Merging' }
  const p = t.report?.progress
  const pct = typeof p === 'number' && Number.isFinite(p) ? Math.max(0, Math.min(100, Math.round(p))) : null
  const done = pct === null ? '' : `, ${pct}% done`
  if (paused(t)) return { kind: 'ring', tone: 'mute', pct, mark: 'stop', label: `${NEUTRAL_WORDS.paused}${done}` }
  // a wait Shepherdr handles: a still dot, as a pending one, never the tinted ring of Needs you; amber once late (#883)
  if ((stalledWait(t) || statementStalled(t)) && !t.stopped) return { kind: 'pending', tone: 'warn', pct, label: STALLED }
  if (lateWait(t) && !t.stopped) return { kind: 'pending', tone: 'warn', pct, label: lateLine(t) }
  if (s === 'ask' && withShepherdr(t)) return t.stopped ? { kind: 'ring', tone: 'mute', pct, mark: 'stop', label: `${tierLabel('shepherdr', 'Stopped')}${done}` } : { kind: 'pending', tone: 'mute', pct, label: WAITING_ON }
  if (t.stopped) return { kind: 'ring', tone: stoppedTone(t), pct, mark: 'stop', label: `Stopped${done}` }
  if (s === 'ask') return { kind: 'ring', tone: 'ask', pct, mark: 'tint', label: `Needs you${done}` }
  // its agent idle (live state), no progress to draw: a still dot, the turning ring only for real work (dmalis/shepherdr#48)
  if (s === 'working' && t.agentIdle && pct === null && !t.accepting) return { kind: 'pending', tone: 'working', pct, label: t.agentGone ? 'No agent running' : 'Idle' }
  if (s === 'working') return { kind: 'ring', tone: 'working', pct, label: `Working${done}` }
  // added and waiting for the person's Start (SHEP-369): a dotted ring; queued or scheduled (starts by itself): a solid empty one
  if (t.status === 'todo' && !t.agent && !t.started) return { kind: 'ring', tone: 'mute', pct: pct ?? 0, mark: 'unstarted', label: 'Not started' }
  return { kind: 'ring', tone: 'mute', pct: pct ?? 0, label: 'Up next' }
}

/** the time at the right of a task's row: how long a Needs you row has waited for the person, how long ago a Done row
 *  ended. A Working row's time left sits under its status icon instead (leftShort). */
export function taskWhen(t: Task, now = Date.now()): string {
  const s = tstate(t)
  if ((s === 'ask' || s === 'ready') && (paused(t) || withShepherdr(t))) return ''
  if (s === 'ask' || s === 'ready') return t.needsAt ? agoShort(t.needsAt, now) : ''
  if (s === 'done') return t.doneAt ? agoShort(t.doneAt, now) : ''
  return ''
}

export const taskOf = (snap: Snapshot, id: string | null | undefined): Task | undefined => (id ? snap.tasks.find((t) => t.id === id) : undefined)

/** a task's chat on the server (its agent's, or where one would be) */
export const taskChat = (t: Task) => t.agent?.chat ?? `${t.id}/worker`

/** the short id shown as small print in a task's header ("SHOP-12" of "vm:SHOP-12") */
export const taskRef = (t: Task) => t.id.replace(/^.*:/, '')

/** the tasks a view lists: every one from Everything, a space's own inside it */
export function tasksIn(snap: Snapshot, placeId: string): Task[] {
  return isEverything(snap, placeId) ? snap.tasks : snap.tasks.filter((t) => taskInSpace(t, placeId))
}

/** SHEP-325: a space's Tasks and its count hold what it started and what works in its folder (the window's rule) */
export const taskInSpace = (t: Task, placeId: string) => t.place === placeId || !!t.also?.includes(placeId)

/* ---------- where a task works (SHEP-325) ---------- */

/** a task's folder as one key: its machine and folder */
export const workKey = (t: Task) => (t.work ? `${t.on}:${t.work.folder}` : '')

/** "shepherdr", "~", "~/notes": a repo by its name, any other folder by its path */
export const workName = (t: Task) => (t.work ? (t.work.repo ? t.work.name : folderName(t.work.short || t.work.name)) : '')

/** what a task's tag says: where it works, and its machine only when there is more than one ("shepherdr · mac-mini") */
export function workWords(snap: Snapshot, t: Task): string {
  const name = workName(t)
  if (!name) return ''
  return snap.machines.length > 1 ? `${name} · ${machineLabel(snap, t.on)}` : name
}

export interface Repo {
  key: string
  name: string
  folder: string
  /** its folder as it shows (~/dev/shop) */
  short: string
  machine: string
  repo: boolean
  /** its tasks, archived ones left out */
  tasks: Task[]
}

/** the repos and folders tasks work in, most tasks first (then by name); a repo's tag and Everything's filter use it */
export function reposOf(snap: Snapshot): Repo[] {
  const by = new Map<string, Repo>()
  for (const t of snap.tasks) {
    if (!t.work) continue
    const k = workKey(t)
    const r = by.get(k) ?? by.set(k, { key: k, name: workName(t), folder: t.work.folder, short: t.work.short || t.work.folder, machine: t.on, repo: t.work.repo, tasks: [] }).get(k)!
    if (!t.archived) r.tasks.push(t)
  }
  return [...by.values()].sort((a, b) => b.tasks.length - a.tasks.length || a.name.localeCompare(b.name))
}

/** the space working in a repo's folder on its machine, if one does */
export const spaceOnFolder = (snap: Snapshot, r: Pick<Repo, 'folder' | 'machine'>) =>
  snap.places.find((p) => !p.archived && p.machine === r.machine && p.folder === r.folder)

/** "Asked in #root": the space that asked for a task, in words */
export const askedWords = (snap: Snapshot, t: Task) => (t.asked && snap.places.some((p) => p.id === t.asked) ? `Asked in ${spaceLabel(snap, t.asked)}` : '')

/** Tasks grouped by who's up: whom a Working or queued task waits on, when not on its own agent. Whose turn is the
 *  Needs module's answer (web/shared/attention.ts: its lead action's owner, and `on` when its Assistant said the step
 *  is another task's, project's or a Shepherdr fix's); the rest are typed facts: behind another task in its landing
 *  line, its base branch red, a queued task's --after. Never read from a row's words. */
export function waitsOn(t: Task): 'assistant' | 'elsewhere' | null {
  if (parked(t)) return null
  if (withShepherdr(t)) return t.action!.on ? 'elsewhere' : 'assistant'
  if (t.action?.owner === 'you') return null
  if (t.landsAfter || t.baseWait || t.checksWait?.held) return 'elsewhere'
  if (t.status === 'queued' && t.afterTitle) return 'elsewhere'
  return null
}

/** the headings of Tasks › Now, in their order: whose turn first (Linear's grouped views, GitHub's review requests) */
export const NOW_GROUPS = ['Needs you', 'Waiting on an Assistant', 'Waiting on another task or project', 'Working', 'Paused', 'Up next', 'Done', 'Archived'] as const
export type NowGroup = (typeof NOW_GROUPS)[number]

/** Tasks › Now, grouped by whom each task waits on. Done newest first. fork Needs you 5/6: Needs you holds the tasks
 *  with an open action of yours (task.action, web/shared/attention.ts); alerting, as before, also puts a task whose
 *  agent's alert stands there (a snapshot without the projection). Tasks grouped by who's up: then a wait its
 *  Assistant settles, then one on another task, project or a Shepherdr fix (waitsOn), then what an agent works on */
export function nowGroups(tasks: Task[], alerting?: { has(id: string): boolean }): { name: NowGroup; tasks: Task[] }[] {
  const st = (t: Task): TaskState => { const s = taskGroup(t); return alerting?.has(t.id) && (s === 'working' || s === 'next') ? 'ask' : s }
  const by = (s: TaskState[]) => tasks.filter((t) => s.includes(st(t)))
  const newest = (a: Task, b: Task) => (b.doneAt ?? b.at ?? 0) - (a.doneAt ?? a.at ?? 0)
  // dmalis/shepherdr#756: stopped by the person: a group of its own, never Working's nor Needs you's
  const working = by(['working']).filter((t) => !paused(t) && !parked(t))
  const on: Record<NonNullable<ReturnType<typeof waitsOn>>, Task[]> = { assistant: [], elsewhere: [] }
  for (const t of [...working, ...by(['next'])]) { const w = waitsOn(t); if (w) on[w].push(t) }
  return [
    { name: 'Needs you' as const, tasks: by(['ask', 'ready']) },
    { name: 'Waiting on an Assistant' as const, tasks: on.assistant },
    { name: 'Waiting on another task or project' as const, tasks: on.elsewhere },
    { name: 'Working' as const, tasks: working.filter((t) => !waitsOn(t)) },
    { name: 'Paused' as const, tasks: by(['working']).filter((t) => paused(t) || parked(t)) },
    { name: 'Up next' as const, tasks: by(['next']).filter((t) => !waitsOn(t)) },
    { name: 'Done' as const, tasks: by(['done']).sort(newest) },
    { name: 'Archived' as const, tasks: by(['archived']).sort(newest) },
  ]
}

/** How many things in a space need the person: its open actions of yours, each once (web/shared/attention.ts): a card
 *  or prompt, a review, a hand-up, its own chat's agent asking. No space: everywhere. The same count decides the Tasks
 *  button's number, the list's and the app badge's. */
export function needsCount(snap: Snapshot, placeId?: string): number {
  return yours(snap, placeId && !isEverything(snap, placeId) ? placeId : undefined).length
}

/* ---------- schedules and artifacts ---------- */

export interface Schedule extends Automation {
  id: string
  place: string
}

/** every schedule, one-off and repeating alike, with its space */
export function schedulesOf(snap: Snapshot, placeId?: string): Schedule[] {
  const all = !placeId || isEverything(snap, placeId)
  const out: Schedule[] = []
  for (const [key, list] of Object.entries(snap.automations ?? {}))
    for (const a of list) {
      const place = a.place ?? key
      if (all || place === placeId) out.push({ ...a, id: a.id ?? `${key}|${a.name}`, place })
    }
  return out
}

/** a schedule row's second line: when it runs and when next, or why it is paused and since when (pauseLine), or its
 *  provider's stop (stopWords) */
export function scheduleLine(a: Automation, now = Date.now()): string {
  const p = pauseLine(a, now)
  if (p) return p.word + p.rest
  if (a.stop) return stopWords(a.stop, now)
  if (!a.on) return 'Paused'
  return a.when + (a.nextWords ? ` · next ${a.nextWords}` : '')
}

/** dmalis/shepherdr#1098: a paused schedule's row, as schedule_pause.cause says it: who paused it (word, amber when
 *  warn: its provider stopped it, or the space it was stopped with is open again), since when (rest), and what resumes
 *  it (resumes, a line of its own). null while it runs. */
export function pauseLine(a: Automation, now = Date.now()): { word: string; rest: string; resumes: string; warn?: true } | null {
  const p = a.pause
  if (!p) return null
  const since = p.at ? ` since ${dayClock(p.at, now)}` : ''
  switch (p.by) {
    case 'limit': {
      const stop = a.stop ? stopLine(a.stop, now) : { word: 'Stopped by its plan limit', rest: since }
      const resumes = p.still
        ? `Still blocked: the limit stopped ${p.still.title ?? 'another task'} again${p.still.at ? ` ${dayClock(p.still.at, now)}` : ''}. Resume, or it's rechecked`
        : p.reset
          ? p.reset > now ? `Resumes by itself after ${dayClock(p.reset, now)}, or Resume` : `Its limit reset ${dayClock(p.reset, now)}: resuming by itself, or Resume`
          : "No reset time was given: Resume when the limit is over"
      return { ...stop, resumes, warn: true }
    }
    case 'provider': {
      const stop = a.stop ? stopLine(a.stop, now) : { word: 'Stopped by its provider', rest: since }
      return { ...stop, resumes: 'Resume once its provider works again', warn: true }
    }
    case 'recovery':
      return { word: 'Held by the recovery hold', rest: '', resumes: 'Jobs on resumes it' }
    case 'triage':
      return p.triage === 'level'
        ? { word: 'Paused when Triage was switched off', rest: '', resumes: 'Switching Triage on resumes it' }
        : { word: 'Paused by Triage after a usage limit', rest: '', resumes: 'Resume runs it again' }
    case 'you':
      return { word: 'Paused by you', rest: since, resumes: 'Resume runs it again' }
    case 'agent':
      return { word: 'Paused by an agent', rest: since, resumes: 'Resume runs it again' }
    case 'space':
      // dmalis/shepherdr#1119: Archive or Remove's stop lifts by itself once the scheduler sees the space live
      if (p.hand) {
        return p.spaceOpen
          ? { word: 'Stopped with its space by hand', rest: `${since}, but the space is open`, resumes: 'Resume checks the space and runs it again; its Assistant can do it too', warn: true }
          : { word: 'Stopped with its space by hand', rest: since, resumes: 'Unarchive its space to run it again' }
      }
      return p.spaceOpen
        ? { word: 'Stopped with its space', rest: `${since}, but the space is open`, resumes: 'Runs again by itself within minutes and catches up once on what it missed; Resume does it now', warn: true }
        : { word: 'Stopped with its space', rest: since, resumes: 'Unarchive its space to run it again; it catches up once on what it missed' }
    default:
      return { word: 'Paused', rest: ' · cause unknown', resumes: 'Resume runs it again' }
  }
}

/** dmalis/shepherdr#754: "Stopped by Claude Code's plan limit since today 14:02", where Resume and Run now are offered:
 *  it starts nothing on its own until the person resumes it. An older list's marker keeps its words as before: "Paused after the provider stopped a run". */
export function stopWords(stop: NonNullable<Automation['stop']>, now = Date.now()): string {
  const { word, rest } = stopLine(stop, now)
  return word + rest
}

/** stopWords in two parts, as checkLine's: the stop (word, said in amber on its row) and its time and kind (rest) */
export function stopLine(stop: NonNullable<Automation['stop']>, now = Date.now()): { word: string; rest: string } {
  if (!stop.agent && !stop.limit && !stop.why) return { word: 'Paused after the provider stopped a run', rest: '' }
  const kind = stop.limit ? '' : (stop.why ?? '').split(':')[0]!.trim().slice(0, 60)
  const rest = (stop.at ? ` since ${dayClock(stop.at, now)}` : '') + (kind ? ` (${kind})` : '')
  return { word: `Stopped by ${stop.agent ?? 'its agent'}'s ${stop.limit ? 'plan limit' : 'provider'}`, rest }
}

const CHECK_WORDS: Record<NonNullable<Automation['lastCheck']>['result'], string> = {
  nothing: 'Nothing to do', started: 'Run started', queued: 'Found work, waiting to start',
  'not-started': "Found work, couldn't start", refused: 'Found work, held back', failed: 'Check failed',
}

/** "today 9:00", "yesterday 23:10", "Friday 7:30", "21 Nov 7:30": as its menu's Last ran */
export function dayClock(at: number, now = Date.now()): string {
  const d = new Date(at), days = Math.round((new Date(now).setHours(0, 0, 0, 0) - new Date(at).setHours(0, 0, 0, 0)) / 86400000)
  const day = days === 0 ? 'today' : days === 1 ? 'yesterday' : days > 1 && days < 7 ? d.toLocaleDateString('en', { weekday: 'long' }) : `${d.getDate()} ${d.toLocaleDateString('en', { month: 'short' })}`
  return `${day} ${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`
}

/** dmalis/shepherdr#350: a schedule with a check, its row's line for it: when its latest check ended (lead) and how
 *  (word): "Last check today 9:00 · Nothing to do", else "No check recorded"; none without a check. warn: the check
 *  failed or its run couldn't start, said in amber as a failed check is (docs/design.md). text: the line in words. */
export function checkLine(a: Automation, now = Date.now()): { lead: string; word: string; text: string; warn?: true } | null {
  if (!a.checks) return null
  const c = a.lastCheck
  if (!c) return { lead: '', word: 'No check recorded', text: 'No check recorded' }
  const lead = `Last check ${dayClock(c.at, now)} · `, word = CHECK_WORDS[c.result] ?? 'Done'
  return { lead, word, text: lead + word, ...(c.result === 'failed' || c.result === 'not-started' ? { warn: true as const } : {}) }
}

/** the artifacts a view lists: things made to keep (a task's proof stays on its task), newest first */
export function artifactsIn(snap: Snapshot, placeId: string): Artifact[] {
  const all = isEverything(snap, placeId)
  // the main machine's ~ space: its home folder's too, which Everything keeps (as it keeps its tasks)
  const p = placeOf(snap, placeId)
  const home = !!p && p.machine === snap.host && isHomeSpace(snap, p) ? snap.everything : null
  return snap.artifacts.filter((a) => !a.proof && (all || a.place === placeId || (!!home && a.place === home))).sort((a, b) => b.at - a.at)
}
