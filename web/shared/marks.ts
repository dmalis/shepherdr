// Core rebuild layer 12 (docs/specs/layers/12-the-page.md): what the page draws of Delivery's record. The marks of a
// message and the one quiet line of a conversation, read from each recipient's mark as Delivery gives it, with what its
// sender sees of it (`seen`, the contract's seen(mark)): the page never works a delivery state out of its own.
//
// Interface:
//   ticksOf(message)            its mark: sending or waiting (a clock: not gone out yet), sent (one check), delivered
//                               (two: every recipient took it into its turn), not delivered (its own, with its cause) or
//                               withdrawn; each recipient's own; who waits
//   whyWaits(ticks, name)       one sentence: why it waits and for whom (11b), from the typed reason (11c)
//   markWords(ticks)            the mark said in words, for its label and screen readers
//   recipientWords(each, name)  one recipient's line in the list a tap opens
//   lineOf(conversation, name)  the developer's open card (drawn by its own card), the answered card kept pinned until
//                               its asker has the answer, or the conversation's one quiet line
// Fed by the service's read of the conversation store (service/conversations.ts, messagesOf), and the demo's ?case=marks.
import { AnswerOutcome, ConversationState, HeldCause, Kind, Mark as MarkState, Position, Seen } from './protocol-gen.ts'
import type { Mark } from './protocol-gen.ts'

/** one recipient's mark as the page gets it: Delivery's state, what its sender sees of it, since when, and why */
export interface PageMark {
  state: Mark
  seen: Seen
  since: number
  cause?: string
}
/** one message of Delivery's record as the page gets it (outbox.py's state(), its envelope's fields alongside) */
export interface PageMessage {
  id: string
  at: number
  kind: Kind
  from: string
  to: string[]
  re?: string
  body?: string
  payload?: Record<string, unknown>
  marks: Record<string, PageMark>
}
/** one conversation (messagesOf's shape): its messages in order, in the space whose chat shows it */
export interface PageConversation {
  id: string
  space: string
  state: ConversationState
  /** the task it is about, by its title */
  about?: string
  /** that task's id: its own chat and page show the conversation too */
  task?: string
  /** a hand-up's: every task whose question it covers (each of their chats shows it), its own first */
  tasks?: string[]
  messages: PageMessage[]
}

/** a message's mark: Delivery's own words for delivered, not delivered and withdrawn. Not yet confirmed is told apart
 *  by communication.md's "On screen" column (#837: one check once saved and sent): sending while only recorded,
 *  waiting while held with its cause (a clock: it hasn't gone out), sent once it went out (typed, or a try whose
 *  result was lost). `seen` decides first; the state only splits Not yet confirmed. */
export const SENT = 'sent'
export const SENDING = 'sending'
export const WAITING = 'waiting'
export type Tick = typeof SENT | typeof SENDING | typeof WAITING | Exclude<Seen, typeof Seen.NOT_YET_CONFIRMED>
/** one recipient's own mark; a message's is its least gone recipient's (TICKS' order) */
export function tickOf(e: Pick<Each, 'state' | 'seen'>): Tick {
  if (e.seen !== Seen.NOT_YET_CONFIRMED) return e.seen
  return e.state === MarkState.PENDING ? SENDING : e.state === MarkState.HELD ? WAITING : SENT
}
const TICKS: Tick[] = [SENDING, WAITING, SENT]
export interface Each {
  to: string
  state: Mark
  seen: Seen
  since: number
  cause?: string
}
export interface Ticks {
  tick: Tick
  /** needs a look: not delivered, or some have it and some not yet */
  amber: boolean
  /** every recipient's own mark, in the order the message named them */
  each: Each[]
  /** the recipients that haven't got it yet (withdrawn ones aside) */
  waiting: string[]
  /** the first not delivered one's cause */
  cause?: string
}

/** what each held or failed cause says on screen (communication.md, "The marks") */
const CAUSE: Record<HeldCause, string> = {
  [HeldCause.WORKING]: 'it is working',
  [HeldCause.PROMPT_OPEN]: 'its own prompt is open',
  [HeldCause.DEVELOPER_TYPING]: 'you are typing there',
  [HeldCause.STARTING]: 'it is starting',
  [HeldCause.UNREACHABLE]: 'its machine is unreachable',
  [HeldCause.NOT_FETCHED]: "its machine hasn't fetched it",
  [HeldCause.NO_AGENT]: 'no agent in that role',
  [HeldCause.NOT_SAFE]: 'not safe to type there',
  [HeldCause.TOO_OLD]: "that machine's Shepherdr is too old",
}
export const causeWords = (cause: string | undefined): string | undefined => (cause ? (CAUSE[cause as HeldCause] ?? cause) : undefined)

export function ticksOf(m: Pick<PageMessage, 'to' | 'marks'>): Ticks {
  const order = [...m.to.filter((t) => t in m.marks), ...Object.keys(m.marks).filter((t) => !m.to.includes(t))]
  const each: Each[] = order.map((to) => {
    const k = m.marks[to]!
    return { to, state: k.state, seen: k.seen, since: k.since, ...(k.cause ? { cause: k.cause } : {}) }
  })
  const live = each.filter((e) => e.seen !== Seen.WITHDRAWN)
  const waiting = live.filter((e) => e.seen !== Seen.DELIVERED).map((e) => e.to)
  const failed = live.find((e) => e.seen === Seen.NOT_DELIVERED)
  if (each.length && !live.length) return { tick: Seen.WITHDRAWN, amber: false, each, waiting }
  if (failed) return { tick: Seen.NOT_DELIVERED, amber: true, each, waiting, ...(failed.cause ? { cause: failed.cause } : {}) }
  if (!waiting.length && live.length) return { tick: Seen.DELIVERED, amber: false, each, waiting }
  const tick = TICKS[Math.min(...live.filter((e) => e.seen === Seen.NOT_YET_CONFIRMED).map((e) => TICKS.indexOf(tickOf(e))))]!
  const held = live.find((e) => e.state === MarkState.HELD && e.cause)
  return { tick, amber: waiting.length < live.length, each, waiting, ...(tick === WAITING && held ? { cause: held.cause } : {}) }
}

/** the recipients it waits for, each with its own reason when it has one */
function forWhom(t: Ticks, name: (a: string) => string): string {
  const by = new Map(t.each.map((e) => [e.to, e]))
  const one = t.waiting.length === 1
  return list(t.waiting.map((to) => {
    const why = by.get(to)?.seen === Seen.NOT_YET_CONFIRMED ? causeWords(by.get(to)?.cause) : undefined
    return why ? (one ? `${name(to)}, ${why}` : `${name(to)} (${why})`) : name(to)
  }))
}

/** 11b: one sentence, why it waits and for whom ("Waiting for Reviewer, it is working"); null once nothing waits on
 *  anyone or it couldn't be delivered (its own mark says why) */
export function whyWaits(t: Ticks, name: (address: string) => string): string | null {
  if (t.tick === Seen.DELIVERED || t.tick === Seen.WITHDRAWN || t.tick === Seen.NOT_DELIVERED || !t.waiting.length) return null
  return `Waiting for ${forWhom(t, name)}`
}

export function markWords(t: Ticks): string {
  if (t.tick === Seen.DELIVERED) return 'Delivered'
  if (t.tick === Seen.WITHDRAWN) return 'Withdrawn'
  if (t.tick === Seen.NOT_DELIVERED) return t.cause ? `Not delivered: ${causeWords(t.cause)}` : 'Not delivered'
  if (t.tick === SENDING) return 'Sending'
  if (t.tick === WAITING) return t.cause ? `Waiting: ${causeWords(t.cause)}` : 'Waiting'
  return 'Sent'
}

export function recipientWords(e: Each, name: (address: string) => string): string {
  const why = causeWords(e.cause)
  const said =
    e.seen === Seen.DELIVERED ? 'delivered'
    : e.seen === Seen.WITHDRAWN ? 'withdrawn'
    : e.seen === Seen.NOT_DELIVERED ? 'not delivered'
    : e.state === MarkState.PENDING ? 'sending'
    : e.state === MarkState.HELD ? 'waiting'
    : 'not yet confirmed'
  return `${name(e.to)}: ${said}${why && e.seen !== Seen.DELIVERED ? `, ${why}` : ''}`
}

const ASKS: Kind[] = [Kind.QUESTION, Kind.HAND_UP, Kind.LANDING, Kind.PROPOSAL, Kind.PROMPT]
const DEVELOPER = Position.DEVELOPER
type Rec = Record<string, unknown>
const str = (v: unknown) => (typeof v === 'string' ? v : '')
const firstLine = (s: string) => s.split('\n')[0]!.trim()
const list = (xs: string[]) => (xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} and ${xs.at(-1)}`)

/** an answer's words: the picked choice's label, the words, each part's, or "no answer needed" */
function picked(ask: PageMessage, answer: PageMessage): string {
  const p = (answer.payload ?? {}) as Rec
  if (p.outcome === AnswerOutcome.NO_ANSWER_NEEDED) return 'no answer needed'
  const q = (ask.payload ?? {}) as Rec
  const label = (options: unknown, id: unknown) => (Array.isArray(options) ? str((options as Rec[]).find((o) => o.id === id)?.label) : '') || str(id)
  if (Array.isArray(p.parts)) {
    const parts = Array.isArray(q.parts) ? (q.parts as Rec[]) : []
    return (p.parts as Rec[]).map((a) => (a.pick !== undefined ? label(parts.find((x) => x.id === a.part)?.options, a.pick) : str(a.words))).filter(Boolean).join('; ')
  }
  return p.pick !== undefined ? label(q.options, p.pick) : str(p.words)
}

/** the end of a line: how the message stands with its recipients */
function standing(t: Ticks, name: (a: string) => string, waitingWord: string): string {
  if (t.tick === Seen.DELIVERED) return 'delivered'
  if (t.tick === Seen.WITHDRAWN) return 'withdrawn'
  if (t.tick === Seen.NOT_DELIVERED) return t.cause ? `not delivered: ${causeWords(t.cause)}` : 'not delivered'
  if (t.amber) return `not yet with ${forWhom(t, name)}`
  if (t.tick === WAITING) return `waiting for ${forWhom(t, name)}`
  return t.tick === SENDING ? 'sending' : waitingWord
}

export type Shown =
  /** an open question to the developer: theirs to answer, on its own card (pinned); nothing more is drawn */
  | { show: 'card'; ask: PageMessage }
  /** the developer answered, and the asker hasn't got it yet: the card stays pinned where it was */
  | { show: 'pinned'; ask: PageMessage; answer: PageMessage; text: string; ticks: Ticks; amber: boolean; at: number }
  /** the conversation's one quiet line */
  | { show: 'line'; text: string; ticks: Ticks; amber: boolean; at: number }

export function lineOf(c: PageConversation, name: (address: string) => string): Shown {
  const first = c.messages[0]!
  const last = c.messages.at(-1)!
  const ask = c.messages.find((x) => ASKS.includes(x.kind))
  if (!ask) {
    const t = ticksOf(last)
    const what = firstLine(str((first.payload as Rec | undefined)?.title) || str(first.body))
    return { show: 'line', text: `${name(first.from)} to ${list(first.to.map(name))}: ${what} · ${standing(t, name, 'sent')}`, ticks: t, amber: t.amber, at: last.at }
  }
  const answer = c.messages.find((x) => x.kind === Kind.ANSWER && x.re === ask.id)
  const title = str((ask.payload as Rec | undefined)?.title) || firstLine(str(ask.body))
  const head = `${name(ask.from)} asked ${list(ask.to.map(name))}: ${title}`
  const mine = ask.to.includes(DEVELOPER)
  if (!answer) {
    if (c.state === ConversationState.OPEN && mine) return { show: 'card', ask }
    const t = ticksOf(ask)
    if (c.state === ConversationState.WITHDRAWN || c.state === ConversationState.SUPERSEDED)
      return { show: 'line', text: `${head} · ${c.state === ConversationState.WITHDRAWN ? 'withdrawn' : 'moved on'}`, ticks: t, amber: false, at: last.at }
    return { show: 'line', text: `${head} · ${standing(t, name, `waiting for ${list(ask.to.map(name))} · sent`)}`, ticks: t, amber: t.amber, at: last.at }
  }
  const t = ticksOf(answer)
  const pick = picked(ask, answer)
  if (answer.from === DEVELOPER) {
    if (t.tick === Seen.DELIVERED || t.tick === Seen.WITHDRAWN)
      return { show: 'line', text: `You answered ${c.about ?? name(ask.from)}: ${pick}`, ticks: t, amber: false, at: answer.at }
    return { show: 'pinned', ask, answer, text: `Answered: ${pick} · ${standing(t, name, `waiting for ${list(t.waiting.map(name))}`)}`, ticks: t, amber: t.amber, at: answer.at }
  }
  const said = (answer.payload as Rec | undefined)?.outcome === AnswerOutcome.NO_ANSWER_NEEDED ? pick : `answered: ${pick}`
  return { show: 'line', text: `${head} · ${said} · ${standing(t, name, 'sent')}`, ticks: t, amber: t.amber, at: answer.at }
}
