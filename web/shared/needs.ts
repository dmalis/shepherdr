// Needs, step 1: the rule and the record, read-only (fork/specs/deep-modules.md, "Needs you: the design", "Built in
// this order" step 1; fork/specs/communication.md's build order, row 3's first part). The developer's words: "I need
// to see red dots whenever I'm needed and not before." One place decides what needs the developer: each need has one
// level and one owner, worked out here by one rule from one table (needs-rule.json), never by a reader.
//
// Read-only on purpose: nothing reads this yet. needsOf builds each need from today's state (projectAttention's
// actions, web/shared/attention.ts, plus the sources that go around it today), and web/shared/needs-compare.ts
// compares it with today's counts, naming each place the two differ. Readers move to it in step 2; the sources
// raise and clear their own needs in step 3 (`raise` and `clear` come then, with the ledger).
//
// Chosen: where the spec's table is silent on a case today's rule decides, the adapter keeps today's answer and says
// so (the "unclaimed" wait, an agent's own alert). Turned down: applying the table strictly there, which would change
// red counts in a step that must change none but its named fixes.
import RULE from './needs-rule.json'
import { attentionOf, holds, inScope, type Action } from './attention.ts'
import type { Snapshot, Task } from './types.ts'

/** where a need comes from: a closed list (deep-modules.md, "The record", `source`) */
export const SOURCES = ['prompt', 'hands', 'ask', 'wait', 'hand-up', 'review', 'hold', 'override', 'alert', 'triage', 'schedule', 'machine', 'chat', 'message', 'stall'] as const
export type Source = (typeof SOURCES)[number]

/** what a `hold` holds for: each its own need, so a vision hold and a proof hold on one head are two */
export const HOLDS = ['vision', 'ask-first', 'ban-risk', 'proof', 'merge-accept', 'on-hold', 'review-refused', 'review-skipped', 'review-without', 'review-not-green', 'base-moved', 'main-red', 'launch'] as const
export type Hold = (typeof HOLDS)[number]

/** why a need that would be the Assistant's is the person's (the rule's row 2): the Assistant handed it up (or asked
 *  the person itself); its Ask me after deadline passed; no Assistant runs in its space; or a task waits and no source
 *  says whose it is (kept from today: nothing that may need the person is hidden, attention.ts) */
export type Up = 'asked' | 'deadline' | 'no-shepherdr' | 'unclaimed'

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
  /** Who decides for its repo (tasks.decides) */
  decides?: 'you' | 'assistant'
  /** the Ban risk switch (tasks.ban_risk) and When review isn't fully green (tasks.review_not_green), as saved */
  banRisk?: 'ask' | 'decides' | 'off'
  reviewNotGreen?: 'ask' | 'decides' | 'merge'
}

export interface Ruled {
  /** the table's row that decided it */
  row: 1 | 2 | 3 | 4
  level: Level
  owner: Owner
}

type Row = Ruled['row']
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
  const sw = f.source === 'hold' && f.hold ? switches[f.hold] : undefined
  if (sw) {
    // a hold that follows a switch: read as saved; none saved reads as Ask me, so nothing that may need the person
    // is hidden
    const value = f.hold === 'ban-risk' ? f.banRisk ?? 'ask' : f.reviewNotGreen ?? 'ask'
    const to = sw[value]
    if (to === null || to === undefined) return null
    if (to === 1) return decided(1)
    if (to === 3) return f.decides === 'you' ? decided(3) : f.up && row2.up.includes(f.up) ? decided(2) : decided(4)
    return f.up && row2.up.includes(f.up) ? decided(2) : decided(4)
  }
  if (f.source === 'hold' ? !!f.hold && row1.holds.includes(f.hold) : row1.sources.includes(f.source)) return decided(1)
  if (f.up && row2.up.includes(f.up)) return decided(2)
  if (f.decision && f.decides === 'you') return decided(3)
  return decided(4)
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
  /** when Level 1 turns into Level 2 if nothing settled it (Ask me after) */
  deadline?: number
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
  hold: 'the task leaves the hold', override: 'the setting is set, or its task is done', alert: 'its alert ends',
  triage: 'the card is answered or its text changes', schedule: 'the schedule runs again', machine: 'the machine is back',
  chat: "the Assistant's prompt leaves its screen", message: 'the message is delivered', stall: 'the agent moves again',
}

/** the facts today's action gives the rule, or null when it is no need (a chat's ask read off its words) */
function factsOf(a: Action, t: Task | undefined): RuleFacts | null {
  switch (a.kind) {
    case 'prompt':
      return { source: a.id.startsWith('hands:') ? 'hands' : 'prompt' }
    case 'question':
      // a settings request only the person may confirm, else a question card asked while its chat carries on
      return { source: a.id.startsWith('override:') ? 'override' : 'prompt' }
    case 'review':
      // On hold for their Accept, held for a change to the vision file, else Ready waiting for their Accept
      return { source: 'hold', hold: t?.settings?.onHold && t.status !== 'ready' ? 'on-hold' : t?.visionHeld ? 'vision' : 'merge-accept' }
    case 'alert':
      // an agent's own alert about a task reaches the person at once (shepherdr-task alert): a hand-up, kept from today
      return { source: 'alert', up: 'asked' }
    case 'wait':
      return { source: a.handUp ? 'hand-up' : 'wait', ...(a.up ? { up: a.up } : a.owner === 'you' ? { up: 'unclaimed' as const } : {}) }
    case 'chat':
      // fix "words-raise-nothing" (Feedback d712b176f6): an ask read off an Assistant's plain words is no need; its
      // question card is (kind ask)
      return a.plain ? null : { source: 'chat' }
    case 'triage':
      // Triage holds a card only when its setting leaves the yes to the person
      return { source: 'triage', decision: true, decides: 'you' }
    case 'ask':
      // the Assistant's own question card: the Assistant handing it to the person
      return { source: 'ask', up: 'asked' }
  }
}

type NeedsSnap = Parameters<typeof attentionOf>[0]
const open = (t: Task) => !t.archived && t.status !== 'done'

/** the sources that go around today's rule, read from the task as it stands: each a quiet need of its own, so "what
 *  does this task wait for" has one answer (deep-modules.md, "Sources that bypass the rule") */
function bypassing(t: Task, stale: string | undefined): { facts: RuleFacts; need: Omit<NeedRecord, 'row' | 'level' | 'owner' | 'closes' | 'count'> }[] {
  const out: ReturnType<typeof bypassing> = []
  const chat = t.agent?.chat ?? `${t.id}/worker`
  const at = (n?: number) => n ?? t.needsAt ?? t.at ?? 0
  const st = stale ? { stale } : {}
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
  const tasks = new Map(snap.tasks.map((t) => [t.id, t]))
  const out: NeedRecord[] = []
  for (const a of attentionOf(snap, now).actions) {
    const t = a.task ? tasks.get(a.task) : undefined
    const facts = factsOf(a, t)
    const r = facts && rule(facts)
    if (!facts || !r) continue
    out.push({ id: a.id, source: facts.source, ...(facts.hold ? { hold: facts.hold } : {}), ...(facts.up ? { up: facts.up } : {}),
      ...(a.task ? { task: a.task } : {}), ...(a.tasks?.length ? { tasks: a.tasks } : {}), place: a.place, ...(a.chat ? { chat: a.chat } : {}),
      ...r, why: a.what, since: a.since, ...(a.deadline !== undefined && r.level === 1 ? { deadline: a.deadline } : {}),
      closes: CLOSES[facts.source], card: a.card, count: 1, ...(a.stale ? { stale: a.stale } : {}) })
  }
  for (const t of snap.tasks) {
    if (!open(t)) continue
    const stale = out.find((n) => n.task === t.id && n.stale)?.stale
    for (const { facts, need } of bypassing(t, stale)) {
      const r = rule(facts)
      if (r) out.push({ ...need, ...r, closes: need.hold ? CLOSES.hold : CLOSES[need.source], count: 1 })
    }
  }
  out.sort((a, b) => a.since - b.since || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
  return out.filter((n) => inScope(snap, n as unknown as Action, scope.place) && (!scope.task || holds(n, scope.task)))
}

/** the needs that are the person's (Level 2): what every red dot, count and alert reads */
export const needsYou = (snap: NeedsSnap, scope: Scope = {}, now = Date.now()) => needsOf(snap, scope, now).filter((n) => n.level === 2)

/** the tasks a need of the person's holds: each has a row under Needs you, whatever else leads it (Feedback
 *  9376c683d3) */
export function tasksNeedingYou(snap: NeedsSnap, scope: Scope = {}, now = Date.now()): Set<string> {
  return new Set(needsYou(snap, scope, now).flatMap((n) => n.tasks ?? (n.task ? [n.task] : [])))
}
