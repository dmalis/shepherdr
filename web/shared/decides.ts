// Approvals, once "Who decides" (dmalis/shepherdr#551, #603): who says yes, the Assistant (Auto, the default since
// 2026-12-03) or the person (Ask me). Kept as tasks.decides in the settings file, "person" or "assistant", Everything's or a
// repo's; shepherdr-task reads it when it writes a task's brief (mods/tasks/bin/shepherdr_task/who_decides.py), so a change
// applies to tasks started from then on.

export type Decides = 'person' | 'assistant'

/** the row's choices, and their words */
export const DECIDES: readonly (readonly [Decides, string])[] = [['assistant', 'Auto'], ['person', 'Ask me']]

export const DECIDES_DEFAULT: Decides = 'assistant'

/** what a task started before the setting existed ran under: its brief said you (who_decides.OLD) */
export const DECIDES_OLD: Decides = 'person'

export const DECIDES_LABEL = 'Approvals'

/** a settings value as one of the choices, as shepherdr-task reads it; anything else: null */
export function decidesOf(v: unknown): Decides | null {
  const s = typeof v === 'string' ? v.trim().toLowerCase() : ''
  return s === 'person' || s === 'assistant' ? s : null
}

/** the small print under the row */
export const decidesAbout = (v: Decides) =>
  v === 'assistant'
    ? 'Your Assistant says yes to what it can settle and lists each choice on the Start card or hand-in, with Undo. Sign-ins, permissions, new secrets and what a repo’s AGENTS.md reserves still come to you.'
    : 'Each choice your Assistant would settle comes to you as a card.'
