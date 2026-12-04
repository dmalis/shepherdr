// Open questions stay pinned until answered (dmalis/shepherdr#592). The questions that wait on the person, for one
// chat's pinned bar (web/plugins/chat/bar.tsx, barItems below): the space's Assistant chat holds every one in its space, a task's
// chat those that hold the task. Read from the snapshot's own facts (the open actions of web/shared/attention.ts and the
// tasks' typed asks), never from the chat's messages, so more messages, older pages, another chat opened or a reload
// leave the rows as they are, and a question answered anywhere leaves every bar once its source says so.
//
// Four kinds, each the person's by the rules that already say so (attention.ts):
// - card: an agent's question card (a hook ask, a Codex question answered in its terminal, a queued question), the
//   Assistant's own or a task's. Permissions, trust and sign-in prompts and start screens are not questions here;
// - handup: a wait Shepherdr handed up (shepherdr-task alert --task), once however many tasks it holds;
// - typed: a worker's typed ask (shepherdr-task ask) once it is the person's: no Shepherdr runs in its space. Its Late
//   after passing never makes it theirs (#883): it is late, Shepherdr's still. A later wait holding the task's wait
//   record meanwhile (a conflict, failing checks) hides it from Needs you, never from here: the same rule;
// - decision (dmalis/shepherdr#898): a task's hand-in that waits on the developer's own decision (Ready for their
//   review, On hold for their Accept): the chat shows the task as one line (web/shared/chat-lines.ts), so its
//   question and choices are pinned here. A hand-in the Assistant lands (#882) is Shepherdr's, never a row;
// - command (layer 11c, #600): a command the guard held for the developer (Needs' source prompt, row 1): Copy command
//   or Leave it, pinned on its task's bar and its space's (an Assistant's in its space's alone), never a chat row.
import { alertWhat, attentionOf, byAge, holds, inScope, noShepherdr, staleOf, yours, type Action, type ActionKind, type Alert } from './attention.ts'
import type { HandUp, Need, Question, Snapshot, Task, TypedAsk } from './types.ts'
import { holdWords, readyWords } from './ready-words.ts'
import { redAccept } from './main-breaks.ts'

export type QuestionSnap = Pick<Snapshot, 'places' | 'tasks' | 'needs'> & Partial<Pick<Snapshot, 'alerts' | 'machines' | 'attention' | 'everything' | 'host' | 'screens' | 'triage' | 'last'>>

export interface OpenQuestion {
  /** stays while it is open: its action's id (need:…, wait:…), or typed:<ask id> */
  id: string
  kind: 'card' | 'handup' | 'typed' | 'decision' | 'command'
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
  /** a held command's alert: its command, session and folder (web/shared/held-command.ts) */
  alert?: Alert
  /** its machine can't be read now: its last known row stays, saying so */
  stale?: string
}

/** a question card the bar takes: one the person answers with words or a pick (a plan to approve too). A permission
 *  or a merge is not a question; a CLI's own screen (trust, a menu, a start screen) and a sign-in stay as they are */
export function pinnable(q: Question | undefined): q is Question {
  if (!q || q.sent !== undefined || q.closed) return false
  return q.command === undefined && !q.trust && !q.login && !q.menu && !q.press && !q.evidence && !q.id.startsWith('menu:')
}

/** a card's question in one line: its title, its first part's, else what its agent last said (its need's words, or its
 *  task's latest report: a card read off a screen often has no title of its own) */
const cardWhat = (q: Question, n?: Need, said?: string) =>
  q.parts?.[0]?.title || q.title || (q.kind === 'Plan' || q.plan ? 'A plan to approve' : '') || n?.text || said?.replace(/\s+/g, ' ').trim() || 'A question for you'

/** a hand-in's decision in one line: an On hold's heading, a red main's Accept (#934), else what its Accept does ("Merge its changes into main?") */
export const decisionWhat = (t: Task) => (t.settings?.onHold && holdWords(t)?.heading) || redAccept(t)?.words || readyWords(t).ask

/** is a typed ask the person's to answer now, read live: its wait's action (web/shared/attention.ts) is the person's,
 *  never handed up (its hand-up row says it). An ask no wait holds has its own action there, the person's only with
 *  no Shepherdr running (#883: one projection, so the bar, the counts, push and Glance agree; its deadline passing
 *  is never one). The service keeps this for each ask at its machine's last read (service/typed-kept.ts) */
export function typedOwn(snap: QuestionSnap, t: Task, a: TypedAsk, actions: Action[]): boolean {
  // its own wait record handed up (its hand-up row says it), or taken back (Shepherdr has the answer): not again here
  if (t.wait?.id === a.id && t.wait.up) return false
  const own = actions.find((x) => x.id === `wait:${a.id}`)
  return !!own && own.owner === 'you' && own.up !== 'asked'
}

/** typedOwn as the service read it, the one read that shows a row and keeps it while its machine is out of reach: its
 *  wait's action (Needs you, kept from the last read), else the ask's own stamp (service/typed-kept.ts). Never the
 *  page's clock, so a row shown is a row kept. Without the service (no attention
 *  sent with it) the live rule, and none newly theirs from a machine out of reach */
function typedTheirs(snap: QuestionSnap, t: Task, a: TypedAsk, actions: Action[]): boolean {
  if (t.wait?.id === a.id && t.wait.up) return false
  const own = actions.find((x) => x.id === `wait:${a.id}`)
  if (own?.owner === 'you' && own.up !== 'asked') return true
  const stale = staleOf(snap, t.on)
  // out of reach, a projection of the old read hands every wait back to Shepherdr: the stamp says what it was
  if (own && !stale) return false
  if (snap.attention || a.yours) return !!a.yours
  return !stale && typedOwn(snap, t, a, actions)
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

/** the open tasks one hand-up holds (its lead wait), as its bar's rows read them: its card in a task takes them all back
 *  with the same answer, so the question leaves every bar at once */
export const handUpTasks = (snap: QuestionSnap, lead: string): string[] => handUps(snap).find((q) => q.handUp?.lead === lead)?.tasks ?? []

/** every open question in the snapshot, each once, oldest first */
export function allQuestions(snap: QuestionSnap, now = Date.now()): OpenQuestion[] {
  const actions = attentionOf(snap, now).actions
  const out: OpenQuestion[] = []
  for (const a of actions) {
    if (a.owner !== 'you') continue
    const stale = a.stale ? { stale: a.stale } : {}
    // a hand-in that waits on the developer: its decision, in the words its card asks it (ready-words.ts)
    const t = a.kind === 'review' && a.task ? snap.tasks.find((x) => x.id === a.task) : undefined
    if (t) out.push({ id: a.id, kind: 'decision', what: decisionWhat(t), since: a.since, place: a.place, tasks: [t.id], chat: a.chat ?? `${t.id}/worker`, ...stale })
    // a command the guard held for the developer: theirs alone (its Needs row's source prompt)
    if (a.kind === 'alert' && a.alert?.prompt)
      out.push({ id: a.id, kind: 'command', what: alertWhat(a.alert), since: a.since, place: a.place, tasks: a.task ? [a.task] : [], alert: a.alert, ...(a.chat ? { chat: a.chat } : {}), ...stale })
    if ((a.kind === 'prompt' || a.kind === 'question') && pinnable(a.need?.question) && a.need) {
      const q = a.need.question!
      const said = a.task ? snap.tasks.find((t) => t.id === a.task)?.report?.msg : undefined
      out.push({ id: a.id, kind: 'card', what: cardWhat(q, a.need, said), since: a.since, place: a.place, tasks: a.task ? [a.task] : [], question: q, chat: a.need.chat, ...stale })
    }
  }
  out.push(...handUps(snap))
  for (const t of snap.tasks ?? []) {
    const ask = t.typedAsk
    if (!ask || t.archived || t.status === 'done' || !typedTheirs(snap, t, ask, actions)) continue
    const own = actions.find((x) => x.id === `wait:${ask.id}`)
    const stale = own?.stale ?? staleOf(snap, t.on)
    out.push({ id: `typed:${ask.id}`, kind: 'typed', what: ask.q, since: ask.first, place: t.place, tasks: [t.id], typed: ask, chat: t.agent?.chat ?? `${t.id}/worker`, ...(stale ? { stale } : {}) })
  }
  return out.sort((x, y) => x.since - y.since || (x.id < y.id ? -1 : x.id > y.id ? 1 : 0))
}

/** where a bar is: a space's Assistant chat, or a task's chat */
export type TrayScope = { place: string; task?: undefined } | { task: string; place?: undefined }

/** the open questions one bar shows: a task's those that hold it; a space's every one in it (one over several tasks
 *  once), the Assistant's own among them */
export function openQuestions(snap: QuestionSnap, scope: TrayScope, now = Date.now()): OpenQuestion[] {
  return allQuestions(snap, now).filter((q) => {
    if (scope.task !== undefined) return holds({ task: q.tasks[0], tasks: q.tasks }, scope.task)
    const one = { id: q.id, owner: 'you' as const, kind: 'wait' as const, what: q.what, since: q.since, place: q.place, card: null, ...(q.tasks.length ? { task: q.tasks[0], tasks: q.tasks } : {}) }
    return inScope(snap, one, scope.place)
  })
}

/** the space's own Shepherdr isn't running, for sure (stopped, or none started): its bar says so. A machine that can't
 *  be read says nothing of it (attention.ts noShepherdr) */
export const assistantDown = (snap: QuestionSnap, place: string) => noShepherdr(snap, place)

// ---- the pinned bar (docs/specs/ui-rebuild.md, slice 2) -----------------------------------------------------------
// A chat's pinned bar lists what its red counts count: every action of the person's in its scope (attention.ts
// `yours`, what needsCount counts), each once per task it holds, so the bar's number, the Tasks badge and Needs you
// are one number from one read. Each entry carries the open question above when this model has one for it, so
// it opens its own card and answers the way its card does; an entry with none (a step for your hands, a permission on
// an agent's screen, Shepherdr's own ask, a Triage card, an alert) opens where it waits, as a Needs you row does.

/** one entry of a chat's pinned bar */
export interface BarItem {
  /** stays while it is open, one per entry: its action's id, and the task it names when one question holds several */
  key: string
  action: Action
  /** the open question behind it, when this model has one: its card opens in the bar */
  q?: OpenQuestion
}

/** a typed ask's action is its wait's (wait:<id>), its open question typed:<id>: the one key both are found by */
const actionKey = (q: Pick<OpenQuestion, 'id'>) => (q.id.startsWith('typed:') ? `wait:${q.id.slice('typed:'.length)}` : q.id)

/** what holds an agent first (a prompt, a question, a wait, a held command, a step for your hands), then Shepherdr's
 *  own asks, then a hand-in waiting for your decision, then the rest (Triage, alerts): docs/design.md, What needs the
 *  person ("what blocks an agent comes before what waits for a review") */
const BLOCKS: Record<ActionKind, number> = { prompt: 0, question: 0, wait: 0, ask: 1, chat: 1, review: 2, alert: 3, triage: 3 }
export const blockerRank = (a: Pick<Action, 'kind' | 'alert'>): number => (a.alert?.prompt ? 0 : BLOCKS[a.kind])

/** the entries of one chat's pinned bar: a space's every action of yours in it (Everything: everyone's), a task's
 *  those that hold it; blockers first, then oldest first. Its length is the red count of that scope */
export function barItems(snap: QuestionSnap, scope: TrayScope, now = Date.now()): BarItem[] {
  const s = snap as unknown as Snapshot
  const entries = scope.task !== undefined ? yours(s, undefined, now).filter((a) => a.task === scope.task) : yours(s, scope.place, now)
  const all = allQuestions(snap, now)
  const qs = new Map(all.map((q) => [actionKey(q), q]))
  const items = entries.map((a): BarItem => {
    const q = qs.get(a.id)
    return { key: a.task && (a.tasks?.length ?? 0) > 1 ? `${a.id}|${a.task}` : a.id, action: a, ...(q ? { q } : {}) }
  })
  // a task's own bar also keeps a question over several tasks that Needs you counts under another of this task's
  // needs (its prompt): never lost from the task's page (VISION promise 6), though its red count is the prompt's alone
  if (scope.task !== undefined)
    for (const q of all)
      if (holds({ task: q.tasks[0], tasks: q.tasks }, scope.task) && !items.some((i) => i.q?.id === q.id))
        items.push({ key: q.id, q, action: { id: actionKey(q), owner: 'you', kind: q.kind === 'decision' ? 'review' : q.kind === 'command' ? 'alert' : 'wait', what: q.what, since: q.since, place: q.place, task: scope.task, card: null, ...(q.alert ? { alert: q.alert } : {}) } })
  return items
    .sort((x, y) => blockerRank(x.action) - blockerRank(y.action) || byAge(x.action, y.action))
}
