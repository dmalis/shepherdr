// The words of Needs you (docs/specs/needs-you.md's words table), in one place, so every view says the same thing
// and a change of words is a change of one line here. Which actions are whose is web/shared/attention.ts's rule; these
// are only its words. The app says Shepherdr, never Assistant (docs/develop.md).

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

/** #965: a late wait whose question went once more with no answer, or can't go at all: a stall, with its cause */
export const STALLED = 'Stalled'
export const stalledWords = (since: string, cause: string) => `${STALLED} · Shepherdr hasn't answered since ${since} · ${cause}`

/** #965: what its delivery check found, as the cause of the stall (shepherdr_task/delivery_check.py). at: a time's words */
export function stallCause(c: { found: 'no-assistant' | 'developer-typing' | 'typed' | 'not-typed'; since: number; resent?: number }, at: (ms: number) => string): string {
  if (c.found === 'developer-typing') return `unsent words in its message box since ${at(c.since)} hold its messages: send or clear them in its chat`
  if (c.found === 'no-assistant') return 'no Shepherdr could be reached for its space'
  const again = c.resent ? at(c.resent) : ''
  return c.found === 'typed' ? `it is idle: the question reached it and was sent again at ${again}` : `the question never reached it; sent again at ${again}`
}

/** a machine its last known row comes from, that can't be read now */
export const cantCheck = (machine: string) => `Can't check ${machine} right now`

/** a late tap on an action that closed: answered, or its task moved on by itself (fork Needs you 4/6: a space's own ask
 *  that went on by itself has no task: it no longer waits) */
export const CLOSED_WORDS = { answered: 'Answered', moved: 'Task moved on', over: 'No longer waiting' } as const
