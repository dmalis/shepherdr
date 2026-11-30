import type { Task } from './types.ts'
import { onBranch } from './view.ts'

/** What a Ready card asks, in plain words, and what its buttons do when pressed (dmalis/shepherdr#29): the decision
 *  first, then why it waits for the person (herdr-task's waits_why: its Merge setting and where that comes from), then
 *  the agent's own summary and proof below as evidence. Each button names its real effect. */
export interface ReadyWords {
  /** the decision, as a question */
  ask: string
  /** the main button: what pressing it does */
  go: string
  /** the main button while it runs */
  busy: string
  /** the other button: puts it off until later (a snooze, web/shared/snooze.ts) */
  later: string
  /** dmalis/shepherdr#673: its review didn't clear it (handed in unreviewed, or a must-fix still open): one more round */
  again?: string
}

/** dmalis/shepherdr#673: it puts the card off (a snooze): it leaves Needs you and comes back later, so not "keep it here" */
export const LATER = 'Not now'
/** dmalis/shepherdr#673: the button that asks for one more review round, the person's own (#617's path) */
export const REVIEW_AGAIN = 'Review again'
export const REVIEW_AGAIN_BUSY = 'Asking for a review…'

/** dmalis/shepherdr#673: a Ready card put off with Not now, said on the card itself ("back … tomorrow at 14:05") */
export const snoozedLine = (when: string) =>
  when === 'until you wake it' ? 'Put off until you wake it. Something new about it brings it back sooner.'
    : `Back under Needs you ${when}, or sooner if something new comes up.`
export const snoozedToast = (when: string) => (when === 'until you wake it' ? 'Put off until you wake it' : `Put off until ${when}`)

export function readyWords(t: Task): ReadyWords {
  const w = words(t)
  return t.reviewAgain && onBranch(t) && !t.nothingToMerge ? { ...w, again: REVIEW_AGAIN } : w
}

function words(t: Task): ReadyWords {
  if (t.nothingToMerge && t.leftFiles?.length) return { ask: "It committed nothing, but left new files it didn't commit. Close it and delete them?", go: 'Close, delete its files', busy: 'Closing…', later: LATER }
  if (t.nothingToMerge) return { ask: "This task changed nothing, so there's nothing to merge. Close it?", go: 'Close, nothing changes', busy: 'Closing…', later: LATER }
  if (onBranch(t)) return { ask: t.base ? `Merge its changes into ${t.base}?` : 'Merge its changes?', go: t.base ? `Merge into ${t.base}` : 'Merge it', busy: 'Merging…', later: LATER }
  if (t.repo === 'folder') return { ask: 'Its changes are already in the folder. Mark it as done?', go: 'Mark as done', busy: 'Marking as done…', later: LATER }
  return { ask: 'It is finished. Mark it as done?', go: 'Mark as done', busy: 'Marking as done…', later: LATER }
}
