// "When main breaks" (dmalis/shepherdr#730, slice 3a) on Settings › Tasks, under Merge, for Everything or one repo:
// whether merges wait while a task's base branch is red on GitHub (Hold merges, the default) or merge as before (Off).
// Its words and choices: web/shared/main-breaks.ts; shepherdr-task enforces it at the merge
// (mods/tasks/bin/shepherdr_task/main_breaks.py).
//
// Patterns followed: a two-way choice with what the value means under the label and its source beside it, as Merge and
// Changes to the vision file (iOS's and Slack's settings rows; GitHub's "Require branches to be up to date" and merge
// queue switches on a branch rule).
import type { LevelConfig } from '@shared/types.ts'
import { MAIN_BREAKS, MAIN_BREAKS_DEFAULT, MAIN_BREAKS_KEY, MAIN_BREAKS_LABEL, mainBreaksAbout } from '@shared/main-breaks.ts'
import { tryAct } from './kernel.ts'
import { SRow } from './settings-rows.tsx'
import { Own } from './settings-source.tsx'
import { Choice as Seg } from './choice.tsx'

/** Everything's source: Shepherdr's default, or set here with Reset; a repo's: Own. Ban risk's and Merge's rows share it. */
export function Source({ place, own, other, k = MAIN_BREAKS_KEY }: { place: string; own: boolean; other: boolean; k?: string }) {
  if (place !== 'all') return <Own place={place} own={own} k={k} />
  const reset = () => void tryAct({ type: 'config', place: 'all', key: k, value: null })
  return other ? (
    <small>Set here · <span className="lk" role="button" tabIndex={0} onClick={reset} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); reset() } }}>Reset</span></small>
  ) : <small>Shepherdr’s default</small>
}

/** the row at `place` ('all' or 'repo:<key>') */
export function MainBreaksRow({ place, lv, own }: { place: string; lv: LevelConfig; own: (k: string) => boolean }) {
  const now = MAIN_BREAKS.find(([v]) => v === (lv.mainBreaks ?? MAIN_BREAKS_DEFAULT)) ?? MAIN_BREAKS[0]!
  return (
    <SRow label={<>{MAIN_BREAKS_LABEL}<Source place={place} own={own(MAIN_BREAKS_KEY)} other={!!lv.mainBreaksSet} /><small>{mainBreaksAbout(now[0])}</small></>} wrap>
      <Seg label={MAIN_BREAKS_LABEL} values={MAIN_BREAKS.map((w) => w[1])} value={now[1]}
        onChange={(v) => void tryAct({ type: 'config', place, key: MAIN_BREAKS_KEY, value: MAIN_BREAKS.find((w) => w[1] === v)![0] })} />
    </SRow>
  )
}
