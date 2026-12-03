// dmalis/shepherdr#730 (slice 4 of The last mile): Starting's own rows on Settings › Tasks, for Everything or one repo:
// what runs in each new worktree first, what a task's agent does first and last, whether it gets a worktree, and a
// repo's base branch. The same keys the older window sets (core/settings.js NOTES and BASE: their words too); the
// service checks and keeps them (next.ts setConfig). A text field is saved on blur or Enter (a note: Cmd/Ctrl+Enter, as
// a multi-line field in Linear and GitHub), Esc puts the saved text back, and its error shows under it.
//
// Patterns followed: a labelled field under its row with the help text under the label (iOS Settings, VS Code's settings
// editor), an example as the placeholder (GitHub's repository settings).
import { useEffect, useId, useState } from 'react'
import { BASE, NOTES } from '@core/settings.js'
import type { LevelConfig } from '@shared/types.ts'
import { ADVICE, BASE_KEY, TEXT_MAX, WORKTREES_KEY, type StartText } from '@shared/task-groups.ts'
import { attempt, notice, tryAct } from './kernel.ts'
import { SRow } from './settings-rows.tsx'
import { Own } from './settings-source.tsx'
import { I, Tgl } from './ui.tsx'
import './review-rows.css'

type Note = { id: string; field: StartText; mono?: boolean; title: string; about: string; example: string }
const NOTE = (field: StartText) => (NOTES as Note[]).find((n) => n.field === field)!
const set = (place: string, key: string, value: unknown) => tryAct({ type: 'config', place, key, value }, 'Saved')
const VALUE: Record<StartText, keyof LevelConfig> = { setup: 'setup', start_notes: 'startNotes', finish_notes: 'finishNotes' }

/** the rows in Starting's order after the task agent: the command first, then the agent's own first and last steps */
export function StartRows({ place, lv, own }: { place: string; lv: LevelConfig; own: (k: string) => boolean }) {
  const repo = place.startsWith('repo:')
  return (
    <>
      <SRow label={<>Worktrees<Own place={place} own={own(WORKTREES_KEY)} k={WORKTREES_KEY} /><small>In a git repo, each task gets its own worktree and branch.</small></>}>
        <Tgl label="Worktrees" on={lv.worktrees !== false} onChange={(v) => void set(place, WORKTREES_KEY, v)} />
      </SRow>
      {repo && lv.worktrees !== false && (
        <TextRow place={place} k={BASE_KEY} title={BASE.title} about={BASE.about} saved={lv.base ?? ''} own={own(BASE_KEY)} mono
          placeholder={BASE.empty('')} label={`${BASE.title}, empty for the folder’s current branch`} />
      )}
      {(['setup', 'start_notes', 'finish_notes'] as const).map((f) => {
        const n = NOTE(f)
        return <TextRow key={f} place={place} k={f} title={n.title} about={ADVICE[f] ? `${n.about} ${ADVICE[f]}` : n.about} saved={String(lv[VALUE[f]] ?? '')} own={own(f)} mono={n.mono} multi={!n.mono}
          placeholder={`e.g. ${n.example}`} label={n.title} />
      })}
    </>
  )
}

/** one text setting: its row (label, source, help) and the field under it. Emptied: back to the level above's. */
function TextRow(p: { place: string; k: string; title: string; about: string; saved: string; own: boolean; mono?: boolean; multi?: boolean; placeholder: string; label: string }) {
  const [v, setV] = useState(p.saved)
  const [err, setErr] = useState<string | null>(null)
  const id = useId()
  useEffect(() => { setV(p.saved); setErr(null) }, [p.saved, p.place])
  const save = async () => {
    if (v.trim() === p.saved.trim()) return void setV(p.saved)
    if (v.length > TEXT_MAX) return void setErr(`At most ${TEXT_MAX} characters.`)
    setErr(null)
    const e = await attempt({ type: 'config', place: p.place, key: p.k, value: v.trim() ? v : null })
    if (e !== null) setErr(e); else notice('Saved', { tone: 'ok' })
  }
  const keys = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && (!p.multi || e.metaKey || e.ctrlKey)) { e.preventDefault(); void save() }
    if (e.key === 'Escape' && v !== p.saved) { e.preventDefault(); e.stopPropagation(); setV(p.saved); setErr(null) }
  }
  const common = {
    id, name: p.k, value: v, placeholder: p.placeholder, autoComplete: 'off', spellCheck: !p.mono, 'aria-label': p.label,
    'aria-invalid': err ? true : undefined, 'aria-describedby': err ? `${id}-err ${id}-hint` : `${id}-hint`,
    onBlur: () => void save(), onKeyDown: keys, translate: p.mono ? 'no' as const : undefined,
  }
  return (
    <div className={p.mono ? 'kset af-row af-mono' : 'kset af-row'}>
      <SRow label={<>{p.title}<Own place={p.place} own={p.own} k={p.k} /><small id={`${id}-hint`}>{p.about}</small></>} wrap />
      <div className="af-fld">
        {p.multi
          ? <textarea {...common} className="inp" rows={3} onChange={(e) => { setV(e.target.value); if (err) setErr(null) }} />
          : <input {...common} className="inp" onChange={(e) => { setV(e.target.value); if (err) setErr(null) }} />}
        {err && <span className="af-err" id={`${id}-err`} role="alert"><I n="x" c="s16" />{err}</span>}
      </div>
    </div>
  )
}
