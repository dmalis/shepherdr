// Layer 11c: what Copy command copies, for a command the guard held for the developer (docs/specs/layers/
// 11-guards-and-prompts.md, "11c"). The row (shepherdr_task/guard_intent.py ask_developer) keeps the command whole up
// to HELD_COMMAND_MAX, the session the agent ran it in (hc's `default` when it named none) and its folder. The copy
// pins both, so it runs where the agent meant it, never in whatever session the developer's own terminal names. A cut
// command, or one whose session wasn't kept, is never offered to paste: the card says why.

/** the most of a held command its row keeps: guard_intent.py's HELD_COMMAND_MAX, the same number */
export const HELD_COMMAND_MAX = 16000

export type Held = { command?: string; session?: string; folder?: string; cut?: boolean }

/** a word for any POSIX shell, and fish: in single quotes, each ' closed, escaped and opened again */
const sq = (s: string) => `'${s.replace(/'/g, `'\\''`)}'`

/** what Copy command copies ({text}), or why it offers nothing ({why}) */
export function heldCopy(a: Held): { text: string } | { why: string } {
  const command = a.command ?? ''
  if (!command) return { why: 'Its command wasn’t kept.' }
  if (a.cut || command.length > HELD_COMMAND_MAX)
    return { why: `Cut at ${HELD_COMMAND_MAX.toLocaleString('en-US')} characters, so it isn’t offered to copy. Ask its agent to save it to a file you can read.` }
  if (!a.session) return { why: 'Its session wasn’t kept, so it isn’t offered to copy: pasted in your terminal it could run on another session.' }
  return { text: `${a.folder ? `cd ${sq(a.folder)} && ` : ''}env HC_SESSION=${sq(a.session)} sh -c ${sq(command)}` }
}
