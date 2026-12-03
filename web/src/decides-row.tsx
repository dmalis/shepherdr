// Approvals, once "Who decides" (dmalis/shepherdr#551, #603) at the top of Settings › Tasks, for Everything or one
// repo: Auto (the default: the Assistant says yes to what it can settle) or Ask me (a card for each). Its words and choices: web/shared/decides.ts. A two-way choice with what
// the value means under the label, as Merge and Ask me after beside it (iOS's and Slack's settings rows).
import { DECIDES, DECIDES_DEFAULT, DECIDES_LABEL, decidesAbout } from '@shared/decides.ts'
import type { LevelConfig } from '@shared/types.ts'
import { tryAct } from './kernel.ts'
import { SRow } from './settings-rows.tsx'
import { Own } from './settings-source.tsx'
import { Choice as Seg } from './choice.tsx'

const KEY = 'decides'

/** the row at `place` ('all' or 'repo:<key>') */
export function DecidesRow({ place, lv, own }: { place: string; lv: LevelConfig; own: (k: string) => boolean }) {
  const now = DECIDES.find(([v]) => v === (lv.decides ?? DECIDES_DEFAULT)) ?? DECIDES[0]!
  return (
    <SRow label={<>{DECIDES_LABEL}<Own place={place} own={own(KEY)} k={KEY} /><small>{decidesAbout(now[0])}</small></>} wrap>
      <Seg label={DECIDES_LABEL} values={DECIDES.map((w) => w[1])} value={now[1]}
        onChange={(v) => void tryAct({ type: 'config', place, key: KEY, value: DECIDES.find((w) => w[1] === v)![0] })} />
    </SRow>
  )
}
