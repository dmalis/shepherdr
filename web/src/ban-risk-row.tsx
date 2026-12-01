// "Ban risk" (dmalis/shepherdr#730) on Settings › Tasks › Landing, for Everything or one repo: what a reviewer's
// ban-risk flag does. Ask me (the default): the change waits for the person's Accept. My Assistant decides: it goes to
// the task's Assistant as a landing decision, the reviewer's ban-risk line first; its hold is still the person's. Off
// (dmalis/shepherdr#801): no ban-risk check, the person's own Ask me first items still hold. Its
// words and choices: web/shared/landing.ts; shepherdr-task does the work (mods/tasks/bin/shepherdr_task/landing.py).
//
// Patterns followed: a segmented choice with what the value means under the label and its source beside it, as When main
// breaks and Merge (iOS's and Slack's settings rows; GitHub's branch rule switches).
import type { LevelConfig } from '@shared/types.ts'
import { BAN, BAN_DEFAULT, BAN_HINT, BAN_KEY, BAN_LABEL } from '@shared/landing.ts'
import { tryAct } from './kernel.ts'
import { SRow } from './settings-rows.tsx'
import { Choice as Seg } from './choice.tsx'
import { Source } from './main-breaks-row.tsx'

/** the row at `place` ('all' or 'repo:<key>') */
export function BanRiskRow({ place, lv, own }: { place: string; lv: LevelConfig; own: (k: string) => boolean }) {
  const now = BAN.find(([v]) => v === (lv.banRisk ?? BAN_DEFAULT)) ?? BAN[0]!
  return (
    <SRow label={<>{BAN_LABEL}<Source place={place} own={own(BAN_KEY)} other={!!lv.banRiskSet} k={BAN_KEY} /><small>{BAN_HINT[now[0]]}</small></>} wrap>
      <Seg label={BAN_LABEL} values={BAN.map((w) => w[1])} value={now[1]}
        onChange={(v) => void tryAct({ type: 'config', place, key: BAN_KEY, value: BAN.find((w) => w[1] === v)![0] })} />
    </SRow>
  )
}
