// Open questions stay pinned until answered (dmalis/shepherdr#592). The questions that wait on the person, for one
// chat's question tray (web/plugins/chat/tray.tsx): the space's Assistant chat holds every one in its space, a task's
// chat those that hold the task. Read from the snapshot's own facts (the open actions of web/shared/attention.ts and the
// tasks' typed asks), never from the chat's messages, so more messages, older pages, another chat opened or a reload
// leave the rows as they are, and a question answered anywhere leaves every tray once its source says so.
//
// Four kinds, each the person's by the rules that already say so (attention.ts):
// - card: an agent's question card (a hook ask, a Codex question answered in its terminal, a queued question), the
//   Assistant's own or a task's. Permissions, trust and sign-in prompts and start screens are not questions here;
// - handup: a wait Shepherdr handed up (herdr-task alert --task), once however many tasks it holds;
// - typed: a worker's typed ask (herdr-task ask) once it is the person's: no Shepherdr runs in its space, or its Ask me
//   after time passed. A later wait holding the task's wait record meanwhile (a conflict, failing checks) hides it from
//   Needs you, never from here: the same rule, read from the ask's own times.
// - merge: an agent's merge request on a Ready task that waits for the person (dmalis/shepherdr#274, merge-ask.ts):
//   its card's Merge and Not now, until one is said or the task leaves Ready.
import { attentionOf, holds, inScope, noShepherdr, staleOf, type Action } from './attention.ts'
import type { MergeAsk } from './merge-ask.ts'
import type { HandUp, Need, Question, Snapshot, Task, TypedAsk } from './types.ts'

export type QuestionSnap = Pick<Snapshot, 'places' | 'tasks' | 'needs'> & Partial<Pick<Snapshot, 'alerts' | 'machines' | 'attention' | 'everything' | 'host' | 'screens' | 'triage' | 'last'>>

export interface OpenQuestion {
  /** stays while it is open: its action's id (need:…, wait:…), typed:<ask id> or merge:<request id> */
  id: string
  kind: 'card' | 'handup' | 'typed' | 'merge'
  /** the question, one line */
  what: string
  since: number
  place: string
  /** the tasks it holds, first the one that asked (none: the Assistant's own) */
  tasks: string[]
  /** a card's question and the chat its answer goes to */
  question?: Question
  chat?: string
  handUp?: HandUp
  typed?: TypedAsk
  mergeAsk?: MergeAsk
  /** its machine can't be read now: its last known row stays, saying so */
  stale?: string
}

/** a question card the tray takes: one the person answers with words or a pick (a plan to approve too). A permission
 *  or a merge is not a question; a CLI's own screen (trust, a menu, a start screen) and a sign-in stay as they are */
export function pinnable(q: Question | undefined): q is Question {
  if (!q || q.sent !== undefined || q.closed) return false
  return q.command === undefined && !q.trust && !q.login && !q.menu && !q.press && !q.evidence && !q.id.startsWith('menu:')
}

/** a card's question in one line: its title, its first part's, else what its agent last said (its need's words, or its
 *  task's latest report: a card read off a screen often has no title of its own) */
const cardWhat = (q: Question, n?: Need, said?: string) =>
  q.parts?.[0]?.title || q.title || (q.kind === 'Plan' || q.plan ? 'A plan to approve' : '') || n?.text || said?.replace(/\s+/g, ' ').trim() || 'A question for you'

/** is a typed ask the person's to answer now, read live: its task's wait handed it up or it is the task's wait the
 *  person owns (the wait's action), else, hidden under a later wait, by the same rule from its own times. The service
 *  keeps this for each ask at its machine's last read (service/typed-kept.ts) */
export function typedOwn(snap: QuestionSnap, t: Task, a: TypedAsk, actions: Action[], now: number): boolean {
  // its own wait record handed up (its hand-up row says it), or taken back (Shepherdr has the answer): not again here
  if (t.wait?.id === a.id && t.wait.up) return false
  const own = actions.find((x) => x.id === `wait:${a.id}`)
  if (own) return own.owner === 'you' && own.up !== 'asked'
  return now >= a.deadline || noShepherdr(snap, t.place)
}

/** typedOwn as the service read it, the one read that shows a row and keeps it while its machine is out of reach: its
 *  wait's action (Needs you, kept from the last read), else the ask's own stamp (service/typed-kept.ts, made again when
 *  its Ask me after passes). Never the page's clock, so a row shown is a row kept. Without the service (no attention
 *  sent with it) the live rule, and none newly theirs from a machine out of reach */
function typedTheirs(snap: QuestionSnap, t: Task, a: TypedAsk, actions: Action[], now: number): boolean {
  if (t.wait?.id === a.id && t.wait.up) return false
  const own = actions.find((x) => x.id === `wait:${a.id}`)
  if (own?.owner === 'you' && own.up !== 'asked') return true
  const stale = staleOf(snap, t.on)
  // out of reach, a projection of the old read hands every wait back to Shepherdr: the stamp says what it was
  if (own && !stale) return false
  if (snap.attention || a.yours) return !!a.yours
  return !stale && typedOwn(snap, t, a, actions, now)
}

/** the hand-ups standing, read from the tasks' own wait records: one per question (its lead wait), holding every open
 *  task it was handed up on, the one that asked first. Not from Needs you's actions, which count a task once under
 *  whatever else of the person's holds it (an alert): that would drop the task from the question, or the question */
function handUps(snap: QuestionSnap): OpenQuestion[] {
  const by = new Map<string, OpenQuestion>()
  for (const t of snap.tasks ?? []) {
    const u = t.wait?.up
    if (!u || u.settled || t.archived || t.status !== 'need' || t.stopped?.by === 'you') continue
    const stale = staleOf(snap, t.on)
    const had = by.get(u.lead)
    if (had) {
      had.tasks = t.wait!.id === u.lead ? [t.id, ...had.tasks] : [...had.tasks, t.id]
      if (t.wait!.id === u.lead) Object.assign(had, { place: t.place, handUp: u, what: u.what, since: u.at })
      if (stale) had.stale ??= stale
      continue
    }
    by.set(u.lead, { id: `wait:${u.lead}`, kind: 'handup', what: u.what, since: u.at, place: t.place, tasks: [t.id], handUp: u, ...(stale ? { stale } : {}) })
  }
  return [...by.values()]
}

/** the open tasks one hand-up holds (its lead wait), as its tray rows read them: its card in a task takes them all back
 *  with the same answer, so the question leaves every tray at once */
export const handUpTasks = (snap: QuestionSnap, lead: string): string[] => handUps(snap).find((q) => q.handUp?.lead === lead)?.tasks ?? []

/** every open question in the snapshot, each once, oldest first */
export function allQuestions(snap: QuestionSnap, now = Date.now()): OpenQuestion[] {
  const actions = attentionOf(snap, now).actions
  const out: OpenQuestion[] = []
  for (const a of actions) {
    if (a.owner !== 'you') continue
    const stale = a.stale ? { stale: a.stale } : {}
    if ((a.kind === 'prompt' || a.kind === 'question') && pinnable(a.need?.question) && a.need) {
      const q = a.need.question!
      const said = a.task ? snap.tasks.find((t) => t.id === a.task)?.report?.msg : undefined
      out.push({ id: a.id, kind: 'card', what: cardWhat(q, a.need, said), since: a.since, place: a.place, tasks: a.task ? [a.task] : [], question: q, chat: a.need.chat, ...stale })
    }
  }
  out.push(...handUps(snap))
  for (const t of snap.tasks ?? []) {
    const ask = t.typedAsk
    if (!ask || t.archived || t.status === 'done' || !typedTheirs(snap, t, ask, actions, now)) continue
    const own = actions.find((x) => x.id === `wait:${ask.id}`)
    const stale = own?.stale ?? staleOf(snap, t.on)
    out.push({ id: `typed:${ask.id}`, kind: 'typed', what: ask.q, since: ask.first, place: t.place, tasks: [t.id], typed: ask, chat: t.agent?.chat ?? `${t.id}/worker`, ...(stale ? { stale } : {}) })
  }
  // #274: a merge an agent asked for stays here as on its card (the service sends it only while the task is Ready); the
  // row says the task's name under it, as every row does
  for (const t of snap.tasks ?? []) {
    const r = t.mergeAsk
    if (!r || t.archived || t.status !== 'ready') continue
    const stale = staleOf(snap, t.on)
    out.push({ id: `merge:${r.id}`, kind: 'merge', what: 'Merge it?', since: r.at ?? 0, place: t.place, tasks: [t.id], mergeAsk: r, ...(stale ? { stale } : {}) })
  }
  return out.sort((x, y) => x.since - y.since || (x.id < y.id ? -1 : x.id > y.id ? 1 : 0))
}

/** where a tray is: a space's Assistant chat, or a task's chat */
export type TrayScope = { place: string; task?: undefined } | { task: string; place?: undefined }

/** the open questions one tray shows: a task's those that hold it; a space's every one in it (one over several tasks
 *  once), the Assistant's own among them */
export function openQuestions(snap: QuestionSnap, scope: TrayScope, now = Date.now()): OpenQuestion[] {
  return allQuestions(snap, now).filter((q) => {
    if (scope.task !== undefined) return holds({ task: q.tasks[0], tasks: q.tasks }, scope.task)
    const one = { id: q.id, owner: 'you' as const, kind: 'wait' as const, what: q.what, since: q.since, place: q.place, card: null, ...(q.tasks.length ? { task: q.tasks[0], tasks: q.tasks } : {}) }
    return inScope(snap, one, scope.place)
  })
}

/** the space's own Shepherdr isn't running, for sure (stopped, or none started): its tray says so. A machine that can't
 *  be read says nothing of it (attention.ts noShepherdr) */
export const assistantDown = (snap: QuestionSnap, place: string) => noShepherdr(snap, place)
