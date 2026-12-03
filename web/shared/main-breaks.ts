// "When main breaks" (dmalis/shepherdr#730, slice 3a) on Settings › Tasks: while a task's base branch is red on GitHub
// ("hold", the default), no task merges into it but on the person's own Accept; "off" merges as before. Kept as tasks.main_breaks in the settings file,
// Everything's or a repo's; shepherdr-task enforces it at the merge itself (mods/tasks/bin/shepherdr_task/main_breaks.py).
// These are the page's and the service's words for it, and the same reading of the file.

export type MainBreaks = 'hold' | 'off'

export const MAIN_BREAKS_KEY = 'main_breaks'

export const MAIN_BREAKS_LABEL = 'When main breaks'

/** the row's choices, and their words */
export const MAIN_BREAKS: readonly (readonly [MainBreaks, string])[] = [['hold', 'Hold merges'], ['off', 'Off']]

export const MAIN_BREAKS_DEFAULT: MainBreaks = 'hold'

/** a settings value as one of the choices, as shepherdr-task reads it (main_breaks.value_of); anything else: null */
export function mainBreaksOf(v: unknown): MainBreaks | null {
  const s = typeof v === 'string' ? v.trim().toLowerCase() : ''
  return s === 'hold' || s === 'off' ? s : null
}

/** the small print under the row */
export const mainBreaksAbout = (v: MainBreaks) =>
  v === 'off'
    ? 'Tasks merge whatever state their base branch is in on GitHub.'
    : 'While a task’s base branch has a failed check, or none yet, on its newest commit, Shepherdr merges nothing into it without your own Accept and takes its tasks out of GitHub’s merge queue, where one can still land first. Waiting tasks merge by themselves once it’s green.'

/** dmalis/shepherdr#934: what the hold offers the person while only its red base holds a task whose own checks pass:
 *  their Accept of `head`, the commit it would land, which passes the hold (main_breaks.hold: base_wait.accept), and
 *  the words its card and Needs you show */
export type BaseWaitAccept = { head: string; words: string }

/** what shepherdr-task keeps on a task while its merge waits for its base (main_breaks.hold: base_wait) */
export type BaseWait = { line: string; base: string; state: 'red' | 'running' | 'missing' | 'unknown'; check?: string; url?: string; since?: number; accept?: BaseWaitAccept }

const STATES = new Set(['red', 'running', 'missing', 'unknown'])

/** an accept as shepherdr-task keeps it, or null: a commit and its words */
function acceptOf(v: unknown): BaseWaitAccept | null {
  const a = v as Record<string, unknown> | null
  return a && typeof a === 'object' && typeof a.head === 'string' && /^[0-9a-f]{7,64}$/.test(a.head) && typeof a.words === 'string' && a.words.trim()
    ? { head: a.head, words: a.words.trim() } : null
}

/** a base_wait as shepherdr-task keeps it, or null; a link only to GitHub */
export function baseWaitOf(v: unknown): BaseWait | null {
  const b = v as Record<string, unknown> | null
  if (!b || typeof b !== 'object' || typeof b.line !== 'string' || !b.line || typeof b.base !== 'string' || !STATES.has(b.state as string)) return null
  const url = typeof b.url === 'string' && /^https:\/\/github\.com\//.test(b.url) ? b.url : undefined
  return {
    line: b.line, base: b.base, state: b.state as BaseWait['state'],
    ...(typeof b.check === 'string' && b.check ? { check: b.check } : {}),
    ...(url ? { url } : {}),
    ...(typeof b.since === 'number' ? { since: b.since } : {}),
    ...((a) => (a ? { accept: a } : {}))(acceptOf(b.accept)),
  }
}

/** dmalis/shepherdr#934: the Accept a task's red-main hold offers the person, while it waits for it: its task Working
 *  (merging by itself) or under Needs you for something else too, never accepted yet or archived. A Ready task's own
 *  card's Accept is that one; a merging or done one waits for nothing. Never beside another hold of the person's (On
 *  hold, the vision file, Proof, a risk): that hold's own card decides, and a plain Accept here would pass it unseen.
 *  The one reading of it: Needs (web/shared/attention.ts, needs.ts), its row, its card and its pinned decision ask here */
export function redAccept(t: { status?: string; accepting?: unknown; archived?: unknown; baseWait?: BaseWait; visionHeld?: unknown;
  settings?: { onHold?: string; holds?: { proof?: boolean; risk?: boolean; vision?: string } } }): BaseWaitAccept | null {
  const a = t.baseWait?.accept, h = t.settings?.holds
  return a && !t.accepting && !t.archived && WAITING.has(t.status ?? '') && !t.settings?.onHold && !t.visionHeld && !h?.vision && !h?.proof && !h?.risk ? a : null
}
const WAITING = new Set(['work', 'need'])

/** layer 8 (#832): what the red-main card's Merge sends (service/actions.ts accept): the commit and branch it shows,
 *  and that it is a red base's Accept (redMain), its own kind: shepherdr-task reads that commit, that branch and every
 *  other hold again before it records it, and it passes only the red base (landing.red_main_moved) */
export const redAcceptAction = (t: { id: string; baseWait?: BaseWait }, a: BaseWaitAccept) =>
  ({ type: 'accept' as const, task: t.id, commit: a.head, into: t.baseWait?.base ?? '', redMain: a.head })

/** a merge the hold let through (main_breaks.bypass, GitHub's admin bypass): only the person's own Accept of that
 *  commit; kept on the task as red_merge, the base's state at the merge */
export type RedMerge = Omit<BaseWait, 'line' | 'accept'> & { by: 'person' }

/** a red_merge as shepherdr-task keeps it, or null; a link only to GitHub */
export function redMergeOf(v: unknown): RedMerge | null {
  const r = v as Record<string, unknown> | null
  if (!r || typeof r !== 'object' || r.by !== 'person') return null
  const b = baseWaitOf({ ...r, line: '-' })
  if (!b) return null
  const { line: _, accept: __, ...rest } = b
  return { ...rest, by: 'person' }
}

/** its card's head once merged: what its base was at the merge, on the person's Accept */
export function redMergeHead(r: RedMerge) {
  const was = r.state === 'red' ? `while ${r.base} was red` : `before ${r.base}’s newest commit passed its checks`
  return `Merged ${was}, on your Accept`
}
