// fork #11: Review rounds and Must fix on Settings › Tasks, for Everything or one repo. They sit under "Review by a
// second agent" while it is on, so the two never disagree: the switch is tasks.review_rounds above 0, these rows its
// count and what a review must get fixed. Their words and values are the service's own rows' (core/settings.js).
// fork #730 (slice 2 of The last mile): two plain rows replace Final check and Shepherdr may add: When review isn't
// fully green (what lands once the rounds are used), and Ask me first for (the person's own phrases; a change a
// reviewer says touches one waits for them). Words and parsing: web/shared/landing.ts; shepherdr-task does the work
// (mods/tasks/bin/shepherdr_task/landing.py). Slice 4 groups them: these under Review, Ask me first for under Landing.
//
// Patterns followed: a segmented choice with what it does under the label (iOS Settings, GitHub's merge-method
// settings); a text field saved on Enter or blur with its error under it (VS Code's and Linear's settings fields, as
// Project vision's path field).
import { useEffect, useId, useState } from 'react'
import { MUST_FIX, ROUNDS } from '@core/settings.js'
import type { LevelConfig } from '@shared/types.ts'
import { REVIEW_CONTINUE, REVIEW_CONTINUE_COST, REVIEW_CONTINUE_DEFAULT, REVIEW_CONTINUE_KEY, REVIEW_CONTINUE_LABEL, REVIEW_CONTINUE_RISK } from '@shared/task-groups.ts'
import { askFirstHint, ASK_FIRST_KEY, BAN_DEFAULT, ITEMS_MAX, itemsOf, itemsWords, NOT_GREEN, NOT_GREEN_DEFAULT, NOT_GREEN_HINT, NOT_GREEN_KEY } from '@shared/landing.ts'
import { tryAct } from './kernel.ts'
import { SRow } from './settings-rows.tsx'
import { Own } from './settings-source.tsx'
import { Choice as Seg } from './choice.tsx'
import { I } from './ui.tsx'
import './review-rows.css'

const rounds = (ROUNDS as [number, string][]).filter(([n]) => n > 0)
const must = MUST_FIX as [NonNullable<LevelConfig['mustFix']>, string][]
const set = (place: string, key: string, value: unknown) => tryAct({ type: 'config', place, key, value })

/** the rows, at `place` ('all' or 'repo:<key>'). Rounds share the switch's key, so both say "Set here" together, and
 *  either Reset puts both back. While review is off none shows (slice 4: Ask me first for is Landing’s, AskFirstRow). */
export function ReviewRows({ place, lv, own }: { place: string; lv: LevelConfig; own: (k: string) => boolean }) {
  if (!lv.review) return null
  const n = lv.rounds || 1
  // a count the file holds that the row doesn't offer (shepherdr-task takes up to 10) still shows as it is
  const words = rounds.some(([x]) => x === n) ? rounds : [...rounds, [n, `${n} rounds`] as [number, string]]
  const m = must.find(([v]) => v === (lv.mustFix ?? 'major')) ?? must[1]!
  const ng = NOT_GREEN.find(([v]) => v === (lv.reviewNotGreen ?? NOT_GREEN_DEFAULT)) ?? NOT_GREEN[0]!
  return (
    <>
      <SRow label={<>Review rounds<Own place={place} own={own('review')} k="review_rounds" /></>} wrap>
        <Seg label="Review rounds" values={words.map((w) => w[1])} value={words.find(([x]) => x === n)![1]}
          onChange={(v) => { const to = words.find((w) => w[1] === v)![0]; if (rounds.some(([x]) => x === to)) void set(place, 'review_rounds', to) }} />
      </SRow>
      <SRow label={<>Must fix<Own place={place} own={own('must_fix')} k="must_fix" /></>} wrap>
        <Seg label="Must fix" values={must.map((w) => w[1])} value={m[1]} onChange={(v) => void set(place, 'must_fix', must.find((w) => w[1] === v)![0])} />
      </SRow>
      {/* fork #1149: round 2 and later resume the reviewer's session (on by default), or start a fresh one each round */}
      <SRow label={<>{REVIEW_CONTINUE_LABEL}<Own place={place} own={own(REVIEW_CONTINUE_KEY)} k={REVIEW_CONTINUE_KEY} /><small>{REVIEW_CONTINUE_COST}</small><small>{REVIEW_CONTINUE_RISK}</small></>} wrap>
        <Seg label={REVIEW_CONTINUE_LABEL} values={REVIEW_CONTINUE.map((w) => w[1])} value={REVIEW_CONTINUE.find(([v]) => v === (lv.reviewContinue ?? REVIEW_CONTINUE_DEFAULT))![1]}
          onChange={(v) => void set(place, REVIEW_CONTINUE_KEY, REVIEW_CONTINUE.find((w) => w[1] === v)![0])} />
      </SRow>
      <SRow label={<>When review isn’t fully green<Own place={place} own={own(NOT_GREEN_KEY)} k={NOT_GREEN_KEY} /><small>{NOT_GREEN_HINT[ng[0]]}</small></>} wrap>
        <Seg label="When review isn’t fully green" values={NOT_GREEN.map((w) => w[1])} value={ng[1]}
          onChange={(v) => void set(place, NOT_GREEN_KEY, NOT_GREEN.find((w) => w[1] === v)![0])} />
      </SRow>
    </>
  )
}

/** Ask me first for: the phrases, comma-separated in one field; saved on Enter or blur when changed, Esc puts the
 *  saved ones back. Emptying it on a repo saves "none here" over Everything's; Reset goes back to Everything's. */
export function AskFirstRow({ place, lv, own }: { place: string; lv: LevelConfig; own: (k: string) => boolean }) {
  const saved = itemsWords(lv.askFirstFor ?? [])
  const [v, setV] = useState(saved)
  const [err, setErr] = useState<string | null>(null)
  const id = useId()
  useEffect(() => { setV(saved); setErr(null) }, [saved, place])
  const save = () => {
    const items = itemsOf(v)
    if (itemsWords(items) === saved) return void setV(saved)
    if (v.split(/[\n,]/).filter((x) => x.trim()).length > ITEMS_MAX) return void setErr(`At most ${ITEMS_MAX} of them.`)
    setErr(null)
    void tryAct({ type: 'config', place, key: ASK_FIRST_KEY, value: items }, 'Saved')
  }
  const words = askFirstHint(lv.banRisk ?? BAN_DEFAULT)
  const hint = lv.review ? words : `${words} With review off, nobody checks them, so any phrase here makes every task wait for you.`
  return (
    <div className="kset af-row">
      <SRow label={<>Ask me first for<Own place={place} own={own(ASK_FIRST_KEY)} k={ASK_FIRST_KEY} /><small id={`${id}-hint`}>{hint}</small></>} wrap />
      <div className="af-fld">
        <input id={id} className="inp" name="ask-first-for" value={v} placeholder="e.g. billing, database migrations, public API…"
          autoComplete="off" spellCheck aria-label="Ask me first for, phrases separated by commas"
          aria-invalid={err ? true : undefined} aria-describedby={err ? `${id}-err ${id}-hint` : `${id}-hint`}
          onChange={(e) => { setV(e.target.value); if (err) setErr(null) }} onBlur={save}
          onKeyDown={(e) => {
            if (e.key === 'Enter') { e.preventDefault(); save() }
            if (e.key === 'Escape' && v !== saved) { e.preventDefault(); e.stopPropagation(); setV(saved); setErr(null) }
          }} />
        {err && <span className="af-err" id={`${id}-err`} role="alert"><I n="x" c="s16" />{err}</span>}
      </div>
    </div>
  )
}
