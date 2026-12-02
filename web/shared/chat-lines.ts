// What a chat shows of a task (dmalis/shepherdr#898): one line, and only when something changed that matters to the
// developer: what changed and what, if anything, they must do. The full hand-in, its checks and its status live in the
// task in Tasks; a decision that is the developer's own also stays pinned (web/shared/open-questions.ts, kind
// "decision"). The pattern of Slack's app messages and Linear's and GitHub's notifications: one short line that links
// to the item, whose page holds the detail and the actions.
//
// The same lines in the space's Assistant chat and in the task's own chat. A status with nothing for the developer
// (checks running or failed back to its agent, its base branch, a merge going, a wait Shepherdr handles, a review
// round) makes no line at all. Whose a decision is comes from Needs you's one rule (attention.ts): a hand-in the
// Assistant lands (#882) is not the developer's, so it is no "Waits for you" line and no pin.
import { attentionOf } from './attention.ts'
import { afterMergeNote, offersAfterMerge } from './after-merge.ts'
import { redMergeHead } from './main-breaks.ts'
import { decisionWhat } from './open-questions.ts'
import type { Task } from './types.ts'
import { statusWord, tstate, withShepherdr } from './view.ts'

/** what the line is about: a decision of the developer's, how the task ended, a stop, a reviewer that waits for their
 *  word, an earlier merge queue entry to look at */
export type LineKind = 'decision' | 'done' | 'stopped' | 'reviewer' | 'queue'
/** the one tap a task's own chat offers on the line (its Assistant's chat only opens the task) */
export type LineAct = 'restart' | 'retry' | 'checked' | 'follow-up'

export interface ChatLine {
  /** stays while the line stands: <kind>:<task id> */
  key: string
  kind: LineKind
  task: string
  /** when it came up, so it stands among the messages there (none: at the chat's end) */
  at?: number
  /** what changed, in a few words: "Merged", "Stopped", "Waits for you" */
  what: string
  /** what the developer must do, or more of what happened: "Merge its changes into main?" */
  todo?: string
  act?: LineAct
}

/** the stock reason of a stop with none of its own */
const stopWhy = (t: Task) => t.stopped?.why || (t.stopped?.by === 'limit' ? 'it hit its plan’s limit' : 'its agent is no longer running')
const sentence = (s: string) => s.charAt(0).toUpperCase() + s.slice(1).replace(/[.\s]+$/, '')

/** stopped by an error or its plan's limit (a stop of the developer's own says nothing new) */
export const stoppedOnItsOwn = (t: Task) => tstate(t) === 'ask' && !!t.stopped && t.stopped.by !== 'you'

/** a reviewer that waits for the developer's word (dmalis/shepherdr#741) while its task works or waits */
export function reviewerWaits(t: Task): boolean {
  const s = tstate(t)
  return !!t.reviewerHeld?.length && (s === 'working' || s === 'ask')
}

/** the hand-ins that wait on the developer's own decision (Needs you's review actions that are theirs) */
export function decisionsOf(snap: Parameters<typeof attentionOf>[0], now = Date.now()): Set<string> {
  return new Set(attentionOf(snap, now).actions.filter((a) => a.kind === 'review' && a.owner === 'you' && a.task).map((a) => a.task!))
}

/** one task's lines now. theirs: its hand-in waits on the developer's own decision (decisionsOf) */
export function taskLines(t: Task, theirs: boolean): ChatLine[] {
  const s = tstate(t)
  const line = (kind: LineKind, at: number | undefined, what: string, todo?: string, act?: LineAct): ChatLine =>
    ({ key: `${kind}:${t.id}`, kind, task: t.id, ...(at !== undefined ? { at } : {}), what, ...(todo ? { todo } : {}), ...(act ? { act } : {}) })
  // archived: put away, nothing more to say
  if (t.archived) return []
  if (s === 'done') {
    // a schedule's run that had nothing to do, or only something to say, said it in its own words already
    if (t.quiet) return []
    // with no time it ended, it has no place among the messages: never piled up at the chat's end
    const at = t.doneAt ?? t.needsAtWas
    if (at === undefined) return []
    const [word, ...tail] = statusWord(t).word.split(' · ')
    const said = [...tail, t.redMerge ? redMergeHead(t.redMerge) : '', t.closedAlone && t.summary ? t.summary : '', afterMergeNote(t.afterMerge)].filter(Boolean).join(' · ')
    const offer = offersAfterMerge(t) && !t.afterMerge?.onMain && !t.afterMerge?.followUp
    return [line('done', at, word!, said, offer ? 'follow-up' : undefined)]
  }
  const out: ChatLine[] = []
  // its hand-in waits on the developer: what they decide, the question its pin answers
  if (theirs) {
    // the same words its pin asks (open-questions.ts decisionWhat), since when it was held or handed in
    const since = t.settings?.onHold ? t.settings.onHoldAt ?? t.needsAt : t.needsAt ?? t.needsAtWas
    out.push(line('decision', since, t.mergeFailed ? 'Merge failed' : 'Waits for you', decisionWhat(t)))
  }
  // stopped by an error or its plan's limit (a stop of the developer's own says nothing new): whose restart it is
  if (stoppedOnItsOwn(t))
    out.push(line('stopped', t.needsAt, 'Stopped', `${sentence(stopWhy(t))}. ${withShepherdr(t) ? 'Shepherdr handles it first.' : 'Restart it to carry on.'}`, 'restart'))
  // a reviewer that waits for the developer's word: Herdr never starts it again on its own
  if (reviewerWaits(t)) {
    const n = t.reviewerHeld!.length
    const can = t.reviewerHeld!.some((x) => x.agent)
    out.push(line('reviewer', t.needsAt ?? t.at, n === 1 ? 'A reviewer waits for your word' : `${n} reviewers wait for your word`,
      can ? 'Try it again, or answer its agent to go on without it.' : 'Answer its agent to go on without it.', can ? 'retry' : undefined))
  }
  // an earlier merge queue entry nobody can name (dmalis/shepherdr#576): only the developer can look on GitHub
  if (t.queueUnsure) out.push(line('queue', t.needsAt ?? t.at, 'An earlier merge queue entry may still be active', 'Look on GitHub, then say you checked.', 'checked'))
  return out
}
