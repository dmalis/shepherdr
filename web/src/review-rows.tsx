// fork #11: Review rounds and Must fix on Settings › Tasks, for Everything or one repo. They sit under "Review by a
// second agent" while it is on, so the two never disagree: the switch is tasks.review_rounds above 0, these rows its
// count and what a review must get fixed. Their words and values are the service's own rows' (core/settings.js).
import { MUST_FIX, ROUNDS } from '@core/settings.js'
import type { LevelConfig } from '@shared/types.ts'
import { CHOICES as EXTRA, DEFAULT as EXTRA_DEFAULT, HINT as EXTRA_HINT, KEY as EXTRA_KEY } from '@shared/overrides.ts'
import { tryAct } from './kernel.ts'
import { Own, SRow } from './settings.tsx'
import { Choice as Seg } from './choice.tsx'
import { Tgl } from './ui.tsx'

const FINAL = 'Once all rounds are used, the last fix is reviewed once more, and a fix after that once again. If a must-fix is still left, the task waits for whoever decides (Who decides).'

const rounds = (ROUNDS as [number, string][]).filter(([n]) => n > 0)
const must = MUST_FIX as [NonNullable<LevelConfig['mustFix']>, string][]
const set = (place: string, key: string, value: unknown) => tryAct({ type: 'config', place, key, value })

/** the rows, at `place` ('all' or 'repo:<key>'); none while review is off. Rounds share the switch's key, so both say
 *  "Set here" together, and either Reset puts both back. */
export function ReviewRows({ place, lv, own }: { place: string; lv: LevelConfig; own: (k: string) => boolean }) {
  if (!lv.review) return null
  const n = lv.rounds || 1
  // a count the file holds that the row doesn't offer (shepherdr-task takes up to 10) still shows as it is
  const words = rounds.some(([x]) => x === n) ? rounds : [...rounds, [n, `${n} rounds`] as [number, string]]
  const m = must.find(([v]) => v === (lv.mustFix ?? 'major')) ?? must[1]!
  return (
    <>
      <SRow label={<>Review rounds<Own place={place} own={own('review')} k="review_rounds" /></>} wrap>
        <Seg label="Review rounds" values={words.map((w) => w[1])} value={words.find(([x]) => x === n)![1]}
          onChange={(v) => { const to = words.find((w) => w[1] === v)![0]; if (rounds.some(([x]) => x === to)) void set(place, 'review_rounds', to) }} />
      </SRow>
      <SRow label={<>Must fix<Own place={place} own={own('must_fix')} k="must_fix" /></>} wrap>
        <Seg label="Must fix" values={must.map((w) => w[1])} value={m[1]} onChange={(v) => void set(place, 'must_fix', must.find((w) => w[1] === v)![0])} />
      </SRow>
      {/* fork #5: tasks.final_check, one more round of the last fix once all rounds are used */}
      <SRow label={<>Final check<Own place={place} own={own('final_check')} k="final_check" /><small id={`final-check-hint-${place}`}>{FINAL}</small></>}>
        <Tgl label="Final check" describedBy={`final-check-hint-${place}`} on={!!lv.finalCheck} onChange={(v) => void set(place, 'final_check', v)} />
      </SRow>
      <ExtraRounds place={place} lv={lv} own={own} />
    </>
  )
}

/** dmalis/shepherdr#617: the rounds Shepherdr may add on its own (tasks.assistant_rounds); 0 unless set */
function ExtraRounds({ place, lv, own }: { place: string; lv: LevelConfig; own: (k: string) => boolean }) {
  const n = lv.assistantRounds ?? EXTRA_DEFAULT
  const words = EXTRA.some(([x]) => x === n) ? EXTRA : [...EXTRA, [n, `${n} rounds`] as [number, string]]
  return (
    <SRow label={<>Shepherdr may add<Own place={place} own={own(EXTRA_KEY)} k={EXTRA_KEY} /><small id={`extra-rounds-hint-${place}`}>{EXTRA_HINT}</small></>} wrap>
      <Seg label="Rounds Shepherdr may add" values={words.map((w) => w[1])} value={words.find(([x]) => x === n)![1]}
        onChange={(v) => { const to = words.find((w) => w[1] === v)![0]; if (EXTRA.some(([x]) => x === to)) void set(place, EXTRA_KEY, to) }} />
    </SRow>
  )
}
