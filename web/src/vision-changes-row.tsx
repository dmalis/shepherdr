// "Changes to the vision file" (dmalis/shepherdr#616) on Settings › Tasks, under Project vision, for Everything or one
// repo: whether a pull request that changes the project's vision file waits for your Accept (the default) or merges as
// Merge says. Its words and choices: web/shared/vision-changes.ts; shepherdr-task enforces it at the merge
// (mods/tasks/bin/shepherdr_task/vision_hold.py). Shown only while a vision file is in use there: off, nothing is held.
//
// Patterns followed: a two-way choice with what the value means under the label and its source beside it, as Merge and
// Who decides beside it (iOS's and Slack's settings rows; GitHub's branch protection "Require approval" over the
// organisation's default).
import type { LevelConfig } from '@shared/types.ts'
import { VISION_CHANGES, VISION_CHANGES_DEFAULT, VISION_CHANGES_KEY, VISION_CHANGES_LABEL, visionChangesAbout } from '@shared/vision-changes.ts'
import { tryAct } from './kernel.ts'
import { SRow } from './settings-rows.tsx'
import { Own } from './settings-source.tsx'
import { Choice as Seg } from './choice.tsx'

const reset = () => void tryAct({ type: 'config', place: 'all', key: VISION_CHANGES_KEY, value: null })

/** Everything's source: Shepherdr's default, or set here with Reset (as the vision file's row); a repo's: Own */
function Source({ place, own, other }: { place: string; own: boolean; other: boolean }) {
  if (place !== 'all') return <Own place={place} own={own} k={VISION_CHANGES_KEY} />
  return other ? (
    <small>Set here · <span className="lk" role="button" tabIndex={0} onClick={reset} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); reset() } }}>Reset</span></small>
  ) : <small>Shepherdr’s default</small>
}

/** the row at `place` ('all' or 'repo:<key>') */
export function VisionChangesRow({ place, lv, own }: { place: string; lv: LevelConfig; own: (k: string) => boolean }) {
  const now = VISION_CHANGES.find(([v]) => v === (lv.visionChanges ?? VISION_CHANGES_DEFAULT)) ?? VISION_CHANGES[0]!
  return (
    <SRow label={<>{VISION_CHANGES_LABEL}<Source place={place} own={own(VISION_CHANGES_KEY)} other={!!lv.visionChangesSet} /><small>{visionChangesAbout(now[0])}</small></>} wrap>
      <Seg label={VISION_CHANGES_LABEL} values={VISION_CHANGES.map((w) => w[1])} value={now[1]}
        onChange={(v) => void tryAct({ type: 'config', place, key: VISION_CHANGES_KEY, value: VISION_CHANGES.find((w) => w[1] === v)![0] })} />
    </SRow>
  )
}
