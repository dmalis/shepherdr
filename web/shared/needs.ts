// Needs, step 1: the rule and the record, read-only (docs/specs/deep-modules.md, "Needs you: the design", "Built in
// this order" step 1; docs/specs/communication.md's build order, row 3's first part). The developer's words: "I need
// to see red dots whenever I'm needed and not before." One place decides what needs the developer: each need has one
// level and one owner, worked out here by one rule from one table (needs-rule.json), never by a reader.
//
// Read-only on purpose. needsOf builds each need from today's state (projectAttention's actions,
// web/shared/attention.ts, plus the sources that go around it today), and web/shared/needs-compare.ts compares it
// with today's counts, naming each place the two differ. Readers move to it in step 2: the tray and voice
// first, through attentionNow, behind the switch `settlement` (layer 10c, part 2; the door is at the end of this
// file); the sources raise and clear their own needs in step 3 (`raise` and `clear` come then, with the ledger).
//
// Chosen: where the spec's table is silent on a case today's rule decides, the adapter keeps today's answer and says
// so (the "unclaimed" wait, an agent's own alert). Turned down: applying the table strictly there, which would change
// red counts in a step that must change none but its named fixes.
import RULE from './needs-rule.json'
import { assistantLands, mergeHold } from './applies.ts'
import { redAccept } from './main-breaks.ts'
import { attentionOf, holds, inScope, type Action, type Attention } from './attention.ts'
import { DECIDES_DEFAULT, type Decides } from './decides.ts'
import type { CallAbout } from './plain-ask.ts'
import { BAN_DEFAULT, NOT_GREEN_DEFAULT, type BanRisk, type NotGreen } from './landing.ts'
import { readyWords, type ReadyWords } from './ready-words.ts'
import type { Snapshot, Task } from './types.ts'
import { isEverything, schedulesOf, taskInSpace } from './view.ts'

/** where a need comes from: a closed list (deep-modules.md, "The record", `source`) */
export const SOURCES = ['prompt', 'hands', 'ask', 'wait', 'hand-up', 'review', 'hold', 'override', 'alert', 'triage', 'schedule', 'machine', 'chat', 'message', 'stall'] as const
export type Source = (typeof SOURCES)[number]

/** what a `hold` holds for: each its own need, so a vision hold and a proof hold on one head are two */
export const HOLDS = ['vision', 'ask-first', 'ban-risk', 'proof', 'merge-accept', 'on-hold', 'review-refused', 'review-skipped', 'review-without', 'review-not-green', 'base-moved', 'main-red', 'launch', 'queue-unsure'] as const
export type Hold = (typeof HOLDS)[number]

/** why a need that would be the Assistant's is the person's (the rule's row 2): the Assistant handed it up (or asked
 *  the person itself); no Assistant runs in its space; or a task waits and no source says whose it is (kept from
 *  today: nothing that may need the person is hidden, attention.ts). Its deadline passing is never one (#883): the
 *  wait is late, a stall that stays the Assistant's (`late`) */
export type Up = 'asked' | 'no-shepherdr' | 'unclaimed'

/** 1 With Shepherdr: quiet, the Assistant's. 2 Needs you: red, listed, one notification */
export type Level = 1 | 2
export type Owner = 'person' | 'assistant'

/** the facts the rule reads about one need */
export interface RuleFacts {
  source: Source
  hold?: Hold
  up?: Up
  /** a decision (a guidance ask is not one: it stays the Assistant's, who_decides.py) */
  decision?: boolean
  /** Who decides for its repo (tasks.decides), as saved; none: its default, the person (web/shared/decides.ts) */
  decides?: Decides
  /** the Ban risk switch (tasks.ban_risk) and When review isn't fully green (tasks.review_not_green), as saved; none:
   *  each switch's own default (web/shared/landing.ts) */
  banRisk?: BanRisk
  reviewNotGreen?: NotGreen
}

export interface Ruled {
  /** the table's row that decided it */
  row: 1 | 2 | 3 | 4
  level: Level
  owner: Owner
}

type Row = Ruled['row']
const personDecides = (f: RuleFacts) => (f.decides ?? DECIDES_DEFAULT) === 'person'
const ROWS: Record<Row, Omit<Ruled, 'row'>> = { 1: { level: 2, owner: 'person' }, 2: { level: 2, owner: 'person' }, 3: { level: 2, owner: 'person' }, 4: { level: 1, owner: 'assistant' } }
const decided = (row: Row): Ruled => ({ row, ...ROWS[row] })
const row1 = RULE.rows['1'] as { sources: string[]; holds: string[] }
const row2 = RULE.rows['2'] as { up: string[] }
const switches = RULE.switches as Record<string, Record<string, number | null | string>>

/**
 * The rule: one need's facts to its level and owner, by the table in needs-rule.json, first matching row wins. null:
 * its switch says no need is raised at all (Ban risk off; When review isn't fully green at Merge anyway).
 */
export function rule(f: RuleFacts): Ruled | null {
  const sw = f.source === 'hold' && f.hold ? switches[f.hold] : undefined, up = !!f.up && row2.up.includes(f.up)
  if (sw) {
    // a hold that follows a switch: read as saved, else as that switch's own default
    const to = sw[f.hold === 'ban-risk' ? f.banRisk ?? BAN_DEFAULT : f.reviewNotGreen ?? NOT_GREEN_DEFAULT]
    if (to === null || to === undefined) return null
    return decided(to === 1 ? 1 : up ? 2 : to === 3 && personDecides(f) ? 3 : 4)
  }
  const one = f.source === 'hold' ? !!f.hold && row1.holds.includes(f.hold) : row1.sources.includes(f.source)
  return decided(one ? 1 : up ? 2 : f.decision && personDecides(f) ? 3 : 4)
}

/** one open need (deep-modules.md, "The record"). `outcome` and `snoozed` come with the ledger and snooze (#674) */
export interface NeedRecord {
  /** the source's own key, stable for one round of one thing: today's action id where there is one (so the push
   *  ledger, phone tags and links stay valid) */
  id: string
  source: Source
  hold?: Hold
  up?: Up
  /** what it is about: its task (and every task one hand-up holds), its space, the chat its answer goes to */
  task?: string
  tasks?: string[]
  place: string
  chat?: string
  /** worked out by the rule, never written by a source */
  row: Row
  level: Level
  owner: Owner
  /** one line in the person's words */
  why: string
  since: number
  /** when a Level 1 wait is late if nothing settled it (Late after, `tasks.ask_after`): it stays Level 1 */
  deadline?: number
  /** #883: the Assistant's own wait past its deadline: a stall, shown on its task and in the stall view, never a
   *  Level 2 need. The Assistant hands it up itself (`up: asked`) when it can't settle it */
  late?: true
  /** the one fact that ends it, in words */
  closes: string
  /** what a tap opens: its data-card as the app draws it (none: its task or chat) */
  card: string | null
  /** how many times its source raised it while open: always 1 until sources raise (step 3) */
  count: number
  /** its machine's name while that machine can't be read: its last known record, marked stale */
  stale?: string
}

const CLOSES: Record<Source, string> = {
  prompt: 'the prompt leaves the screen', hands: 'the step is done', ask: 'the question is answered or withdrawn',
  wait: "the wait's generation moves on", 'hand-up': 'the Assistant takes it back or it is answered', review: 'the reviewer runs again or is waived',
  hold: 'the task leaves the hold', override: 'the setting is set or answered, or its task is done', alert: 'its alert ends',
  triage: 'the card is answered or its text changes', schedule: "the person's Resume clears its provider stop (a Run now starts one run and leaves the stop)", machine: 'the machine is back',
  chat: 'the Assistant runs again and waits on nothing', message: 'the message is delivered', stall: 'the agent moves again',
}

/** what ends each hold that has its own fact, else CLOSES.hold */
const HOLD_CLOSES: Partial<Record<Hold, string>> = {
  'queue-unsure': 'someone confirms the earlier entry was checked on GitHub (shepherdr-task queue-checked)',
}

/** the holds a Ready task (or one On hold) waits on the person's Accept for, each its own need, in its card's order.
 *  None named: Ready waiting for their Accept */
function holdsOf(t: Task | undefined): Hold[] {
  // #934: its red base's hold names the person's Accept: a merge held for it, and nothing else
  if (!t || redAccept(t)) return ['merge-accept']
  const h = t.settings?.holds
  const vision: Hold[] = t.visionHeld || h?.vision ? ['vision'] : [], proof: Hold[] = h?.proof ? ['proof'] : []
  // On hold: its Assistant held its landing (a ban-risk flag); the proof and vision holds landing.py keeps beside it
  // stay needs of their own (mods/tasks/bin/shepherdr_task/landing.py, "a ban-risk hold is On hold whatever else holds it")
  if (t.settings?.onHold && t.status !== 'ready') return ['on-hold', ...vision, ...proof]
  const out: Hold[] = [...vision, ...proof, ...(h?.risk ? ['ban-risk' as const] : [])]
  return out.length ? out : ['merge-accept']
}

/** proof's fixed words, as shepherdr_task/proof_hold.py WHY saves them in waitsWhy */
const PROOF_SAVED = 'Waits for you to merge it: Proof is on and it has none yet.'

/** one hold's own words. The saved reasons come first: the vision file's words (holds.vision), On hold's line, and
 *  the task's one saved reason (waitsWhy), which goes to the hold that wrote it: proof's fixed line is proof's; any
 *  other is the risk hold's when there is one (its reviewer's words, or a legacy hand-in without review), else a vision
 *  hold's with no words of its own, else the plain Accept's. A hold with no saved words takes the row's generic ones
 *  (web/shared/applies.ts mergeHold) */
function holdWhy(hold: Hold, t: Task | undefined, today: string, all: Hold[]): string {
  const red = t && redAccept(t)
  if (red) return red.words
  const h = t?.settings?.holds, saved = t?.waitsWhy
  const free = saved && saved !== PROOF_SAVED && saved !== h?.vision ? saved : undefined
  const owner: Hold | undefined = !free ? undefined : all.includes('ban-risk') ? 'ban-risk' : all.includes('vision') && !h?.vision ? 'vision' : all.includes('merge-accept') ? 'merge-accept' : undefined
  if (free && hold === owner) return free
  if (hold === 'vision') return h?.vision ?? 'Waits for your Accept: it changes the vision file'
  if (hold === 'proof') return saved === PROOF_SAVED ? saved : mergeHold({ holds: { proof: true } } as Parameters<typeof mergeHold>[0], t!)!
  // a risk hold with no saved words: never called a risky change, which a hand-in without review isn't
  if (hold === 'ban-risk') return 'Waits for you to merge it'
  return today
}

/** a hold's id: a vision hold is the pair it holds, head and base (a new head, or a new base, is a new need the person
 *  hasn't seen; deep-modules.md "The record"); every other Accept hold is its hand-in. Either way it stays when a
 *  sibling hold on the same head clears */
const holdId = (hold: Hold, a: Action, t: Task | undefined) =>
  `hold:${hold}:${a.task}:${hold === 'vision' && t?.visionHeld?.head ? `${t.visionHeld.head}..${t.visionHeld.base}` : (t && redAccept(t)?.head) || a.since}`

/** the facts today's action gives the rule, or null when it is no need (a chat's ask read off its words). A review
 *  action is read in needsOf, one record per hold */
function factsOf(a: Action & { kind: Exclude<Action['kind'], 'review'> }, t: Task | undefined): RuleFacts | null {
  switch (a.kind) {
    case 'prompt':
      // a space's Assistant stopped or blocked with no card (service/compat.ts makes it an 'attention' need of its
      // chat): no Assistant runs there to settle anything, so the person's (row 2), not one of their four
      if (!a.task && a.need?.id === 'attention') return { source: 'chat', up: 'no-shepherdr' }
      return { source: a.id.startsWith('hands:') ? 'hands' : 'prompt' }
    case 'question':
      // a settings request only the person may confirm, else a question card asked while its chat carries on
      return { source: a.id.startsWith('override:') ? 'override' : 'prompt' }
    case 'alert':
      // an agent's own alert about a task reaches the person at once (shepherdr-task alert): a hand-up, kept from today
      // layer 11b: a command the guard held for the developer is a prompt: row 1, theirs alone (may_settle)
      return a.alert?.prompt ? { source: 'prompt' } : { source: 'alert', up: 'asked' }
    case 'wait':
      // Statements never ask: words that ask nothing are no need of anyone's while its agent may still go on; idle past
      // its limit, a stall (the agent moves again), never a wait on the Assistant or the person
      if (a.statement) return a.statement === 'stalled' ? { source: 'stall' } : null
      return { source: a.handUp ? 'hand-up' : 'wait', ...(a.up ? { up: a.up } : a.owner === 'you' ? { up: 'unclaimed' as const } : {}) }
    case 'chat':
      // fix "words-raise-nothing" (Feedback d712b176f6): an ask read off an Assistant's plain words is no need; its
      // question card is (kind ask)
      // a space whose Assistant waits on its screen: as a stopped one, no Assistant runs there to settle it
      return a.plain ? null : { source: 'chat', up: 'no-shepherdr' }
    case 'triage':
      // Triage holds a card only when its setting leaves the yes to the person
      return { source: 'triage', decision: true, decides: 'person' }
    case 'ask':
      // #928: its request for a project setting only the developer changes: one of their four (row 1), theirs to settle
      if (a.personAsk?.setting) return { source: 'override' }
      // the Assistant's own question card: the Assistant handing it to the person
      return { source: 'ask', up: 'asked' }
  }
}

/** the Merge gate's facts for one hold of a task's landing: a merge held for its Assistant's landing decision is the
 *  Assistant's wait, not the developer's Accept (#883); every other hold is the gate's own */
const holdFacts = (hold: Hold, t: Task | undefined): RuleFacts =>
  hold === 'merge-accept' && assistantLands(t?.waitsWhy) ? { source: 'wait' } : { source: 'hold', hold, ...(hold === 'ban-risk' ? { up: 'asked' as const } : {}) }

type NeedsSnap = Parameters<typeof attentionOf>[0]
const open = (t: Task) => !t.archived && t.status !== 'done'

// ---- whose call a chat ask is ("Assistant keeps its own calls") ------------------------------------------------------
// An Assistant that ends its turn asking the developer in chat (web/shared/plain-ask.ts) can hand them a call its
// space's settings give the Assistant: Mark as done for a task its Merge lands, a retry, a restart, an optional check.
// Such an ask is the Assistant's own wait, quiet, never Needs you (attention.ts). Whose it is comes from the rule above
// and the Merge gate's own holds, never from a second rule:
// - a landing: the developer's only while a task of the space has a hold of the gate's that is theirs (holdsOf with
//   holdFacts, as its Ready card's needs); else its Merge lands it, or leaves the landing to its Assistant;
// - a restart while the recovery hold is on (a schedule held by it): the developer's (only their Jobs on lifts it);
// - a retry, a restart, an optional check: a decision, by the repo's Approvals (row 3 when Ask me, else row 4).
// A snapshot without settings (a test, an older service) leaves every ask the developer's, as before: nothing that may
// need them is hidden.

/** the Approvals the space's tasks get: its repo's, else the space's own, else Everywhere's; none without settings */
export function decidesFor(snap: Pick<Snapshot, 'config'>, place: string): Decides | undefined {
  const c = snap.config
  if (!c) return undefined
  return c.repos?.find((r) => r.spaces?.includes(place))?.decides ?? c.spaces?.[place]?.decides ?? c.all?.decides ?? DECIDES_DEFAULT
}

/** a task at its landing for the gate: Ready (its hand-in), besides one On hold or whose red base names the Accept */
const AT_LANDING: ReadonlySet<Task['status']> = new Set(['ready'])
/** a decision, by Approvals: the rule's row 3 or 4 */
const decision = (decides: Decides): Owner => rule({ source: 'chat', decision: true, decides })!.owner
const RECOVERY_HOLD: NonNullable<NonNullable<ReturnType<typeof schedulesOf>[number]['pause']>['by']> = 'recovery'
const CALLS: Record<CallAbout, (snap: NeedsSnap, place: string, decides: Decides) => Owner> = {
  landing: (snap, place) => ((snap.tasks ?? []).some((t) => open(t) && taskInSpace(t, place) && (AT_LANDING.has(t.status) || !!t.settings?.onHold || !!redAccept(t))
    && holdsOf(t).some((h) => rule(holdFacts(h, t))?.owner === 'person')) ? 'person' : 'assistant'),
  restart: (snap, _, decides) => (schedulesOf(snap as Snapshot).some((s) => s.pause?.by === RECOVERY_HOLD) ? 'person' : decision(decides)),
  retry: (_, __, decides) => decision(decides),
  'optional-check': (_, __, decides) => decision(decides),
}

/** whose call a chat ask about this is in this space: the Assistant's, or the developer's */
export function whoseCall(snap: NeedsSnap, place: string, about: CallAbout | undefined): Owner {
  const decides = about && decidesFor(snap, place)
  return about && decides ? CALLS[about](snap, place, decides) : 'person'
}

/** is a chat ask about this the space's Assistant's own call (whoseCall) */
export const assistantsCall = (snap: NeedsSnap, place: string, about: CallAbout | undefined) => whoseCall(snap, place, about) !== 'person'

/** the sources that go around today's rule, read from the task as it stands: each a quiet need of its own, so "what
 *  does this task wait for" has one answer (deep-modules.md, "Sources that bypass the rule") */
function bypassing(t: Task, stale: string | undefined): { facts: RuleFacts; need: Omit<NeedRecord, 'row' | 'level' | 'owner' | 'closes' | 'count'> }[] {
  const out: ReturnType<typeof bypassing> = []
  const chat = t.agent?.chat ?? `${t.id}/worker`
  const at = (n?: number) => n ?? t.needsAt ?? t.at ?? 0
  const st = stale ? { stale } : {}
  // an earlier merge-queue entry nobody has checked on GitHub yet (#576): quiet, the Assistant's
  if (t.queueUnsure)
    out.push({ facts: { source: 'hold', hold: 'queue-unsure' }, need: { id: `hold:queue-unsure:${t.id}`, source: 'hold', hold: 'queue-unsure', task: t.id, place: t.place, chat, why: 'An earlier merge queue entry may still be active', since: at(), card: null, ...st } })
  // its merge waits while its base branch is red (#760)
  if (t.baseWait)
    out.push({ facts: { source: 'hold', hold: 'main-red' }, need: { id: `hold:main-red:${t.id}:${at(t.baseWait.since)}`, source: 'hold', hold: 'main-red', task: t.id, place: t.place, chat, why: t.baseWait.line, since: at(t.baseWait.since), card: null, ...st } })
  // a reviewer that waits (refused, ended without findings, start never confirmed, can't run here; #741)
  for (const r of t.reviewerHeld ?? [])
    out.push({ facts: { source: 'review' }, need: { id: `review:${t.id}:${r.who}`, source: 'review', task: t.id, place: t.place, chat, why: r.why, since: at(), card: null, ...st } })
  return out
}

/** what to read: one space (with Everything, or none: everywhere) and, within it, one task */
export interface Scope { place?: string; task?: string }

/**
 * Every open need, each once, oldest first (ties by id), with its level and owner worked out by the rule. Read-only,
 * from the snapshot's own facts at `now`.
 */
export function needsOf(snap: NeedsSnap, scope: Scope = {}, now = Date.now()): NeedRecord[] {
  snap = { ...snap, places: snap.places ?? [], tasks: snap.tasks ?? [] }
  return withActionIds(snap, now).needs.filter((n) => inScope(snap, n as unknown as Action, scope.place) && (!scope.task || holds(n, scope.task)))
}

/** every open need, each with the id of today's action it came from (none: a source that goes around today's rule),
 *  unscoped: what needsOf and the readers' door (attentionNow) both read */
function withActionIds(snap: NeedsSnap, now: number): { needs: NeedRecord[]; from: Map<NeedRecord, string> } {
  const tasks = new Map(snap.tasks.map((t) => [t.id, t]))
  const out: NeedRecord[] = [], from = new Map<NeedRecord, string>()
  const push = (n: NeedRecord, action?: string) => { out.push(n); if (action) from.set(n, action) }
  for (const a of attentionOf(snap, now).actions) {
    const t = a.task ? tasks.get(a.task) : undefined
    if (a.kind === 'review') {
      // each hold its Accept waits on is a need of its own (deep-modules.md, "The record", id), with its own words and
      // an id that stays when another hold on the same head clears
      const all = holdsOf(t)
      for (const hold of all) {
        const facts = holdFacts(hold, t)
        const r = rule(facts)
        if (r) push({ id: facts.hold ? holdId(hold, a, t) : `landing:${a.task}:${a.since}`, source: facts.source, ...(facts.hold ? { hold } : {}), ...(facts.up ? { up: facts.up } : {}), ...(a.task ? { task: a.task } : {}),
          place: a.place, ...(a.chat ? { chat: a.chat } : {}), ...r, why: holdWhy(hold, t, a.what, all), since: a.since, closes: facts.hold ? CLOSES.hold : 'its Assistant decides its landing, or hands it up', card: a.card, count: 1, ...(a.stale ? { stale: a.stale } : {}) }, a.id)
      }
      continue
    }
    const facts = factsOf({ ...a, kind: a.kind }, t)
    const r = facts && rule(facts)
    if (!facts || !r) continue
    push({ id: a.id, source: facts.source, ...(facts.hold ? { hold: facts.hold } : {}), ...(facts.up ? { up: facts.up } : {}),
      ...(a.task ? { task: a.task } : {}), ...(a.tasks?.length ? { tasks: a.tasks } : {}), place: a.place, ...(a.chat ? { chat: a.chat } : {}),
      ...r, why: a.what, since: a.since, ...(a.deadline !== undefined && r.level === 1 ? { deadline: a.deadline } : {}), ...(a.late && r.level === 1 ? { late: true as const } : {}),
      closes: CLOSES[facts.source], card: a.card, count: 1, ...(a.stale ? { stale: a.stale } : {}) }, a.id)
  }
  for (const t of snap.tasks) {
    if (!open(t)) continue
    const stale = out.find((n) => n.task === t.id && n.stale)?.stale
    for (const { facts, need } of bypassing(t, stale)) {
      const r = rule(facts)
      if (r) out.push({ ...need, ...r, closes: (need.hold && HOLD_CLOSES[need.hold]) || (need.hold ? CLOSES.hold : CLOSES[need.source]), count: 1 })
    }
  }
  // a schedule its provider stopped (its plan's limit, a sign-out, a refusal; #754): it starts nothing until the
  // person's Resume. Quiet, as today (its Schedules row says it)
  for (const sc of schedulesOf(snap as Snapshot))
    if (sc.stop)
      out.push({ id: `schedule:${sc.id}:${sc.stop.at}`, source: 'schedule', place: sc.place, ...rule({ source: 'schedule' })!, why: sc.stop.why || 'Its provider stopped it', since: sc.stop.at, closes: CLOSES.schedule, card: null, count: 1 })
  out.sort((a, b) => a.since - b.since || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
  return { needs: out, from }
}

// ---- the readers' door (layer 10c, part 2: docs/specs/layers/10-authority-fan-out-and-wakeups.md) ----------------
// The tray (needs-you.ts: needsYou, waitsOnPerson; the glance feed reads it) and voice (service/voice-hear.ts)
// read today's actions through attentionNow. Switched on, each action's owner comes from
// Needs: the developer's ('you') exactly when a Level 2 need came from it, so these readers list only what the rule
// gives the developer (#965's merged rule: a wait on an Assistant, another task or a process is never theirs).
// Chosen: keep the readers on today's Action (its card, words, keys and links stay as the app draws them) and move
// only whose it is. Turned down: a second shape for the readers to draw from NeedRecord, which would change every
// key the push ledger, phone tags and links hang on in the same step.

/** the layer's switch (Settings › Plugins, off by default; mods/tasks/bin/shepherdr_task/authority.py SWITCH) */
export const SETTLEMENT = 'settlement'

/** the switch, as the service sent it: on only when its list of switched-off plugins (`off`) is there and leaves it
 *  out. No list (a test, an older service): off, today's path */
export const settlementOn = (snap: { off?: string[] }) => Array.isArray(snap.off) && !snap.off.includes(SETTLEMENT)

/** today's actions with each owner read from Needs: the person's when a Level 2 need came from it, else Shepherdr's.
 *  Read-only, whatever the switch says (the shadow, needs-compare.ts compareOwners, reads it with the switch off too) */
export function ownedByNeeds(snap: NeedsSnap, now = Date.now()): Attention {
  const att = attentionOf(snap, now)
  const { needs, from } = withActionIds({ ...snap, places: snap.places ?? [], tasks: snap.tasks ?? [] }, now)
  const mine = new Set(needs.filter((n) => n.level === 2 && from.has(n)).map((n) => from.get(n)!))
  return { ...att, actions: att.actions.map((a): Action => ((a.owner === 'you') === mine.has(a.id) ? a : { ...a, owner: mine.has(a.id) ? 'you' : 'shepherdr' })) }
}

/** The readers' one door: today's attention while the switch is off (the very same object), Needs' owners while on */
export const attentionNow = (snap: NeedsSnap & { off?: string[] }, now = Date.now()): Attention => (settlementOn(snap) ? ownedByNeeds(snap, now) : attentionOf(snap, now))

/** The person's Accept a task waits on, from its needs (dmalis/shepherdr#861): each need of the person's that opens
 *  its Ready card (attention.ts's Ready for review: a hold of its merge, the plain Accept, the vision file, Proof, Ban
 *  risk); with what pressing Accept does (ready-words.ts). null when nothing of the person's holds that card: a landing
 *  decision waits as a wait, whoever's it is, never as an Accept; a red base is a quiet hold; an Accept already pressed
 *  raises none; and On hold, which opens the same card, is its Assistant's hold of the landing, not a Ready card */
export function acceptOf(snap: NeedsSnap, task: string, now = Date.now()): { needs: NeedRecord[]; does: ReadyWords['does'] } | null {
  const t = (snap.tasks ?? []).find((x) => x.id === task), needs = t ? needsOf(snap, { task }, now).filter((n) => n.owner === 'person' && n.card === `review:${task}`) : []
  return t && needs.length && !needs.some((n) => n.hold === ('on-hold' satisfies Hold)) ? { needs, does: readyWords(t).does } : null
}

/** the needs that are the person's (Level 2): what every red dot, count and alert reads */
export const needsYou = (snap: NeedsSnap, scope: Scope = {}, now = Date.now()) => needsOf(snap, scope, now).filter((n) => n.level === 2)

/** the tasks a need of the person's holds: each has a row under Needs you, whatever else leads it (Feedback
 *  9376c683d3). In a space, only that space's tasks: one hand-up over tasks of two spaces lists each in its own */
export function tasksNeedingYou(snap: NeedsSnap, scope: Scope = {}, now = Date.now()): Set<string> {
  const tasks = new Map((snap.tasks ?? []).map((t) => [t.id, t]))
  const all = !scope.place || isEverything(snap as Snapshot, scope.place)
  return new Set(needsYou(snap, scope, now).flatMap((n) => n.tasks ?? (n.task ? [n.task] : []))
    .filter((id) => all || (tasks.has(id) && taskInSpace(tasks.get(id)!, scope.place!))))
}
