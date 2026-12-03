// "Changes to the vision file" (dmalis/shepherdr#616), the Project vision plugin's setting: whether a pull request that
// changes a project's vision file waits for your Accept ("accept", the default) or merges as Merge says ("merge"). Kept
// as tasks.vision_changes in the settings file, Everything's or a repo's, and a task's own with `--set
// vision_changes=<it>`; shepherdr-task enforces it at the merge itself (mods/tasks/bin/shepherdr_task/vision_hold.py). These
// are the page's and the service's words for it, and the same reading of the file.

export type VisionChanges = 'accept' | 'merge'

export const VISION_CHANGES_KEY = 'vision_changes'

export const VISION_CHANGES_LABEL = 'Changes to the vision file'

/** the row's choices, and their words */
export const VISION_CHANGES: readonly (readonly [VisionChanges, string])[] = [['accept', 'Wait for my Accept'], ['merge', 'Like any other change']]

export const VISION_CHANGES_DEFAULT: VisionChanges = 'merge'   // #603: Prototype's

/** a settings value as one of the choices, as shepherdr-task reads it (vision_hold.value_of); anything else: null */
export function visionChangesOf(v: unknown): VisionChanges | null {
  const s = typeof v === 'string' ? v.trim().toLowerCase() : ''
  return s === 'accept' || s === 'merge' ? s : null
}

export const visionChangesWords = (v: string) => VISION_CHANGES.find(([x]) => x === v)?.[1] ?? v

/** the small print under the row */
export const visionChangesAbout = (v: VisionChanges) =>
  v === 'merge'
    ? 'A pull request that changes the vision file merges as Merge says, like any other.'
    : 'A pull request that changes the vision file never merges on its own. It waits for your Accept, whatever Merge says, and so does one whose change Herdr can’t read.'

/** the hold's words, as shepherdr-task says them on the card (vision_hold.WHY) */
export const VISION_HOLD_WORDS = 'Waits for your Accept: it changes the project’s vision file'

/** the pair a vision hold is for (dmalis/shepherdr#616): its pull request's head commit and the base commit GitHub diffs it
 *  against. The card shows it and its Accept sends it: shepherdr-task merges only while GitHub still shows that pair */
export type VisionPair = { head: string; base: string }

const SHA = /^[0-9a-f]{40}$/

/** a pair as shepherdr-task keeps it (vision_held), or null */
export function visionPairOf(v: unknown): VisionPair | null {
  const p = v as { head?: unknown; base?: unknown } | null
  return p && typeof p.head === 'string' && typeof p.base === 'string' && SHA.test(p.head) && SHA.test(p.base) ? { head: p.head, base: p.base } : null
}

/** the card's line for it */
export const visionPairWords = (p: VisionPair) => `Accept merges commit ${p.head.slice(0, 7)} against base ${p.base.slice(0, 7)}, only while GitHub still shows both.`

/** shepherdr-task accept's flags for the pair a card's Accept sent (service/actions.ts): none unless both are whole commits */
export const visionPairArgs = (b: { head?: unknown; base?: unknown } | null | undefined): string[] => {
  const p = visionPairOf(b)
  return p ? ['--head', p.head, '--base', p.base] : []
}

/** what every Accept of a held task sends (the card, the E shortcut, voice, the phone's alert): the pair its card shows.
 *  shepherdr-task accepts nothing for a hold without it */
export const acceptPair = (t: { visionHeld?: VisionPair }): Partial<VisionPair> => (t.visionHeld ? { head: t.visionHeld.head, base: t.visionHeld.base } : {})
