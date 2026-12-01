import type { Task } from './types.ts'
import { onBranch } from './view.ts'

/** What a Ready card asks, in plain words, and what its buttons do when pressed (dmalis/shepherdr#29): the decision
 *  first, then why it waits for the person (shepherdr-task's waits_why: its Merge setting and where that comes from), then
 *  the agent's own summary and proof below as evidence. Each button names its real effect. */
export interface ReadyWords {
  /** the decision, as a question */
  ask: string
  /** the main button: what pressing it does */
  go: string
  /** the main button while it runs */
  busy: string
  /** the other button: it stays here until you answer */
  later: string
}

export const LATER = 'Not now, keep it here'

export function readyWords(t: Task): ReadyWords {
  if (t.nothingToMerge && t.leftFiles?.length) return { ask: "It committed nothing, but left new files it didn't commit. Close it and delete them?", go: 'Close, delete its files', busy: 'Closing…', later: LATER }
  if (t.nothingToMerge) return { ask: "This task changed nothing, so there's nothing to merge. Close it?", go: 'Close, nothing changes', busy: 'Closing…', later: LATER }
  if (onBranch(t)) return { ask: t.base ? `Merge its changes into ${t.base}?` : 'Merge its changes?', go: t.base ? `Merge into ${t.base}` : 'Merge it', busy: 'Merging…', later: LATER }
  if (t.repo === 'folder') return { ask: 'Its changes are already in the folder. Mark it as done?', go: 'Mark as done', busy: 'Marking as done…', later: LATER }
  return { ask: 'It is finished. Mark it as done?', go: 'Mark as done', busy: 'Marking as done…', later: LATER }
}

/** dmalis/shepherdr#730: an On hold task's card (its Assistant answered its landing with --land hold "<why>"): the hold
 *  first, as a blocked merge reads on GitHub and Linear (the reason, then the safe action, the override secondary).
 *  Its heading is the hold's first line, the rest under it; then its choices, each with what it changes, the one the
 *  why recommends first and primary. Merge anyway is never primary: the Assistant just said it isn't safe as it is. */
export type HoldChoice = 'review' | 'merge' | 'close'
export interface HoldWords {
  /** "On hold: <the first line of why>" */
  heading: string
  /** the rest of why, under the heading ('' when there is none) */
  rest: string
  /** the choices in the card's order: the recommended one first */
  choices: { id: HoldChoice; label: string; line: string; busy: string; primary: boolean; recommended: boolean }[]
}

// what the why recommends: its own "recommend …" words first, else what it names
const RECOMMEND = /\brecommend(?:s|ed|ation)?\b:?([^.;\n]*)/i
const NAMES_CLOSE = /\bclos(?:e|ing)\b|\bdrop(?:ped|ping)?\b|\babandon|\bno longer needed\b|\bnot needed\b|\bsuperseded\b|\bduplicate\b/i
const NAMES_REVIEW = /\breview|\bround\b|\bcheck(?:ed)? it\b/i

/** which choice a hold's why recommends, or null: its own "recommend …" words decide when it has some; else a why
 *  that names closing, or a review, asks for that. Merge anyway is never recommended here: the why is the reason it
 *  isn't merged */
export function holdRecommends(why: string): HoldChoice | null {
  const words = RECOMMEND.exec(why)?.[1] ?? why
  return NAMES_CLOSE.test(words) ? 'close' : NAMES_REVIEW.test(words) ? 'review' : null
}

/** the hold's why split for its card: its first line (a first sentence when the line runs on), and the rest */
export function holdLines(why: string): { first: string; rest: string } {
  const text = why.trim().replace(/^On hold:\s*/i, '')
  const nl = text.indexOf('\n')
  let first = nl < 0 ? text : text.slice(0, nl)
  let rest = nl < 0 ? '' : text.slice(nl + 1)
  // a long first line of several sentences: the first sentence leads, the others follow under it
  const stop = /[.!?]\s+(?=[A-Z])/.exec(first)
  if (stop && stop.index > 0) {
    rest = [first.slice(stop.index + 1).trim(), rest].filter(Boolean).join('\n')
    first = first.slice(0, stop.index + 1)
  }
  // after "On hold:" its first word reads on in lower case, as the row's line does ("On hold: its last fix …"),
  // unless it is a name or an acronym ("SHOP-23", "CI")
  first = first.trim().replace(/[.\s]+$/, '').replace(/^([A-Z])(?=[a-z’'])/, (c) => c.toLowerCase())
  return { first, rest: rest.trim() }
}

export function holdWords(t: Task): HoldWords | null {
  const s = t.settings
  if (!s?.onHold) return null
  const { first, rest } = holdLines(s.onHoldWhy || s.onHold)
  const rec = holdRecommends(s.onHoldWhy || s.onHold)
  const added = !!s.onHoldRound
  const base = t.base || s.base
  const all = {
    review: { id: 'review' as const, label: added ? 'Review round added' : 'One more review round', busy: 'Adding a round…',
      line: added ? 'Its worker has the last fix reviewed now, then hands it in again.' : 'Its worker has the last fix reviewed once more, then hands it in again.' },
    merge: { id: 'merge' as const, label: 'Merge anyway', busy: 'Merging…',
      line: `${base ? `Merges it into ${base}` : 'Merges it'} as it is: what holds it stays unsettled.` },
    close: { id: 'close' as const, label: 'Close it', busy: 'Closing…',
      line: t.pr ? 'Done, not merged: its branch and pull request stay as they are.' : 'Done, not merged: its branch stays as it is.' },
  }
  // the safe action leads when nothing is recommended (GitHub's blocked merge box): one more review round
  const lead: HoldChoice = rec ?? 'review'
  const order: HoldChoice[] = [lead, ...(['review', 'merge', 'close'] as const).filter((c) => c !== lead)]
  return {
    heading: `On hold: ${first || 'its Assistant couldn’t decide its landing'}`,
    rest,
    choices: order.map((id) => ({ ...all[id], recommended: id === rec, primary: id === lead && id !== 'merge' && !(id === 'review' && added) })),
  }
}
