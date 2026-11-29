// The Project vision plugin (dmalis/shepherdr#581): a project's vision file, kept as tasks.vision in the settings file
// (Everything's or a repo's; a task's own with `herdr-task set <task> vision=<path>`), a path inside the project, default
// VISION.md. herdr-task reads and checks the file itself (mods/tasks/bin/herdr_task/vision.py); these are the page's
// and the service's words for it, and the same path check, so the service refuses what herdr-task would.

export const VISION_PLUGIN = 'vision'
export const VISION_KEY = 'vision'
export const VISION_DEFAULT = 'VISION.md'
export const VISION_PATH_MAX = 300

/** the file's state, as `herdr-task vision --json` says it */
export type VisionState = 'used' | 'missing' | 'unreadable' | 'too_big' | 'outside' | 'off'

/** what herdr-task says of one project's file */
export interface VisionLook {
  state: VisionState
  path: string
  /** where its path comes from: "default", "Everywhere", "repo" (herdr-task's words) */
  from?: string
  bytes?: number
  questions?: string[]
  /** the cap a too-big file is over, in bytes */
  cap?: number
  why?: string
}

/** a path's problem, in herdr-task's words (vision.py path_problem); null: fine */
export function visionPathProblem(v: string): string | null {
  if (!v.trim()) return 'Give a path, or Reset to use the default.'
  if (v.length > VISION_PATH_MAX) return `A path of at most ${VISION_PATH_MAX} characters.`
  if (/[\0\r\n]/.test(v)) return 'A path on one line.'
  if (v.startsWith('/') || v.startsWith('~') || v.startsWith('\\') || /^[A-Za-z]:/.test(v)) return 'A path inside the project, like docs/VISION.md.'
  if (v.split(/[\\/]/).includes('..')) return 'A path inside the project, without “..”.'
  return null
}

/** the state in a few words, as the row says it */
export const VISION_WORDS: Record<VisionState, string> = {
  used: 'Used',
  missing: 'No file',
  unreadable: 'Can’t be read',
  too_big: 'Too big',
  outside: 'Outside the project',
  off: 'Off',
}

/** what the state means for the agents, in a sentence */
export function visionAbout(l: VisionLook): string {
  switch (l.state) {
    case 'used': {
      const q = l.questions?.length ?? 0
      return `Every new task’s agents get its text: the worker and its reviewer, and the space’s Shepherdr. ${q ? `Each hand-in answers its ${q} “Before ready” question${q === 1 ? '' : 's'}.` : 'Each hand-in says in one line how it fits.'}`
    }
    case 'missing': return 'There’s no file at this path, so agents get nothing from it. Nothing asks you to write one.'
    case 'unreadable': return `${l.why ? `${l.why[0]!.toUpperCase()}${l.why.slice(1)}. ` : ''}Agents get nothing from it until it’s a readable text file.`
    case 'too_big': return `It’s over ${Math.round((l.cap ?? 32768) / 1024)} KB, so agents are only told where it is.`
    case 'outside': return 'It leads out of the project folder, through “..” or a link, so it isn’t read.'
    case 'off': return 'Project vision is off in Settings › Plugins: nothing reads it.'
  }
}
