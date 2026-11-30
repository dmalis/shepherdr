// The Project vision plugin (dmalis/shepherdr#581): a project's vision file, kept as tasks.vision in the settings file
// (Everything's or a repo's; false: off for that repo; a task's own with `shepherdr-task set <task> vision=<path|off>`), a
// path inside the project, default VISION.md. shepherdr-task reads and checks the file itself
// (mods/tasks/bin/shepherdr_task/vision.py); these are the page's and the service's words for it, and the same path check,
// so the service refuses what shepherdr-task would.

export const VISION_PLUGIN = 'vision'
export const VISION_KEY = 'vision'
export const VISION_DEFAULT = 'VISION.md'
export const VISION_PATH_MAX = 300
/** what shepherdr-task puts in an agent's instructions at most (vision.py CAP) */
export const VISION_CAP = 16 * 1024

/** the file's state, as `shepherdr-task vision --json` says it */
export type VisionState = 'used' | 'missing' | 'unreadable' | 'too_big' | 'outside' | 'off'

/** what shepherdr-task says of one project's file, or of the copy a task kept */
export interface VisionLook {
  state: VisionState
  path: string
  /** where its path comes from: "default", "Everywhere", "repo" (shepherdr-task's words) */
  from?: string
  bytes?: number
  /** the cap a too-big file is over, in bytes */
  cap?: number
  /** when the file last changed, ms */
  changed?: number
  /** a task's copy: when it was kept, ms */
  at?: number
  /** off for this project only (the plugin is on) */
  here?: true
  why?: string
  questions?: string[]
  /** how the space's Assistant gets a used one: in its instructions from its start (#620), in its session note, or by
   *  the read-now command its note names; instructions_or_*: its agent pick isn't known here, so by agent (Claude in
   *  its instructions, Codex by its note or command) */
  assistant?: 'instructions' | 'note' | 'command' | 'instructions_or_note' | 'instructions_or_command'
  /** this project's spaces by how their Assistants get it, when they differ (their own Assistant settings) */
  assistantBySpace?: { way: 'instructions' | 'note' | 'command'; spaces: string[] }[]
  /** on Read only */
  text?: string
}

/** a path's problem as it is typed, in shepherdr-task's words (vision.py path_problem); null: fine. A path to a file that
 *  isn't there is fine: it shows as no file. */
export function visionPathProblem(v: string): string | null {
  if (!v.trim()) return 'Give a path, or Reset to use the default.'
  if (v.length > VISION_PATH_MAX) return `A path of at most ${VISION_PATH_MAX} characters.`
  if (/[\0\r\n]/.test(v)) return 'A path on one line.'
  if (v.trim().startsWith('/') || v.trim().startsWith('~') || v.trim().startsWith('\\') || /^[A-Za-z]:/.test(v.trim())) return 'This path leaves the project folder. Use a path inside it, like docs/VISION.md.'
  if (v.trim().split(/[\\/]/).includes('..')) return 'This path leaves the project folder. Use a path inside it, without “..”.'
  return null
}

/** a value that turns the vision off, as shepherdr-task reads it (vision.py is_off and OFF_WORDS): false, or off, false or
 *  none */
export const visionIsOff = (v: unknown) => v === false || (typeof v === 'string' && /^(off|false|none)$/i.test(v.trim()))

/** a size as the row says it: 3 KB (rounded up, so a file just over the limit never reads as the limit) */
export const kb = (n: number) => `${Math.max(1, Math.ceil(n / 1024))} KB`

/** "changed 2 hours ago" */
export function changedWords(ms: number, now = Date.now()): string {
  const m = Math.max(0, Math.round((now - ms) / 60000))
  if (m < 1) return 'changed just now'
  const [n, unit] = m < 60 ? [m, 'minute'] : m < 60 * 24 ? [Math.round(m / 60), 'hour'] : m < 60 * 24 * 30 ? [Math.round(m / 1440), 'day'] : [Math.round(m / 43200), 'month']
  return `changed ${n} ${unit}${n === 1 ? '' : 's'} ago`
}

/** the tone of a state: ok (agents get it), warn (a file is there but can't be used), bad (the path itself is wrong),
 *  quiet (nothing to do: no file, off). Never shown by colour alone: each has its icon and words. */
export type VisionTone = 'ok' | 'warn' | 'bad' | 'quiet'
export const visionTone = (l: VisionLook): VisionTone =>
  l.state === 'used' ? 'ok' : l.state === 'unreadable' || l.state === 'too_big' ? 'warn' : l.state === 'outside' ? 'bad' : 'quiet'

/** the state's line, as the row says it */
/** how the space's Assistant gets a used vision, said in one line, never hidden: in its instructions from its start
 *  (Claude Code, dmalis/shepherdr#620), in its session note, or by command when it is too long for that note (#581);
 *  by agent when its pick isn't known for sure (another machine's project, or no space of this machine on it) */
export function visionAssistantLine(l: VisionLook): string | null {
  if (l.state !== 'used') return null
  const ways = { instructions: 'in its instructions', note: 'in its session note', command: 'by command (too long for its note)' }
  const resumed = 'A resumed conversation keeps the copy it started with until it compacts or starts fresh.'
  const groups = l.assistantBySpace ?? []
  if (groups.length > 1) {
    // its spaces differ (their own Assistant settings): each way with the spaces it applies to
    const parts = groups.map((g) => `${ways[g.way]} in ${g.spaces.map((n) => `#${n}`).join(', ')}`)
    const line = `The Assistant gets it ${parts.slice(0, -1).join('; ')} and ${parts[parts.length - 1]}.`
    return groups.some((g) => g.way === 'instructions') ? `${line} ${resumed}` : line
  }
  if (l.assistant === 'instructions') return `The Assistant gets it in its instructions each time it starts. ${resumed}`
  if (l.assistant === 'instructions_or_note' || l.assistant === 'instructions_or_command')
    return `How the Assistant gets it depends on its agent. Claude: ${ways.instructions}; Codex: ${ways[l.assistant === 'instructions_or_note' ? 'note' : 'command']}. ${resumed}`
  if (l.assistant === 'note') return 'The Assistant gets it in its session note.'
  if (l.assistant === 'command')
    return `At ${kb(l.bytes ?? 0)} it’s likely too long for the Assistant’s note, so the Assistant reads it by command before it plans work (an estimate: a space’s own settings can change that).`
  return null
}

export function visionLine(l: VisionLook): string {
  switch (l.state) {
    case 'used': return `${l.path} · used`
    case 'missing': return `No vision file at ${l.path}. Work goes on as usual.`
    case 'unreadable': return `Can’t read ${l.path}${l.why ? ` (${l.why})` : ''}. Tasks start without it.`
    case 'too_big': return `${l.path} is ${kb(l.bytes ?? 0)}, over the ${kb(l.cap ?? VISION_CAP)} limit: agents get only its path.`
    case 'outside': return 'This path leaves the project folder, so it isn’t used.'
    case 'off': return l.here ? 'Off for this project' : 'Project vision is off everywhere'
  }
}
