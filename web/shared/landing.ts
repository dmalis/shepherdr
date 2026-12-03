// dmalis/shepherdr#730 (slice 2 of The last mile): a handed-in task's two landing switches on Settings › Tasks, as
// shepherdr-task reads them (mods/tasks/bin/shepherdr_task/landing.py):
// - tasks.review_not_green: what lands once the review rounds are used and review isn't fully green (a must-fix left,
//   or the last fix not reviewed): "decides" (the default: the Assistant decides), "ask" (the person's card) or
//   "merge" (merged anyway; the person's own holds still hold);
// - tasks.ask_first_for: short phrases; a change a reviewer says touches one waits for the person's yes. Ban risk is
//   on the list, built in, unless Ban risk is off;
// - tasks.ban_risk (Ban risk): what a reviewer's ban-risk flag does: "ask" (the default: it waits for the person's
//   Accept) or "decides" (it goes to the Assistant as a landing decision, the reviewer's ban-risk line first; its
//   hold is still the person's), or "off" (dmalis/shepherdr#801: no ban-risk check at all).

import { acceptPair, type VisionPair } from './vision-changes.ts'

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
/** the row's small print: ban risk is on the list while Ban risk is Ask me, the Assistant's while it decides, gone while off */
export const askFirstHint = (ban: BanRisk) =>
  `Each reviewer says which of these a change touches, and those wait for your yes. ${ban === 'ask' ? 'Anything that could get an account banned always does.' : ban === 'decides' ? 'Ban risk is your Assistant’s, as Ban risk says.' : 'Ban risk is off.'} Separate them with commas.`

export const BAN_KEY = 'ban_risk'
export const BAN_LABEL = 'Ban risk'
export type BanRisk = 'ask' | 'decides' | 'off'
export const BAN_DEFAULT: BanRisk = 'decides'   // #603: Prototype's
/** what a brief kept before the Ban risk switch existed ran under (landing.BAN_OLD) */
export const BAN_OLD: BanRisk = 'ask'
/** the row's choices, in its order: value, then the words on the control */
export const BAN: [BanRisk, string][] = [['ask', 'Ask me'], ['decides', 'My Assistant decides'], ['off', 'Off']]
export const BAN_HINT: Record<BanRisk, string> = {
  ask: 'When a reviewer says a change could get an agent or provider account banned, it waits for your Accept.',
  decides: 'When a reviewer says a change could get an agent or provider account banned, your Assistant reads that line first and merges it, files a follow-up or puts it on hold for you. It holds a change that touches an agent’s sign-in, tokens, config files, screens or plan usage.',
  off: 'No ban-risk check: reviewers aren’t asked about it, and nothing waits for it. What you list above still waits for your Accept.',
}
/** a settings value as one of the choices, as landing.ban_of reads it; anything else: null */
export const banOf = (v: unknown): BanRisk | null => BAN.some(([x]) => x === v) ? v as BanRisk : null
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

/** dmalis/shepherdr#882, the one approval record: the commit and the branch a Ready card shows its merge for, as
 *  shepherdr-task keeps it (landing.card, written to the task as landing_card). The card's words name its branch, and
 *  every Accept (the card, the E shortcut, voice, the phone's alert) sends both back: shepherdr-task accepts nothing
 *  when they aren't the record's now, and the card shows the current one again. */
export type LandingCard = { head: string; into: string }
// a commit (SHA-1 or SHA-256), and a branch git allows (check-ref-format: any letters, no ASCII space, controls or
// ~^:?*[\; #923: a non-breaking space is a name git takes, so `\s` is never the test), never read as a flag
const SHA = /^[0-9a-f]{7,64}$/, BRANCH = /^(?!-)[^ \x00-\x1f\x7f~^:?*[\\]+$/u

/** a record as shepherdr-task keeps it, or null */
export const cardOf = (c: { head?: unknown; into?: unknown } | null | undefined): LandingCard | null =>
  typeof c?.head === 'string' && typeof c.into === 'string' && SHA.test(c.head) && BRANCH.test(c.into) ? { head: c.head, into: c.into } : null

/** shepherdr-task accept's flags for the record an Accept from the app sent (service/actions.ts): --card always, so one
 *  that names no whole record (an old tab or alert) accepts nothing while its pull request can merge. Layer 8 (#832):
 *  a red base's Accept (redMain, main-breaks.ts redAcceptAction) is its own kind, --red-main: shepherdr-task reads
 *  that commit, its branch and every other hold again before it records it */
export const cardArgs = (b: { commit?: unknown; into?: unknown; redMain?: unknown } | null | undefined): string[] =>
  ((c) => ['--card', ...(c ? ['--commit', c.head, '--into', c.into] : []),
    ...(typeof b?.redMain === 'string' && SHA.test(b.redMain) ? ['--red-main', b.redMain] : [])])(cardOf({ head: b?.commit, into: b?.into }))

/** what every Accept sends: the record its card shows, and a vision hold's pair (vision-changes.ts acceptPair) */
export const acceptCard = (t: { card?: LandingCard; visionHeld?: VisionPair }) =>
  ({ ...(t.card ? { commit: t.card.head, into: t.card.into } : {}), ...acceptPair(t) })
