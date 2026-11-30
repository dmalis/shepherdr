// "Changes to the vision file" (dmalis/shepherdr#616), the Project vision plugin's setting: whether a pull request that
// changes a project's vision file waits for your Accept ("accept", the default) or merges as Merge says ("merge"). Kept
// as tasks.vision_changes in the settings file, Everything's or a repo's, and a task's own with `--set
// vision_changes=<it>`; herdr-task enforces it at the merge itself (mods/tasks/bin/herdr_task/vision_hold.py). These
// are the page's and the service's words for it, and the same reading of the file.

export type VisionChanges = 'accept' | 'merge'

export const VISION_CHANGES_KEY = 'vision_changes'

export const VISION_CHANGES_LABEL = 'Changes to the vision file'

/** the row's choices, and their words */
export const VISION_CHANGES: readonly (readonly [VisionChanges, string])[] = [['accept', 'Wait for my Accept'], ['merge', 'Like any other change']]

export const VISION_CHANGES_DEFAULT: VisionChanges = 'accept'

/** a settings value as one of the choices, as herdr-task reads it (vision_hold.value_of); anything else: null */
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

/** the hold's words, as herdr-task says them on the card (vision_hold.WHY) */
export const VISION_HOLD_WORDS = 'Waits for your Accept: it changes the project’s vision file'
