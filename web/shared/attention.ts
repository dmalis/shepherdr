// Needs you, one list (dmalis/shepherdr, "Needs you 5/6: one list"; the design: docs/specs/needs-you.md). Needs you
// means the person has a next action. This is the one rule that says which actions are open, whose each one is and
// where it leads: the space's count, Everything's, the Tasks icon, Tasks › Needs you, the app badge, the glance feed and
// which alerts may reach a device all read what it says, so they always agree. Reading or muting changes none of it:
// they change only what is delivered and kept in the bell.
//
// Each open action has one id that stays while it lasts, one owner and one card:
// - you (red, the only ones that count and notify): a prompt on an agent's own screen (a question card, a permission,
//   trust or sign-in prompt, a secret, a step for your hands), a task Ready for your review, a hand-up (shepherdr-task
//   alert --task, while it stands), a space's own Shepherdr asking or stopped, a wait Shepherdr would handle in a
//   space where no Shepherdr is running, a task On hold for their Accept (#730, its review card) and a settings
//   request only they may confirm (#617, `override:<request>`);
// - Shepherdr (quiet, never counted, never notifies): a wait the space's Shepherdr handles first (a task went quiet
//   waiting for a reply, checks failed, a conflict, review rounds out, an error stop). It shows only on that task.
// A task stopped by the person (Paused), a working one and one waiting for its checks have no action at all.
// The source facts are the snapshot's own: no model, no guess (docs/develop.md Rules).
import type { DeliveryCheck, HandUp, Need, PersonAsk, Snapshot, Task, TriageCard, WaitsOn } from './types.ts'
import { urgentWaitsFirst } from './urgent.ts'
import { GROUP_OVER } from './card-group.ts'
import { asksYou, type CallAbout } from './plain-ask.ts'
// Needs owns whose call a chat ask is; it reads this file's actions in turn, so neither calls the other while loading
import { assistantsCall } from './needs.ts'
import { askKey, askingPlaces, asksShown } from './person-asks.ts'
import { askWords } from './overrides.ts'
import { NOT_RUNNING, stalledBy } from './needs-words.ts'
import { redAccept } from './main-breaks.ts'

export type Alert = NonNullable<Snapshot['alerts']>[number]

/** whose next action it is */
export type Owner = 'you' | 'shepherdr'

/** prompt: a card or wait of an agent's own; question: a question asked from a card while its chat carries on (its
 *  task stays Working; also a settings request, #617); review: Ready for your review
 *  (or On hold for your Accept, #730); alert: a hand-up; wait: a wait Shepherdr handles first (or, with
 *  no Shepherdr running, yours); chat: a space's own Shepherdr asking with no record of its own; triage: one of
 *  Triage's yes cards (fork #235); ask: a space's Assistant's own question card (shepherdr-task alert --ask,
 *  dmalis/shepherdr#756), which never holds its turn */
export type ActionKind = 'prompt' | 'question' | 'review' | 'alert' | 'wait' | 'chat' | 'triage' | 'ask'

export interface Action {
  /** stable while it lasts, and new for a new question: need:<chat>:<prompt id>, review:<task>:<since>,
   *  alert:<alert id>, wait:<wait id> (wait:<task>:<since> from a source that keeps no wait record), chat:<space>. Chats and tasks carry their machine, so the same task ref on
   *  two machines never merges */
  id: string
  owner: Owner
  kind: ActionKind
  /** what it is about, in a few words: the question, the task's reason */
  what: string
  /** since when it waits (ms): the list goes oldest first */
  since: number
  /** the space it counts in (a task's: the one that started it; its other spaces by the task's `also`) */
  place: string
  task?: string
  /** the chat its answer goes to */
  chat?: string
  /** the card a tap opens: its data-card as the app draws it (none: its task or chat) */
  card: string | null
  need?: Need
  alert?: Alert
  /** a wait's generation and when it is late if still open (ms: Late after, `tasks.ask_after`), as shepherdr-task keeps
   *  them (fork "Needs you 6a", web/shared/types.ts WaitRecord): a wait from a source that keeps none has neither */
  gen?: number
  deadline?: number
  /** a wait Shepherdr would handle that is yours, and why: no Shepherdr chat runs in its space; Shepherdr handed it up
   *  (shepherdr-task alert --task) (fork "Needs you 6b"). A deadline passing is never one (#883): see `late` */
  up?: 'no-shepherdr' | 'asked'
  /** #883: Shepherdr's own wait, still open past its deadline: a stall, never the person's. It stays Shepherdr's, quiet
   *  and uncounted; its task says "Waiting for Shepherdr since …" and the stall view lists it with its cause */
  late?: true
  /** #965: late, and its question sent once more with no answer, or not to be sent at all (no Shepherdr to reach, or
   *  held behind someone's unsent words in its message box): a stall, shown with its cause, still Shepherdr's and never
   *  counted. What its delivery check found (shepherdr_task/delivery_check.py) */
  stalled?: DeliveryCheck
  /** Statements never ask: a reply wait read from its worker's words that ask nothing (WaitRecord.statement). Nobody's:
   *  never Needs you, never Waiting on anyone, never late. 'working' while within its limit (its deadline, only so the
   *  service wakes when it passes); 'stalled' once its agent stayed idle past it: a stall that is nobody's turn */
  statement?: 'working' | 'stalled'
  /** fork "Needs you 6b": one question over several tasks: every task it holds (task is the first) */
  tasks?: string[]
  /** fork "Needs you 6b": the hand-up it is, its words and choices for its card */
  handUp?: HandUp
  /** fork #235: the Triage card it is */
  triage?: TriageCard
  /** fork #235: how many held drafts its one grouped card stands for (triageShown), and how many of them one Yes can
   *  post (the batch) */
  drafts?: number
  batch?: number
  /** fork "Shepherdr's asks in Needs you": a chat's ask read off its plain words (web/shared/plain-ask.ts): what is
   *  its question */
  plain?: true
  /** "Assistant keeps its own calls": a chat ask about a call its space's settings give its Assistant (a landing, a
   *  retry, a restart, an optional check: web/shared/needs.ts whoseCall): its own wait, quiet, never the developer's */
  ownCall?: CallAbout
  /** dmalis/shepherdr#756: the Assistant's own question it is */
  personAsk?: PersonAsk
  /** the name of the machine it is on while that machine can't be read: its last known row stays, saying so, and it
   *  sends no new alert until it is read again */
  stale?: string
  /** Tasks grouped by who's up: a wait of Shepherdr's whose step its Assistant said is another task's, another
   *  project's or a Shepherdr fix's, or that the developer parked on purpose (WaitRecord.on): quiet, never late */
  on?: Exclude<WaitsOn['whose'], 'developer'>
}

/** what a task's own row, header and status say: its lead action (its oldest of yours that isn't a queued question,
 *  else Shepherdr's wait) */
export type TaskAction = Pick<Action, 'id' | 'owner' | 'kind' | 'what' | 'since'> & Partial<Pick<Action, 'up' | 'late' | 'stalled' | 'stale' | 'on' | 'statement'>>

export interface Attention {
  /** when it was worked out (ms) */
  at: number
  /** every open action, oldest first (ties by id), each once; Shepherdr's own waits on urgent tasks ahead of the rest
   *  (inOrder) */
  actions: Action[]
}

/** an agent's own alert is a moment, as in the app (a toast, once): Needs you lists it this long, then lets it go;
 *  longer while its task still waits on you (#1561: a guard's approval code it is stuck on) */
export const ALERT_FRESH_MS = 15 * 60_000
/** a memory guard's alert is over once its machine's memory is back under this (shepherdr-task tick GUARD_BACK_UNDER) */
export const MEMORY_BACK_UNDER = 75

/** the space the Stable card shows in: the held run's task's, else the space whose folder the run held in */
export const stablePlace = (snap: Pick<Snapshot, 'places' | 'tasks' | 'stableCard'>) => {
  const c = snap.stableCard, t = c?.task ? snap.tasks.find((x) => x.id === c.task) : undefined
  return snap.places.find((p) => p.id === t?.place) ?? snap.places.find((p) => p.folder === c?.folder)
}

type AttentionSnap = Pick<Snapshot, 'places' | 'tasks' | 'needs'> & Partial<Pick<Snapshot, 'alerts' | 'machines' | 'attention' | 'everything' | 'host' | 'screens' | 'triage' | 'last' | 'personAsks' | 'config' | 'automations' | 'stableCard'>>

/** the task a chat belongs to (a task's chats are <task id>/<agent>) */
const taskOfChat = (snap: Pick<Snapshot, 'tasks'>, chat?: string) =>
  chat?.includes('/') ? snap.tasks.find((t) => t.id === chat.slice(0, chat.lastIndexOf('/'))) : undefined
/** the task an alert is about: its own (service/push.ts agentAlerts), else its chat's */
const taskOfAlert = (snap: Pick<Snapshot, 'tasks'>, a: Alert) => (a.task ? snap.tasks.find((t) => t.id === a.task) : undefined) ?? taskOfChat(snap, a.chat)

/**
 * Is an agent's alert still something that waits: what reaches the person (notify), from a terminal still running (a
 * finished helper's is over), of a task not done, fresh, and for a memory alert, its machine still short of memory (its
 * last read; none: by age alone).
 */
export function alertStands(a: Alert | undefined | null, snap: Pick<AttentionSnap, 'tasks' | 'machines'>, now: number): boolean {
  if (!a?.notify) return false
  // layer 11b: a command the guard held for the developer stands until they run it or leave it (its row's clear),
  // its agent ended or not
  if (a.prompt) return true
  if (a.ended) return false
  // fork "Needs you 6b": a hand-up of waits is said by the waits themselves (their record keeps it), never twice
  if (a.waits?.length) return false
  const at = Number(a.at) || 0
  const task = taskOfAlert(snap, a)
  if (task && (task.archived || task.status === 'done')) return false
  // past its 15 minutes, it stands while its task still waits on you, a wait that began while it was fresh
  const waits = !!task && task.status === 'need' && !(task.needsAt && task.needsAt - at > ALERT_FRESH_MS)
  if (!(now - at < ALERT_FRESH_MS) && !waits) return false
  if (a.memory) {
    const m = (snap.machines ?? []).find((x) => (a.machine ? x.machine === a.machine && !x.here : x.here))
    const mem = (m?.stats?.health as { memory?: unknown } | undefined)?.memory
    if (typeof mem === 'number' && mem <= MEMORY_BACK_UNDER) return false
  }
  return true
}

/** each task's standing alert, its newest (#1561): its words show on its row, in it and in a toast */
export function taskAlerts(snap: Pick<AttentionSnap, 'tasks' | 'alerts' | 'machines'>, now = Date.now()): Map<string, Alert> {
  const out = new Map<string, Alert>()
  for (const a of snap.alerts ?? []) {
    const t = taskOfAlert(snap, a)
    if (!t || !alertStands(a, snap, now)) continue
    const had = out.get(t.id)
    if (!had || (Number(a.at) || 0) > (Number(had.at) || 0)) out.set(t.id, a)
  }
  return out
}


/** an alert's own words, without the "<task> · " its toast title starts with */
export const alertWhat = (a: Pick<Alert, 'title' | 'what'>) => a.what || a.title

/** the card a need draws: its question's or secret's, or the hands card; 'attention' has none */
export function needCard(n: Need): string | null {
  if (n.hands) return n.task ? `hands:${n.task}` : null
  return n.question?.id ?? n.secret?.id ?? (n.id && n.id !== 'attention' ? n.id : null)
}

/** a need's id as an action: the chat it waits in and its prompt's id (the push alert's key, service/push.ts needKey) */
export const needId = (n: Pick<Need, 'chat' | 'id'>) => `need:${n.chat}:${n.id}`

/** a need's words, short: its question, the secret it asks for, else why it waits */
const needWhat = (n: Need) => n.question?.title || (n.secret ? `Asks for ${n.secret.name}` : '') || n.text || 'Waits for you'

/** a task's wait as words: why it stopped, its own last line, else what it waits for */
/** Statements never ask: a statement wait past its limit, its agent idle since: what stopped, in its own words */
export const statementStall = (words: string) => `Its agent stopped after saying “${words}”`

function waitWhat(t: Task, n?: Need): string {
  if (t.stopped) return t.stopped.why || (t.stopped.by === 'limit' ? "It hit its plan's limit" : 'Its agent stopped')
  return t.report?.msg || n?.text || 'Waits for a reply'
}

/** the name of a machine that can't be read now (off, or still connecting): not this one */
export function staleOf(snap: Pick<AttentionSnap, 'machines'>, machine: string | undefined): string | undefined {
  const m = machine ? (snap.machines ?? []).find((x) => x.machine === machine) : undefined
  return m && !m.here && m.status === 'off' ? m.name : undefined
}

/** no Shepherdr chat runs in this space for sure (stopped, or none started), read fresh from its machine. Not knowing
 *  (its machine out of reach, a space the snapshot doesn't list, one from before spaces said) keeps the wait Shepherdr's,
 *  quiet, as such waits were before this list. */
export function noShepherdr(snap: AttentionSnap, place: string): boolean {
  const at = place ? snap.places.find((x) => x.id === place) : undefined
  // layer 10d part 6 (Feedback 0cae0bc0ae): a space whose news another space's Assistant hears (this machine's own ~
  // space: Everything's) is that Assistant's to settle
  const p = at?.answeredBy ? snap.places.find((x) => x.id === at.answeredBy) : at
  if (!p || staleOf(snap, p.machine)) return false
  return p.shepherdr === 'stopped' || p.shepherdr === 'none'
}

/** Tasks grouped by who's up: whose step a wait's `on` names is the developer's own (a hand-up), else it stays the
 *  Assistant's, quiet */
const THEIRS: Record<WaitsOn['whose'], boolean> = { developer: true, task: false, project: false, shepherdr: false, parked: false }
/** parked by the developer: since when they parked it (its record's time), not when its wait began */
const PARKED_SINCE = { parked: true } as const

/** fork Needs you 6b: how long a wait whose record hasn't landed yet stays quiet (a tick writes it within seconds) */
export const PENDING_MAX_MS = 2 * 60_000

export const byAge = (a: Action, b: Action) => a.since - b.since || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)

/** the one list's order: oldest first (ties by id), with Shepherdr's own waits on urgent tasks ahead of every other
 *  action, so Shepherdr takes those first (dmalis/shepherdr#119, docs/specs/urgent-tasks.md slice 3). Ids, owners and
 *  deadlines are as they were, and the person's actions keep their order among themselves: their counts, cards, badge
 *  and phone feed read only theirs (yours), so nothing they see moves. */
export const inOrder = (actions: Action[], tasks: Pick<Task, 'id' | 'urgent'>[]) => urgentWaitsFirst([...actions].sort(byAge), tasks)

/**
 * Every open action, from the snapshot's facts, at `now` (alerts age by it). Pure: the service works it out once per
 * snapshot (service/attention.ts) and ships it as `snapshot.attention`; anything holding a snapshot without it (the
 * demo, a test) gets the same answer here.
 */
export function projectAttention(snap: AttentionSnap, now = Date.now()): Attention {
  // a snapshot read by another tool can lack a list: none there
  snap = { ...snap, places: snap.places ?? [], tasks: snap.tasks ?? [] }
  const tasks = new Map<string, Task>(snap.tasks.map((t) => [t.id, t]))
  const open = (t: Task | undefined): t is Task => !!t && !t.archived && t.status !== 'done'
  const out = new Map<string, Action>()
  const add = (a: Action) => { if (!out.has(a.id)) out.set(a.id, a) }
  const theirs = new Set<string>() // tasks with an action of the person's that holds them (not a queued question)
  const needs = [...(snap.needs ?? [])].sort((a, b) => a.at - b.at)
  const inferred = new Map<string, Need>()
  // a step only the person's hands can do, on a task's screen (its browser or desktop): its card is that step's
  const hands = new Map<string, string>()
  for (const t of snap.tasks) { const h = snap.screens?.[`task:${t.id}`]?.hands; if (h && !h.settled && open(t)) hands.set(t.id, h.what) }
  // the need the service makes of that step (service/next.ts enrich), else its agent's plain wait: the same one action,
  // its alert kept
  const handsNeed = new Map<string, Need>()
  for (const n of needs) if (n.hands && n.task && hands.has(n.task) && !handsNeed.has(n.task)) handsNeed.set(n.task, n)
  for (const n of needs) if (n.id === 'attention' && !n.assistantFirst && n.task && hands.has(n.task) && !handsNeed.has(n.task)) handsNeed.set(n.task, n)
  for (const [id, what] of hands) {
    const t = tasks.get(id)!
    const stale = staleOf(snap, t.on)
    const n = handsNeed.get(id)
    add({ id: `hands:${id}`, owner: 'you', kind: 'prompt', what, since: t.needsAt ?? t.at ?? 0, place: t.place, task: id, chat: t.agent?.chat ?? `${id}/worker`, card: `hands:${id}`, ...(n ? { need: n } : {}), ...(stale ? { stale } : {}) })
    theirs.add(id)
  }

  // a prompt on an agent's own screen, a secret, a step for your hands, a question asked from a card: the person's
  for (const n of needs) {
    const t = n.task ? tasks.get(n.task) : undefined
    // its task done or archived: over (one the snapshot doesn't list still waits, as its source says)
    if (t && !open(t)) continue
    if (n.assistantFirst) { if (t && !inferred.has(t.id)) inferred.set(t.id, n); continue }
    // its agent waiting with no card of its own, or the need made of the step, while its screen asks for the person's
    // hands: that one wait, once
    if ((n.id === 'attention' || n.hands) && t && hands.has(t.id)) continue
    const queued = !!n.question?.queued
    const place = t?.place ?? n.place
    add({ id: needId(n), owner: 'you', kind: queued ? 'question' : 'prompt', what: needWhat(n), since: n.at, place, ...(t ? { task: t.id } : {}), chat: n.chat,
      card: needCard(n), need: n, ...((s) => (s ? { stale: s } : {}))(staleOf(snap, t?.on ?? snap.places.find((p) => p.id === place)?.machine)) })
    if (t && !queued) theirs.add(t.id)
  }
  // a space's own Shepherdr asking, with no record of its own (its card read off its screen)
  const asking = new Set(needs.filter((n) => !n.task && !n.question?.queued).map((n) => n.chat))
  // dmalis/shepherdr#756: a space whose Assistant asked on its own card: that card says it (below), not its plain words
  const carded = askingPlaces(snap)
  for (const p of snap.places) {
    if (asking.has(p.chat)) continue
    // fork "Shepherdr's asks in Needs you": or it ended its turn asking in plain words, its question unanswered
    const plain = p.needs || carded.has(p.id) ? null : asksYou(p, snap.last)
    // "Assistant keeps its own calls": an ask about a call its space's settings give it (a landing, a retry, a restart,
    // an optional check) stays its own wait, quiet (Needs decides whose: web/shared/needs.ts whoseCall)
    const own = !p.needs && !!plain?.about && assistantsCall(snap, p.id, plain.about)
    if (p.needs || plain)
      add({ id: `chat:${p.id}`, owner: own ? 'shepherdr' : 'you', kind: 'chat', ...(own ? { ownCall: plain!.about! } : {}), what: plain?.what ?? 'Waits for you', since: plain?.at ?? 0, place: p.id, chat: p.chat, card: null, ...(plain ? { plain: true } : {}), ...((s) => (s ? { stale: s } : {}))(staleOf(snap, p.machine)) })
  }
  for (const t of snap.tasks) {
    if (!open(t)) continue
    const stale = staleOf(snap, t.on)
    // Ready for your review: its merge waits on your yes (one its Merge setting merges by itself shows Working)
    if (t.status === 'ready' && !t.accepting) {
      add({ id: `review:${t.id}:${t.needsAt ?? 0}`, owner: 'you', kind: 'review', what: 'Ready for review', since: t.needsAt ?? t.at ?? 0, place: t.place, task: t.id, chat: t.agent?.chat ?? `${t.id}/worker`, card: `review:${t.id}`, ...(stale ? { stale } : {}) })
      theirs.add(t.id)
    }
    // dmalis/shepherdr#756: what only the person can settle, each the person's at once
    // (its Assistant can't move it forward under the repo's settings), its card the one this action names:
    const chat = t.agent?.chat ?? `${t.id}/worker`
    // - On hold (#730): its Assistant held its landing (Working by its status): only Accept or close moves it on
    const hold = t.settings?.onHold
    if (hold && t.status !== 'ready' && t.status !== 'merging' && !t.accepting) {
      const since = t.settings?.onHoldAt ?? t.needsAt ?? t.at ?? 0
      add({ id: `review:${t.id}:${since}`, owner: 'you', kind: 'review', what: hold, since, place: t.place, task: t.id, chat, card: `review:${t.id}`, ...(stale ? { stale } : {}) })
      theirs.add(t.id)
    }
    // - #934: only its red base holds it and its own checks pass: the hold names the person's Accept, which lands it
    //   whatever Merge says (a new head is a new one)
    const red = redAccept(t)
    if (red) {
      add({ id: `review:${t.id}:${red.head}`, owner: 'you', kind: 'review', what: red.words, since: t.baseWait?.since ?? t.needsAt ?? t.at ?? 0, place: t.place, task: t.id, chat, card: `review:${t.id}`, ...(stale ? { stale } : {}) })
      theirs.add(t.id)
    }
    // - a change to its own settings an agent asked for (#617): only the person's yes applies it; its task works on
    for (const r of t.settings?.overrideAsks ?? [])
      add({ id: `override:${t.id}:${r.id}`, owner: 'you', kind: 'question', what: `Change ${askWords(r)}?`, since: r.at || t.at || 0, place: t.place, task: t.id, chat, card: `override:${r.id}`, ...(stale ? { stale } : {}) })
  }
  // a hand-up: an agent's own alert about a task, while it stands
  for (const [id, a] of taskAlerts(snap, now)) {
    const t = tasks.get(id)
    if (!open(t)) continue
    const stale = staleOf(snap, t.on)
    add({ id: `alert:${a.id}`, owner: 'you', kind: 'alert', what: alertWhat(a), since: Number(a.at) || 0, place: t.place, task: t.id, ...(a.chat ? { chat: a.chat } : {}), card: `alert:${a.id}`, alert: a, ...(stale ? { stale } : {}) })
    theirs.add(t.id)
  }
  // a command the guard held for the developer: each its own action until it is left (layer 11c, review round 1), not
  // only its task's newest alert, nor only while its task is open: its task's while open, else its space's (an
  // Assistant's held one is its space's alone)
  for (const a of snap.alerts ?? []) {
    if (!a.prompt || !alertStands(a, snap, now)) continue
    const t = taskOfAlert(snap, a)
    const place = t?.place ?? a.place
    if (!place) continue
    const live = !!t && open(t)
    const stale = live ? staleOf(snap, t!.on) : undefined
    add({ id: `alert:${a.id}`, owner: 'you', kind: 'alert', what: alertWhat(a), since: Number(a.at) || 0, place, ...(live ? { task: t!.id } : {}), ...(a.chat ? { chat: a.chat } : {}), card: `alert:${a.id}`, alert: a, ...(stale ? { stale } : {}) })
    if (live) theirs.add(t!.id)
  }
  // a task under Needs you by its status with nothing of the person's holding it. Paused (stopped by the person) is no
  // one's. A wait Shepherdr handles first (shepherdr-task says so: needs kinds attention, reply, stopped; or its agent
  // stopped on an error or a limit) is Shepherdr's; with no Shepherdr running in its space, it is the person's at once.
  // One that says nothing of whose it is stays the person's, as before this list: nothing that may need them is hidden.
  for (const t of snap.tasks) {
    // dmalis/shepherdr#756: except a wait already handed up to the person before their Stop: it stays where it was
    if (!open(t) || t.status !== 'need' || theirs.has(t.id) || (t.stopped?.by === 'you' && !(t.wait?.up && !t.wait.up.settled))) continue
    const n = inferred.get(t.id)
    // fork "Needs you 6a": the wait as shepherdr-task keeps it where it happens (its id, first seen and deadline: a new
    // question is a new one, a restart keeps them); a source that keeps none yet, keyed by the task's own facts
    const rec = t.wait
    // "One wait, one since": since its run of waits began, kept across retries and restarts (a new question's own first
    // still sets its deadline)
    const since = rec?.began ?? rec?.first ?? t.needsAt ?? n?.at ?? t.at ?? 0
    const stale = staleOf(snap, t.on)
    const shepherds = !!n || !!t.stopped
    // fork "Needs you 6b": it is the person's at once when Shepherdr handed it up (its record keeps the hand-up, until
    // taken back), or when no Shepherdr chat runs in its space. Its source keeps records and this one's hasn't landed
    // yet (at most a tick): quiet until it has, so the person is told once, under the id that lasts. A machine that
    // can't be read hands up nothing (its last read stands: service/attention.ts)
    // #883, the developer's words: "if something is waiting on Shepherdr decision, then it doesn't need me per se …
    // only when you can't handle it, then it needs me". Its deadline passing (Late after: fixed when it was first
    // confirmed; a reply, a held send or a busy Shepherdr never moves it) makes it late, a stall that stays
    // Shepherdr's, never the person's: Shepherdr hands it up itself when it can't settle it. Turned down: escalating on
    // the clock, which put Shepherdr's own decisions under Needs you, worded as Shepherdr's.
    const ask = rec?.up && !rec.up.settled ? rec.up : undefined
    // Stalls 4b (docs/specs/never-stalls.md, "What we build now", step 4): a worker's words that ask nothing (a
    // statement) wait on no one: its deadline never makes it late
    // dmalis/shepherdr#1121: a wait on a condition Shepherdr re-checks (WaitsOn.until) is late by that condition's own
    // deadline, answered or not, never by Late after: an install can take an hour
    const until = rec?.on?.until && !rec.on.until.cleared ? rec.on.until : undefined
    const timed = !!rec && !rec.up?.settled && !rec.statement || !!until
    const due = timed && now >= (until ? until.deadline : rec!.deadline)
    // a record that never lands (its scheduler stopped) holds it quiet a moment only: then it is late, as one whose
    // deadline passed (the service wakes for that moment too)
    // counted from when the service first saw it so (service/attention.ts stamps it), never from the task's own older
    // times: a wait seen a moment before its record lands is always quiet
    const landBy = !rec && t.waitPending ? (typeof t.waitPending === 'number' ? t.waitPending : now) + PENDING_MAX_MS : undefined
    const pending = landBy !== undefined && now < landBy
    // Tasks grouped by who's up: its Assistant said whose step it waits on now (shepherdr-task answer --waits-on): the
    // developer's is a hand-up, theirs; another task's, project's or a Shepherdr fix stays the Assistant's, quiet,
    // with whose it is on the action (`on`), so Tasks › Now groups it under Waiting on another task or project
    const on = rec?.on
    const up: Action['up'] = !shepherds || stale || pending ? undefined
      : (on && THEIRS[on.whose]) ? 'asked' : ask ? 'asked' : noShepherdr(snap, t.place) ? 'no-shepherdr' : undefined
    const late = !!shepherds && !up && !stale && !pending && (due || landBy !== undefined)
    // #965: stalled once its delivery check sent its question again and still no answer came, or found it can't go
    // (no Shepherdr to reach, someone's unsent words in its box): its cause is what the check found
    const chk = late && due ? rec?.check : undefined
    const stalled = stalledBy(chk)
    // one question over several tasks is one action (its lead wait's id), holding each of them
    const id = ask ? `wait:${ask.lead}` : rec ? `wait:${rec.id}` : `wait:${t.id}:${since}`
    const had = out.get(id)
    if (had) { had.tasks = [...(had.tasks ?? [had.task!]), t.id]; continue }
    // Statements never ask (watchremote's "Then I'll hand in", under Needs for over 1.5 h): a worker's words that ask
    // nothing wait on no one, with or without a Shepherdr in its space: its task reads Working, never Needs you, never
    // Waiting on anyone, never late. Past its limit (its Late after) with its agent still idle, it is a stall that is
    // nobody's turn ("its agent stopped after saying …", since its words), so it is never silent (VISION promise 1). Only
    // its Assistant's own word makes it a wait again: a hand-up standing (the person's) or whose step it is (`on`).
    // Turned down: making it the person's when no Shepherdr runs, which made a progress sentence a question.
    if (rec?.statement && !ask && !on && !t.stopped) {
      const said = now >= rec.deadline
      // since its words, not since an earlier wait of the same run ("One wait, one since"'s began): it stopped after them
      add({ id, owner: 'shepherdr', kind: 'wait', what: said ? statementStall(waitWhat(t, n)) : waitWhat(t, n), since: rec.first, place: t.place, task: t.id, chat: t.agent?.chat ?? `${t.id}/worker`,
        card: null, ...(n ? { need: n } : {}), gen: rec.gen, ...(said ? {} : { deadline: rec.deadline }), statement: said ? 'stalled' : 'working', ...(stale ? { stale } : {}) })
      continue
    }
    // with no Shepherdr running, the need says so first: nobody else will settle it (VISION promise 6). #883: its words
    // are the question it waits on (the hand-up's, else its typed ask's: a landing decision's), never only the worker's
    // own "Waiting for Shepherdr's decision", so a row never says one thing while counted as another
    // dmalis/shepherdr#1121: a condition says what Shepherdr's last check of it found, beside its words
    const what = (until && !ask ? [on?.what, until.seen].filter(Boolean).join(' · ') : '') || ask?.what || on?.what || (rec && t.typedAsk?.id === rec.id ? t.typedAsk.q : '') || waitWhat(t, n)
    const elsewhere = on && !THEIRS[on.whose] && !up ? on.whose as Exclude<WaitsOn['whose'], 'developer'> : undefined
    add({ id, owner: !shepherds || up ? 'you' : 'shepherdr', kind: 'wait', what: up === 'no-shepherdr' ? `${NOT_RUNNING} · ${what}` : what, since: until && elsewhere ? until.at : elsewhere && elsewhere in PARKED_SINCE ? on!.at : since, place: t.place, task: t.id, chat: t.agent?.chat ?? `${t.id}/worker`,
      card: ask ? `handup:${ask.lead}` : t.stopped ? `stopped:${t.id}` : null, ...(n ? { need: n } : {}), ...(elsewhere ? { on: elsewhere } : {}),
      ...(rec ? { gen: rec.gen, ...(timed ? { deadline: until ? until.deadline : rec.deadline } : {}) } : landBy !== undefined ? { deadline: landBy } : {}), ...(up ? { up } : {}), ...(late ? { late: true as const } : {}), ...(stalled ? { stalled } : {}), ...(ask ? { handUp: ask } : {}), ...(stale ? { stale } : {}) })
  }
  // #883: a typed ask no wait here holds (its worker at work again, or a later wait over it) is the person's only with
  // no Shepherdr running in its space, as a wait's: projected once here, so the tray, the counts, push and Glance agree
  for (const t of snap.tasks) {
    const a = t.typedAsk
    if (!a || !open(t) || out.has(`wait:${a.id}`) || (t.wait?.id === a.id && t.wait.up) || staleOf(snap, t.on) || !noShepherdr(snap, t.place)) continue
    add({ id: `wait:${a.id}`, owner: 'you', kind: 'wait', what: `${NOT_RUNNING} · ${a.q}`, since: a.first, place: t.place, task: t.id,
      chat: t.agent?.chat ?? `${t.id}/worker`, card: null, up: 'no-shepherdr' })
  }
  // fork #235: Triage's yes cards (a held draft to post, an outside issue to start), each the person's, in its repo's
  // space's chat (Everything's when that space isn't here); its hash in the id, so a changed text is a new question.
  // More drafts than TRIAGE_GROUP_OVER in one space are one action, as their one card (triageShown)
  const byPlace = new Map<string, TriageCard[]>()
  for (const c of snap.triage?.cards ?? []) {
    const place = triagePlace(snap, c)
    if (place && snap.places.some((x) => x.id === place)) byPlace.set(place, [...(byPlace.get(place) ?? []), c])
  }
  for (const [place, cards] of byPlace) {
    const p = snap.places.find((x) => x.id === place)!
    const { drafts, single } = triageShown(cards)
    const n = triageCount(drafts), batch = triageCount(drafts.filter((c) => c.kind === 'batch'))
    if (n)
      add({ id: `${TRIAGE_DRAFTS}:${p.id}`, owner: 'you', kind: 'triage', what: triageDraftsWords(n), since: Math.min(...drafts.map((c) => c.at)), place: p.id, chat: p.chat, card: TRIAGE_DRAFTS, drafts: n, ...(batch ? { batch } : {}) })
    for (const c of single) add({ id: `triage:${c.id}:${c.hash.slice(0, 12)}`, owner: 'you', kind: 'triage', what: triageAsk(c), since: c.at, place: p.id, chat: p.chat, card: `triage:${c.id}`, triage: c })
  }
  // dmalis/shepherdr#756: each open question a space's Assistant asked on its own card, the person's, in its chat
  for (const a of asksShown(snap)) {
    const p = snap.places.find((x) => x.id === a.place)!
    add({ id: askKey(a), owner: 'you', kind: 'ask', what: a.q, since: a.at, place: p.id, chat: p.chat, card: askKey(a), personAsk: a,
      ...((s) => (s ? { stale: s } : {}))(staleOf(snap, p.machine)) })
  }
  // dmalis/shepherdr#1185: the held Stable run's one card for the developer's yes (service/stable-card.ts), in the space of
  // the run that holds it: its card is stalls/stable-card.tsx's
  const sc = snap.stableCard, sp = sc && stablePlace(snap)
  if (sc && sp) add({ id: sc.id, owner: 'you', kind: 'ask', what: sc.what, since: sc.since, place: sp.id, chat: sp.chat, card: sc.id })
  return { at: now, actions: inOrder([...out.values()], snap.tasks) }
}

/** more held drafts than this in one space show as one card that opens their list, as GitHub and Slack group a run of
 *  notifications into one; start cards (an outside issue to fix) always stay single */
export const TRIAGE_GROUP_OVER = GROUP_OVER
/** the one card of a space's grouped drafts: its data-card (and its action's id, with the space after it) */
export const TRIAGE_DRAFTS = 'triage:drafts'
/** one space's Triage cards as they show: its drafts grouped (none: each single), the rest single, oldest first. The
 *  batch (the drafts one Yes can post) has no card of its own: it is always in the group, with the held drafts */
export function triageShown<C extends Pick<TriageCard, 'kind'>>(cards: C[]): { drafts: C[]; single: C[] } {
  const drafts = cards.filter((c) => c.kind === 'draft' || c.kind === 'batch')
  const group = drafts.some((c) => c.kind === 'batch') || drafts.length > TRIAGE_GROUP_OVER
  return group ? { drafts, single: cards.filter((c) => c.kind !== 'draft' && c.kind !== 'batch') } : { drafts: [], single: cards }
}
/** how many findings grouped cards stand for: a batch counts each draft it holds */
export const triageCount = (cards: Pick<TriageCard, 'kind' | 'items'>[]) => cards.reduce((n, c) => n + (c.kind === 'batch' ? c.items?.length ?? 0 : 1), 0)
export const triageDraftsWords = (n: number) => (n === 1 ? '1 finding waits to be posted to GitHub' : `${n} findings wait to be posted to GitHub`)

/** a Triage card's question, in a few words */
export const triageAsk = (c: TriageCard) => (c.kind === 'start' ? 'Start a fix for this?' : 'Post this to GitHub?')

/** the space a Triage card shows in: its repo's (where its schedule runs), else Everything */
export function triagePlace(snap: AttentionSnap, c: Pick<TriageCard, 'repo'>): string | undefined {
  const r = Object.values(snap.triage?.repos ?? {}).find((x) => x.repo && x.repo.toLowerCase() === c.repo.toLowerCase() && x.schedule?.space)
  const sp = r?.schedule?.space
  return (sp && snap.places.some((p) => p.id === sp) ? sp : undefined) ?? everythingId(snap)
}

/** Everything's id, as web/shared/view.ts everything() finds it: the root space, else the serving machine's home */
const everythingId = (snap: AttentionSnap) => (snap.places.find((p) => p.id === snap.everything) ?? snap.places.find((p) => p.home && p.machine === snap.host))?.id

/** the snapshot's own projection (the service's), else worked out here from the same facts */
export function attentionOf(snap: AttentionSnap, now?: number): Attention {
  return snap.attention ?? projectAttention(snap, now)
}

/** the open actions in a space (a task's by its space and the other spaces whose Tasks hold it; a chat's by its
 *  space), or everywhere (none, or Everything) */
export function inScope(snap: AttentionSnap, a: Action, placeId?: string): boolean {
  if (!placeId || everythingId(snap) === placeId) return true
  if (a.task) {
    // fork "Needs you 6b": one question over several tasks is in each of their spaces (and counts once in each)
    return (a.tasks ?? [a.task]).some((id) => { const t = snap.tasks.find((x) => x.id === id); return !!t && (t.place === placeId || !!t.also?.includes(placeId)) })
  }
  return a.place === placeId
}

/** the actions that are yours in a space (none: everywhere): what every red count counts, each once, oldest first.
 *  One question over several tasks (fork Needs you 6b) is one entry a task it holds (each its own row under Needs you,
 *  so the list is what the count says), still one action and one alert (service/push.ts reads the actions). */
export function yours(snap: AttentionSnap, placeId?: string, now?: number): Action[] {
  const out: Action[] = []
  for (const a of attentionOf(snap, now).actions) {
    if (a.owner !== 'you') continue
    // each held task's own entry: its own row, key and link; the need (its push and Glance key) stays the lead's alone
    for (const one of a.tasks?.length ? a.tasks.map((t): Action => (t === a.task ? a : { ...a, task: t, need: undefined })) : [a])
      if (inScope(snap, { ...one, tasks: undefined }, placeId)) out.push(one)
  }
  return out
}

/** does this action hold this task: its own, or one question over several tasks that includes it (fork Needs you 6b) */
export const holds = (a: Pick<Action, 'task' | 'tasks'>, task: string) => a.task === task || !!a.tasks?.includes(task)

/** a task's lead action (what its row and header say): its oldest of yours that holds it, else Shepherdr's wait */
export function leadOf(att: Attention, task: string): Action | undefined {
  const mine = att.actions.filter((a) => holds(a, task) && a.kind !== 'question')
  return mine.find((a) => a.owner === 'you') ?? mine[0]
}

/** the snapshot with its projection, and each task with its lead action (`task.action`): the service's snapshot as it
 *  is sent, and the demo's */
export function withAttention<S extends AttentionSnap>(snap: S, now = Date.now()): S & { attention: Attention } {
  return withActions(snap, projectAttention({ ...snap, attention: undefined }, now))
}

/** the snapshot with these actions, each task with its lead one (the service adds a machine's kept ones first) */
export function withActions<S extends AttentionSnap>(snap: S, attention: Attention): S & { attention: Attention } {
  const tasks = snap.tasks.map((t) => {
    const a = leadOf(attention, t.id)
    const { action: _old, ...rest } = t
    if (!a) return rest as Task
    const action: TaskAction = { id: a.id, owner: a.owner, kind: a.kind, what: a.what, since: a.since, ...(a.up ? { up: a.up } : {}), ...(a.late ? { late: a.late } : {}), ...(a.stalled ? { stalled: a.stalled } : {}), ...(a.stale ? { stale: a.stale } : {}), ...(a.on ? { on: a.on } : {}), ...(a.statement ? { statement: a.statement } : {}) }
    return { ...rest, action } as Task
  })
  return { ...snap, tasks, attention }
}
