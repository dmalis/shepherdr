// dmalis/shepherdr#1147: what a role's Claude Code agent starts without (Settings › Tasks › Starting "Task agents start
// without", Settings › Agents "Chats start without", Settings › Tasks › Working "Command output in context"). The
// lists' entries and their words are shepherdr-task's (mods/tasks/bin/shepherdr_task/starts_without.py applies them at
// launch); their defaults and the output's choices are the declaration's (web/shared/settings-schema.json).
import SCHEMA from './settings-schema.json'
import { declaredDefault } from './settings-schema.ts'

export const STARTS_WITHOUT_KEY = 'starts_without'   // tasks.starts_without
export const COMMAND_OUTPUT_KEY = 'command_output'   // tasks.command_output
export const CHATS_KEY = 'agents.chats_start_without'
export const STARTS_WITHOUT_LABEL = 'Task agents start without'
export const COMMAND_OUTPUT_LABEL = 'Command output in context'
export const CHATS_LABEL = 'Chats start without'
export const ENTRIES_MAX = 80
export const ENTRY_MAX = 120
/** what each kind of entry does: name-only lists a skill without its description (still callable), skill hides it,
 *  mcp: leaves a server out, plugin: leaves a plugin out (plugin:<name>@<marketplace>) */
export const ENTRY_KINDS = ['name-only', 'skill', 'mcp', 'plugin'] as const
export const ENTRIES_HINT = 'One per line or comma: name-only:<skill> (listed by name, still callable), skill:<skill> (hidden), mcp:<server>, plugin:<name>@<marketplace>. Claude Code only; a skill or server you keep costs its listing in every start.'
export const STARTS_WITHOUT_HINT = `What a task’s agent starts without, to keep its first turn small. ${ENTRIES_HINT}`
export const CHATS_HINT = `What each chat starts without. ${ENTRIES_HINT}`
export const COMMAND_OUTPUT_HINT = 'The most command output a task’s agent keeps in its context; longer output goes to a file it reads in pieces. Claude Code’s own limit is 30,000.'
export const STARTS_WITHOUT_DEFAULT = declaredDefault('tasks.starts_without') as string[]
export const CHATS_DEFAULT = declaredDefault('agents.chats_start_without') as string[]
export const COMMAND_OUTPUT_DEFAULT = declaredDefault('tasks.command_output') as number
export const COMMAND_OUTPUT_CHOICES = (SCHEMA.settings.find((r) => r.key === 'tasks.command_output') as unknown as { values: [number, string][] }).values

/** why an entry is not one, or null */
export function entryProblem(s: string): string | null {
  const [kind, ...rest] = s.split(':')
  const name = rest.join(':').trim()
  if (!(ENTRY_KINDS as readonly string[]).includes(kind) || !name) return `“${s}” isn’t name-only:<skill>, skill:<skill>, mcp:<server> or plugin:<name>@<marketplace>.`
  if (kind === 'plugin' && !name.includes('@')) return `“${s}” needs the plugin’s marketplace: plugin:<name>@<marketplace>.`
  return null
}

/** a settings value as its list of entries (a list, or one per line or comma): trimmed, unique, at most ENTRIES_MAX of
 *  at most ENTRY_MAX characters; the first wrong one throws, as the service tells the person */
export function entriesOf(v: unknown): string[] {
  const raw = typeof v === 'string' ? v.split(/[\n,]/) : Array.isArray(v) ? v : []
  const out: string[] = []
  for (const x of raw) {
    const s = typeof x === 'string' ? x.split(/\s+/).filter(Boolean).join(' ').replace(/\s*:\s*/, ':') : ''
    if (!s) continue
    const bad = s.length > ENTRY_MAX ? `“${s.slice(0, 30)}…” is too long.` : entryProblem(s)
    if (bad) throw new Error(bad)
    if (!out.includes(s)) out.push(s)
  }
  if (out.length > ENTRIES_MAX) throw new Error(`At most ${ENTRIES_MAX} of them.`)
  return out
}

/** the list as its field shows it */
export const entriesWords = (a: readonly string[]) => a.join(', ')
/** a saved output limit as a choice, else null */
export const commandOutputOf = (v: unknown): number | null => COMMAND_OUTPUT_CHOICES.some(([x]) => x === v) ? v as number : null
/** a saved list as far as it is right: a hand-edited wrong entry is left out, never an error on the page */
export function entriesIn(v: unknown): string[] {
  return (Array.isArray(v) ? v : []).flatMap((x) => { try { return entriesOf([x]) } catch { return [] } })
}
