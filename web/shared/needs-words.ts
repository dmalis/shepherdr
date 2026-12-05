// The words of Needs you (docs/specs/needs-you.md's words table), in one place, so every view says the same thing
// and a change of words is a change of one line here. Which actions are whose is web/shared/attention.ts's rule; these
// are only its words. The app says Shepherdr, never Assistant (docs/develop.md).
import { HeldCause, Mark } from './protocol-gen.ts'

export const TIER_WORDS = {
  /** the person has a next action: red, the only tier that notifies */
  person: 'Needs you',
  /** a wait the space's Shepherdr chat handles first: quiet, never counted (dmalis/shepherdr#114) */
  shepherdr: 'With Shepherdr',
  /** an old news line whose owner is unknown (from before lines said whose wait it was) */
  unknown: 'Waiting',
} as const

export type Tier = keyof typeof TIER_WORDS

/** a tier's label for a wait: "<tier> · <what>" (none: the tier's word alone) */
export const tierLabel = (tier: Tier, what?: string) => (what ? `${TIER_WORDS[tier]} · ${what}` : TIER_WORDS[tier])

/** what has no owner: nothing waits on anyone */
export const NEUTRAL_WORDS = {
  working: 'Working',
  /** stopped by the person: the next message carries on */
  paused: 'Paused',
  checks: "Waiting for GitHub's checks",
  brief: 'Waiting for the brief',
} as const

/** #883: a wait of Shepherdr's that is the person's because no Shepherdr runs to settle it: its need says so first */
export const NOT_RUNNING = "Shepherdr isn't running"

/** #965 (the developer's words: "Waiting on shep or other task or process. And not me"): a task's wait Shepherdr
 *  settles, whom it waits on, as Linear's and GitHub's "waiting on" say it */
export const WAITING_ON = 'Waiting on Shepherdr'
/** since when: "Waiting on Shepherdr since 14:02" (#883: past its Late after it says this in amber) */
export const lateWords = (since: string) => `${WAITING_ON} since ${since}`

/** Tasks grouped by who's up: a wait its Assistant said is another task's, project's or a Shepherdr fix's (shepherdr-task
 *  answer --waits-on), whom it waits on as its row and status say it, before the wait's own words */
export const WAITS_ON_WORDS = {
  task: 'Waits on another task',
  project: 'Waits on another project',
  shepherdr: 'Waits for a Shepherdr fix',
  /** the developer parked it on purpose: Paused's group, with since when and what resumes it */
  parked: 'Parked by you',
} as const

/** #965: a late wait whose question went once more with no answer, or can't go at all: a stall, with its cause */
export const STALLED = 'Stalled'
export const stalledWords = (since: string, cause: string) => `${STALLED} · Shepherdr hasn't answered since ${since} · ${cause}`

/** #965: a space's chat while its Shepherdr's messages wait behind words typed into its message box and not sent (the
 *  developer's own "whats the status?", left there): what holds them and the one thing that frees them */
export const heldWords = (since: string) => ({
  title: `Held since ${since}`,
  body: "Unsent words in Shepherdr's message box hold its messages. Send or clear them in its terminal.",
})

/** #965: a late wait is stalled once its delivery check queued the question again (typed in or not), or found it can't
 *  go: no Shepherdr to reach, or unsent words in its box holding it. Checked and not sent again: only late */
export function stalledBy<C extends DeliveryFound>(c: C | undefined): C | undefined {
  return c && (c.resent || c.retry || c.found === 'no-assistant' || c.found === HeldCause.DEVELOPER_TYPING) ? c : undefined
}

type DeliveryFound = { found: 'no-assistant' | 'developer-typing' | 'typed' | 'not-typed'; since: number; retry?: number; resent?: number }

/** #965: what its delivery check found, as the cause of the stall (shepherdr_task/delivery_check.py). at: a time's words */
export function stallCause(c: DeliveryFound, at: (ms: number) => string): string {
  if (c.found === HeldCause.DEVELOPER_TYPING) return `unsent words in its message box since ${at(c.since)} hold its messages: send or clear them in its terminal`
  if (c.found === 'no-assistant') return 'no Shepherdr could be reached for its space'
  // sent again: typed in at (resent); not yet: being sent again since it was queued (retry)
  const again = c.resent ? `sent again at ${at(c.resent)}` : c.retry ? `sending it again since ${at(c.retry)}` : 'not sent again yet'
  return c.found === Mark.TYPED ? `it is idle: the question reached it and was ${again}` : `the question never reached it; ${again}`
}

/** a machine its last known row comes from, that can't be read now */
export const cantCheck = (machine: string) => `Can't check ${machine} right now`

/** a late tap on an action that closed: answered, or its task moved on by itself (fork Needs you 4/6: a space's own ask
 *  that went on by itself has no task: it no longer waits) */
export const CLOSED_WORDS = { answered: 'Answered', moved: 'Task moved on', over: 'No longer waiting' } as const
