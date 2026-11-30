// "Who decides" (dmalis/shepherdr#551): who answers a task's questions, the person (the default) or the space's
// Shepherdr (its Assistant). Kept as tasks.decides in the settings file, "person" or "assistant", Everything's or a
// repo's; shepherdr-task reads it when it writes a task's brief (mods/tasks/bin/shepherdr_task/who_decides.py), so a change
// applies to tasks started from then on.

export type Decides = 'person' | 'assistant'

/** the row's choices, and their words */
export const DECIDES: readonly (readonly [Decides, string])[] = [['person', 'Me'], ['assistant', 'Shepherdr']]

export const DECIDES_DEFAULT: Decides = 'person'

export const DECIDES_LABEL = 'Who decides'

/** a settings value as one of the choices, as shepherdr-task reads it; anything else: null */
export function decidesOf(v: unknown): Decides | null {
  const s = typeof v === 'string' ? v.trim().toLowerCase() : ''
  return s === 'person' || s === 'assistant' ? s : null
}

/** the small print under the row */
export const decidesAbout = (v: Decides) =>
  v === 'assistant'
    ? "Tasks ask Shepherdr their questions, and it brings you only what it can’t settle. Sign-ins, permissions and releases still come to you."
    : 'Tasks ask you their questions. Shepherdr helps them where it can.'
