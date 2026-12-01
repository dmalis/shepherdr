// "When main breaks" (dmalis/shepherdr#730, slice 3a) on Settings › Tasks: while a task's base branch is red on GitHub
// ("hold", the default), no task merges into it; "off" merges as before. Kept as tasks.main_breaks in the settings file,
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
    : 'While a task’s base branch has a failed check, or none yet, on its newest commit, nothing merges into it. Waiting tasks merge by themselves once it’s green.'

/** what shepherdr-task keeps on a task while its merge waits for its base (main_breaks.hold: base_wait) */
export type BaseWait = { line: string; base: string; state: 'red' | 'running' | 'missing' | 'unknown'; check?: string; url?: string; since?: number }

const STATES = new Set(['red', 'running', 'missing', 'unknown'])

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
  }
}

/** a merge the hold let through (main_breaks.bypass, GitHub's admin bypass): the person's own Accept or Merge, or a
 *  fix-forward task while its base was red; kept on the task as red_merge, the base's state at the merge */
export type RedMerge = Omit<BaseWait, 'line'> & { by: 'person' | 'fix' }

/** a red_merge as shepherdr-task keeps it, or null; a link only to GitHub */
export function redMergeOf(v: unknown): RedMerge | null {
  const r = v as Record<string, unknown> | null
  if (!r || typeof r !== 'object' || (r.by !== 'person' && r.by !== 'fix')) return null
  const b = baseWaitOf({ ...r, line: '-' })
  if (!b) return null
  const { line: _, ...rest } = b
  return { ...rest, by: r.by }
}

/** its card's head once merged: what its base was at the merge, and who let it through */
export function redMergeHead(r: RedMerge) {
  const was = r.state === 'red' ? `while ${r.base} was red` : `before ${r.base}’s newest commit passed its checks`
  return r.by === 'person' ? `Merged ${was}, on your Accept` : `Merged ${was}: it’s the fix for ${r.base}`
}
