// dmalis/shepherdr#1147: what each role's Claude Code agent starts without, as three Settings rows: "Task agents start
// without" (Tasks › Starting) and "Command output in context" (Tasks › Working), Everything's or a repo's, and "Chats
// start without" (Agents), Everything's or a space's. The lists are one entry per line, saved on blur (Cmd/Ctrl+Enter
// saves too, Esc puts the saved ones back); an entry that is wrong says which, under the field. shepherdr-task applies
// them at each start (mods/tasks/bin/shepherdr_task/starts_without.py); words and parsing: web/shared/starts-without.ts.
//
// Patterns followed: a text field saved on blur with its error under it (VS Code's and Linear's settings fields, as
// Ask me first for), a segmented choice with what it does under the label (iOS Settings, as Merge).
import { useEffect, useId, useState } from 'react'
import type { LevelConfig, Snapshot } from '@shared/types.ts'
import {
  CHATS_DEFAULT, CHATS_HINT, CHATS_KEY, CHATS_LABEL, COMMAND_OUTPUT_CHOICES, COMMAND_OUTPUT_DEFAULT, COMMAND_OUTPUT_HINT, COMMAND_OUTPUT_KEY,
  COMMAND_OUTPUT_LABEL, entriesOf, STARTS_WITHOUT_HINT, STARTS_WITHOUT_KEY, STARTS_WITHOUT_LABEL,
} from '@shared/starts-without.ts'
import { tryAct } from './kernel.ts'
import { SRow } from './settings-rows.tsx'
import { Own } from './settings-source.tsx'
import { Choice as Seg } from './choice.tsx'
import { I } from './ui.tsx'
import './review-rows.css'

function EntriesRow({ label, hint, saved, own, place, k, save }: {
  label: string; hint: string; saved: string[]; own: boolean; place: string; k: string; save: (value: string[]) => void
}) {
  const shown = saved.join('\n')
  const [v, setV] = useState(shown)
  const [err, setErr] = useState<string | null>(null)
  const id = useId()
  useEffect(() => { setV(shown); setErr(null) }, [shown, place])
  const commit = () => {
    let items: string[]
    try { items = entriesOf(v) } catch (e) { return void setErr(e instanceof Error ? e.message : 'Not a list of entries.') }
    setErr(null)
    if (items.join('\n') === shown) return void setV(shown)
    save(items)
  }
  return (
    <div className="kset af-row">
      <SRow label={<>{label}<Own place={place} own={own} k={k} /><small id={`${id}-hint`}>{hint}</small></>} wrap />
      <div className="af-fld">
        <textarea id={id} className="inp" name={k} value={v} rows={Math.min(8, Math.max(3, v.split('\n').length))} placeholder="name-only:loop"
          autoComplete="off" spellCheck={false} aria-label={`${label}, one entry per line`}
          aria-invalid={err ? true : undefined} aria-describedby={err ? `${id}-err ${id}-hint` : `${id}-hint`}
          onChange={(e) => { setV(e.target.value); if (err) setErr(null) }} onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); commit() }
            if (e.key === 'Escape' && v !== shown) { e.preventDefault(); e.stopPropagation(); setV(shown); setErr(null) }
          }} />
        {err && <span className="af-err" id={`${id}-err`} role="alert"><I n="x" c="s16" />{err}</span>}
      </div>
    </div>
  )
}

/** Task agents start without, at `place` ('all' or 'repo:<key>') */
export function StartsWithoutRow({ place, lv, own }: { place: string; lv: LevelConfig; own: (k: string) => boolean }) {
  return <EntriesRow label={STARTS_WITHOUT_LABEL} hint={STARTS_WITHOUT_HINT} saved={lv.startsWithout ?? []} own={own(STARTS_WITHOUT_KEY)} place={place}
    k={STARTS_WITHOUT_KEY} save={(value) => void tryAct({ type: 'config', place, key: STARTS_WITHOUT_KEY, value }, 'Saved')} />
}

/** Command output in context, at `place` ('all' or 'repo:<key>') */
export function CommandOutputRow({ place, lv, own }: { place: string; lv: LevelConfig; own: (k: string) => boolean }) {
  const n = lv.commandOutput ?? COMMAND_OUTPUT_DEFAULT
  const words = COMMAND_OUTPUT_CHOICES.some(([x]) => x === n) ? COMMAND_OUTPUT_CHOICES : [...COMMAND_OUTPUT_CHOICES, [n, n.toLocaleString('en')] as [number, string]]
  return (
    <SRow label={<>{COMMAND_OUTPUT_LABEL}<Own place={place} own={own(COMMAND_OUTPUT_KEY)} k={COMMAND_OUTPUT_KEY} /><small>{COMMAND_OUTPUT_HINT}</small></>} wrap>
      <Seg label={COMMAND_OUTPUT_LABEL} values={words.map((w) => w[1])} value={words.find(([x]) => x === n)![1]}
        onChange={(v) => void tryAct({ type: 'config', place, key: COMMAND_OUTPUT_KEY, value: words.find((w) => w[1] === v)![0] })} />
    </SRow>
  )
}

/** Chats start without, at `place` ('all' or a space's id); a repo has none of its own */
export function ChatsStartWithoutRow({ snap, place }: { snap: Snapshot; place: string }) {
  if (!snap.config || place.startsWith('repo:')) return null
  const c = snap.config.chatsStartWithout ?? { all: CHATS_DEFAULT, spaces: {} }
  const own = place !== 'all' && Array.isArray(c.spaces[place])
  return <EntriesRow label={CHATS_LABEL} hint={CHATS_HINT} saved={own ? c.spaces[place]! : c.all} own={own} place={place}
    k={CHATS_KEY} save={(value) => void tryAct({ type: 'config', place, key: CHATS_KEY, value }, 'Saved')} />
}
