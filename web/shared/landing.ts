// dmalis/shepherdr#730 (slice 2 of The last mile): a handed-in task's two landing switches on Settings › Tasks, as
// shepherdr-task reads them (mods/tasks/bin/shepherdr_task/landing.py):
// - tasks.review_not_green: what lands once the review rounds are used and review isn't fully green (a must-fix left,
//   or the last fix not reviewed): "decides" (the default: the Assistant decides), "ask" (the person's card) or
//   "merge" (merged anyway; the person's own holds still hold);
// - tasks.ask_first_for: short phrases; a change a reviewer says touches one waits for the person's yes. Ban risk is
//   always on the list, built in.

export const NOT_GREEN_KEY = 'review_not_green'
export type NotGreen = 'decides' | 'ask' | 'merge'
export const NOT_GREEN_DEFAULT: NotGreen = 'decides'
/** the row's choices, in its order: value, then the words on the control */
export const NOT_GREEN: [NotGreen, string][] = [['decides', 'Shepherdr decides'], ['ask', 'Ask me'], ['merge', 'Merge anyway']]
export const NOT_GREEN_HINT: Record<NotGreen, string> = {
  decides: 'Once all review rounds are used and a must-fix is left, or the last fix wasn’t reviewed, your Assistant merges it, merges it and files a follow-up, asks for one fix, or puts it on hold for you.',
  ask: 'Once all review rounds are used and a must-fix is left, or the last fix wasn’t reviewed, it waits for you, with Review again and Merge anyway.',
  merge: 'Once all review rounds are used, it merges as Merge says, and its pull request says what wasn’t green. Ask me first and your other holds still wait for you.',
}

export const ASK_FIRST_KEY = 'ask_first_for'
export const ASK_FIRST_HINT = 'Each reviewer says which of these a change touches, and those wait for your yes. Anything that could get an account banned always does. Separate them with commas.'
export const ITEM_MAX = 120
export const ITEMS_MAX = 12

export const notGreenOf = (v: unknown): NotGreen | null => NOT_GREEN.some(([x]) => x === v) ? v as NotGreen : null

/** a settings value as its list of phrases, as landing.items_of: a list, or one phrase per line or comma; trimmed,
 *  case-insensitively unique, at most ITEMS_MAX of at most ITEM_MAX characters */
export function itemsOf(v: unknown): string[] {
  const raw = typeof v === 'string' ? v.split(/[\n,]/) : Array.isArray(v) ? v : []
  const out: string[] = []
  for (const x of raw) {
    const s = typeof x === 'string' || typeof x === 'number' ? String(x).split(/\s+/).filter(Boolean).join(' ').slice(0, ITEM_MAX) : ''
    if (s && !out.some((y) => y.toLowerCase() === s.toLowerCase())) out.push(s)
  }
  return out.slice(0, ITEMS_MAX)
}

/** the list as its field shows it */
export const itemsWords = (items: string[]) => items.join(', ')
