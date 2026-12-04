// Layer 17a: the Preset row at the top of Settings › Tasks, for Everything or one repo (docs/specs/layers/17a-presets.md).
// A plain row: the preset this level reads and its source, and picking the other one shows what it changes before
// Apply, as macOS's and GitHub's "this will change…" confirmations do; Undo in the notice after, as Gmail's and
// Linear's. The layout, sections and search are SD-825's (#995).
import { useState } from 'react'
import type { LevelConfig } from '@shared/types.ts'
import { declaredDefault, declaredRow, isAdvice, PRESET_GATES, presets, presetValues, valueWords } from '@shared/settings-schema.ts'
import { tryAct } from './kernel.ts'
import { SRow } from './settings-rows.tsx'
import { Own } from './settings-source.tsx'
import { Choice as Seg } from './choice.tsx'
import { Btn } from './ui.tsx'

const KEY = 'preset'
// a preset's key, as the level holds it, and its own id there (next.ts levelOf)
const MERGE_FILE: Record<string, string> = { done: 'ask', now: 'auto' }
const NOW: Record<string, [(lv: LevelConfig) => unknown, string]> = {
  'tasks.review_rounds': [(lv) => lv.rounds ?? 0, 'review'],
  'tasks.must_fix': [(lv) => lv.mustFix, 'must_fix'],
  'tasks.review_not_green': [(lv) => lv.reviewNotGreen, 'review_not_green'],
  'tasks.proof': [(lv) => lv.proof, 'proof'],
  'tasks.merge': [(lv) => MERGE_FILE[lv.merge] ?? lv.merge, 'merge'],
  'tasks.main_breaks': [(lv) => lv.mainBreaks, 'main_breaks'],
  'tasks.ban_risk': [(lv) => lv.banRisk, 'ban_risk'],
  'tasks.vision_changes': [(lv) => lv.visionChanges, 'vision_changes'],
}

const words = (key: string, v: unknown) => key === 'tasks.review_rounds' ? (v ? `${v} rounds` : 'Off') : valueWords(key, v as string | number | boolean)

/** what Apply would change at this level: each enforced key whose value changes, or whose own value here gives way;
 *  and the preset's advice, which Shepherdr doesn't enforce (a repo's own rule, its AGENTS.md's deploy too, wins) */
export function preview(lv: LevelConfig, own: (k: string) => boolean, id: string): { changes: string[]; advice: string[] } {
  const changes: string[] = [], advice: string[] = []
  for (const [key, v] of Object.entries(presetValues(id))) {
    const label = declaredRow(key)?.label ?? key
    if (isAdvice(key)) { advice.push(`${label}: ${words(key, v)}`); continue }
    const at = NOW[key]
    if (!at) continue
    const now = at[0](lv) ?? declaredDefault(key)
    const mine = own(at[1])
    // an approval gate set here or at a level below keeps its value: any explicit value wins over a preset, as Apply
    // reads it (service/next.ts withGates)
    if (PRESET_GATES.includes(key) && (mine || lv.gatesSet?.includes(key))) continue
    if (now !== v || mine) changes.push(`${label}: ${now === v ? words(key, v) : `${words(key, now)} → ${words(key, v)}`}${mine ? ' (your value here gives way)' : ''}`)
  }
  return { changes, advice }
}

/** the row at `place` ('all' or 'repo:<key>') */
export function PresetRow({ place, lv, own }: { place: string; lv: LevelConfig; own: (k: string) => boolean }) {
  const all = presets()
  const now = all.find((p) => p.id === lv.preset) ?? all[0]!
  const [want, setWant] = useState<string | null>(null)
  const next = want ? all.find((p) => p.id === want) : null
  const shown = next ? preview(lv, own, next.id) : null
  const apply = () => {
    if (!next) return
    const id = next.id
    setWant(null)
    void tryAct({ type: 'config', place, key: KEY, value: { id, apply: true } }, (r) => {
      const undo = r.undo as Record<string, unknown> | undefined
      return {
        text: `${next.label} applied.`, tone: 'ok',
        ...(undo ? { act: { label: 'Undo', run: () => void tryAct({ type: 'config', place, key: KEY, value: { undo } }, 'Put back as it was.') } } : {}),
      }
    })
  }
  return (
    <>
      <SRow label={<>{declaredRow('tasks.preset')?.label ?? 'Preset'}<Own place={place} own={own(KEY)} k={KEY} /><small>{(next ?? now).about}</small></>} wrap>
        <Seg label="Preset" values={all.map((p) => p.label)} value={(next ?? now).label}
          onChange={(label) => { const p = all.find((x) => x.label === label)!; setWant(p.id === now.id ? null : p.id) }} />
      </SRow>
      {next && shown && (
        <div className="hint" role="region" aria-label={`What ${next.label} changes`}>
          <p>{shown.changes.length ? `${next.label} changes here:` : `${next.label} changes nothing you see here.`}</p>
          {shown.changes.length > 0 && <ul>{shown.changes.map((c) => <li key={c}>{c}</li>)}</ul>}
          {shown.advice.length > 0 && <p>Advice, which Shepherdr doesn’t enforce yet (a repo’s own rule wins): {shown.advice.join(', ')}.</p>}
          <p>
            <Btn kind="pri" small onClick={apply}>Apply {next.label}</Btn>{' '}
            <Btn small onClick={() => setWant(null)}>Cancel</Btn>
          </p>
        </div>
      )}
    </>
  )
}
