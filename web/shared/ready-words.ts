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
  /** what the main button does, as a fact for readers that aren't the card (dmalis/shepherdr#861): merges its branch,
   *  closes a task that changed nothing, or marks one done that worked in the folder itself */
  does: 'merge' | 'close' | 'done'
}

export const LATER = 'Not now, keep it here'

export function readyWords(t: Task): ReadyWords {
  if (t.nothingToMerge && t.leftFiles?.length) return { ask: "It committed nothing, but left new files it didn't commit. Close it and delete them?", go: 'Close, delete its files', busy: 'Closing…', later: LATER, does: 'close' }
  if (t.nothingToMerge) return { ask: "This task changed nothing, so there's nothing to merge. Close it?", go: 'Close, nothing changes', busy: 'Closing…', later: LATER, does: 'close' }
  // dmalis/shepherdr#882: the branch its approval record names (the one its Accept sends and lands in), else its base
  const into = t.card?.into || t.base
  if (onBranch(t)) return { ask: into ? `Merge its changes into ${into}?` : 'Merge its changes?', go: into ? `Merge into ${into}` : 'Merge it', busy: 'Merging…', later: LATER, does: 'merge' }
  if (t.repo === 'folder') return { ask: 'Its changes are already in the folder. Mark it as done?', go: 'Mark as done', busy: 'Marking as done…', later: LATER, does: 'done' }
  return { ask: 'It is finished. Mark it as done?', go: 'Mark as done', busy: 'Marking as done…', later: LATER, does: 'done' }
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

// what the why recommends: only its own "I recommend …" words, never a word it merely mentions ("the duplicate refund")
const RECOMMEND = /\b(?:recommend(?:s|ed|ation)?|suggest(?:s|ed|ion)?|propose(?:s|d)?)\b:?([^.;\n]*)/i
const NEGATED = /(?:\b(?:not|never|no longer)|n['’]t)\s+(?:\w+\s+)?$/i
const NAMES_CLOSE = /\bclos(?:e|es|ed|ing)\b|\bdrop(?:ped|ping)?\b|\babandon|\bnot needed\b|\bsuperseded\b|\b(?:a |as a )duplicate\b|\bduplicate of\b/i
const NAMES_REVIEW = /\breview|\bround\b/i

/** which choice a hold's why recommends, or null. Only its own "recommend …" (or "suggest", "propose") words count,
 *  and only when they recommend an action: "I don't recommend closing it" or "recommend against a review" is no
 *  recommendation. When they name both, the one they name first. Merge anyway is never recommended here: the why is
 *  the reason it isn't merged */
export function holdRecommends(why: string): HoldChoice | null {
  const m = RECOMMEND.exec(why)
  if (!m || NEGATED.test(why.slice(0, m.index))) return null
  const words = m[1]!
  if (/^\s*(?:not|against|no)\b/i.test(words)) return null
  const at = (re: RegExp) => { const x = re.exec(words); return x ? x.index : Infinity }
  const close = at(NAMES_CLOSE), review = at(NAMES_REVIEW)
  return close === Infinity && review === Infinity ? null : close < review ? 'close' : 'review'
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

/** Merge anyway's risk, said beside it: the why's own sentence about merging when it has one ("Merging both would add
 *  a second gift card field"), else what holds it (its first line). -> the line's end, after "as it is" */
export function holdRisk(why: string, first: string): string {
  const said = why.split(/\n|(?<=[.!?])\s+/).map((x) => x.trim()).find((x) => /\b(?:merging|merged|if (?:it )?merges?)\b/i.test(x) && !RECOMMEND.test(x))
  if (said) return `: ${said.replace(/[.\s]+$/, '').replace(/^([A-Z])(?=[a-z’'])/, (c) => c.toLowerCase())}.`
  return first ? `, though ${first}.` : ': what holds it stays unsettled.'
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
      line: `${base ? `Merges it into ${base}` : 'Merges it'} as it is${holdRisk(s.onHoldWhy || '', first)}` },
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
