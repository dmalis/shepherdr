// A hand-up's answer (dmalis/shepherdr#731), as the service keeps it (service/hand-up-answer.ts) and every page shows
// it (web/plugins/alerts/hand-up.tsx): one per hand-up, the first pick that reached the service, the same for every task
// the question holds. A later, different pick is refused with what won.

/** what became of a hand-up's one answer: on its way, waiting its turn at Shepherdr, in, not sent (why), or unknown
 *  (a restart came between: it may or may not have gone) */
export type HandUpAnswerState = 'sending' | 'waiting' | 'went' | 'failed' | 'unknown'

/** a hand-up's answer, as the snapshot carries it (`handUpAnswers`) */
export interface HandUpAnswer {
  /** the hand-up's own id: its lead wait's (HandUp.lead), kept when the card is reworded */
  lead: string
  /** the question, as it was when the answer was picked */
  what: string
  /** the pick */
  choice: string
  /** every task the question held when it was picked: each gets this answer */
  tasks: string[]
  state: HandUpAnswerState
  /** a choice Herdr does itself on each task (HandUp.acts), not words to Shepherdr */
  does?: true
  /** failed: why, one line */
  error?: string
  /** when it was picked (ms) */
  at: number
}

/** what a choice says to Shepherdr: the question and the answer, so its chat reads on its own */
export const answerText = (what: string, choice: string) => `“${what}”: ${choice}`

/** the words a losing pick gets: it lost, and what won */
export const lostWords = (mine: string, won: string) => `“${mine}” wasn’t sent: “${won}” was picked first, for every task this question holds.`

/** Retry is offered while it isn't confirmed: not sent, or not known after a restart */
export const retryable = (a: Pick<HandUpAnswer, 'state'>) => a.state === 'failed' || a.state === 'unknown'

/** what became of it, in a line under the card's chips */
export function answerLine(a: Pick<HandUpAnswer, 'state' | 'choice' | 'error' | 'does'>): string {
  switch (a.state) {
    case 'sending': return `Sending “${a.choice}”…`
    case 'waiting': return `“${a.choice}” waits until Shepherdr can take it.`
    case 'went': return a.does ? `“${a.choice}” is done.` : `“${a.choice}” reached Shepherdr.`
    case 'failed': return `“${a.choice}” didn’t go through${a.error ? `: ${a.error}` : '.'}`
    case 'unknown': return a.does ? `Not confirmed that “${a.choice}” was done: Shepherdr restarted meanwhile.`
      : `Not confirmed that “${a.choice}” reached Shepherdr: Shepherdr restarted meanwhile.`
  }
}

/** the answer kept for this hand-up, if any */
export const answerOf = (snap: { handUpAnswers?: HandUpAnswer[] }, lead: string) => snap.handUpAnswers?.find((x) => x.lead === lead)
