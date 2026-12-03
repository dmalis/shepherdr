// "Project vision" on Settings › Tasks (dmalis/shepherdr#581), for Everything or one repo: which file in a project is
// its vision, where that setting comes from, and, for a repo, what Shepherdr makes of its file now. Its words and path
// check: web/shared/vision.ts; shepherdr-task does the work (mods/tasks/bin/shepherdr_task/vision.py). It sits with the other
// task settings, as Who decides does, so it still says "off" while the plugin is switched off.
//
// Patterns followed: a settings row with its source and Reset under the label (GitHub's repo settings over the
// organisation's, as every row here); a per-project switch on the row (iOS Settings, Slack's per-channel overrides); a
// text field saved on Enter or blur with its error under it, said to screen readers (VS Code's and Linear's settings
// fields, GitHub's inline form validation); a status line with an icon and words, never colour alone (GitHub's checks
// list); a read-only viewer in a dialog (GitHub's file view).
import { useEffect, useId, useState } from 'react'
import { act, openSettings, tryAct } from './kernel.ts'
import { openDialog } from './overlay.tsx'
import { SRow } from './settings-rows.tsx'
import { Own } from './settings-source.tsx'
import { Btn, I, Tgl } from './ui.tsx'
import type { IconName } from './icons.ts'
import { VisionChangesRow } from './vision-changes-row.tsx'
import type { LevelConfig, Snapshot } from '@shared/types.ts'
import {
  changedWords, kb, VISION_DEFAULT, VISION_KEY, VISION_PATH_MAX, type VisionLook, visionAssistantLine, visionLine, visionPathProblem, visionTone, type VisionTone,
} from '@shared/vision.ts'
import './vision-row.css'

const LABEL = 'Project vision'
const ICON: Record<VisionTone, IconName> = { ok: 'check', warn: 'warn', bad: 'x', quiet: 'minus' }

/** the path field: saved on Enter or blur when changed and fine, its problem said under it; Esc puts the saved one back */
function PathField({ place, value, off }: { place: string; value: string; off: boolean }) {
  const [v, setV] = useState(value)
  const [err, setErr] = useState<string | null>(null)
  const id = useId()
  useEffect(() => { setV(value); setErr(null) }, [value, place])
  const save = () => {
    const next = v.trim()
    if (next === value) return void setV(value)
    const p = visionPathProblem(next)
    setErr(p)
    if (!p) void tryAct({ type: 'config', place, key: VISION_KEY, value: next }, 'Saved')
  }
  return (
    <div className="vis-fld">
      <input id={id} className="inp" name="vision-path" translate="no" value={v} maxLength={VISION_PATH_MAX} placeholder={VISION_DEFAULT} disabled={off}
        autoComplete="off" autoCapitalize="off" autoCorrect="off" spellCheck={false} aria-label="Vision file, a path inside the project"
        aria-invalid={err ? true : undefined} aria-describedby={err ? `${id}-err` : undefined}
        onChange={(e) => { setV(e.target.value); if (err) setErr(null) }} onBlur={save}
        onKeyDown={(e) => {
          if (e.key === 'Enter') { e.preventDefault(); save() }
          if (e.key === 'Escape' && v !== value) { e.preventDefault(); e.stopPropagation(); setV(value); setErr(null) }
        }} />
      {err && <span className="vis-err" id={`${id}-err`} role="alert"><I n="x" c="s16" />{err}</span>}
    </div>
  )
}

/** the file's text, read only, in a dialog: a repo's now, or the copy a task kept from its start */
export function openVision(ask: { repo: string } | { task: string }, title: string) {
  openDialog((close) => <VisionText ask={ask} title={title} close={close} />, { wide: true, label: title })
}

function VisionText({ ask, title, close }: { ask: { repo: string } | { task: string }; title: string; close: () => void }) {
  const [look, setLook] = useState<VisionLook | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    let live = true
    act<{ look?: VisionLook; error?: string }>({ type: 'vision', ...ask, text: true })
      .then((r) => live && (r.look ? setLook(r.look) : setErr(r.error ?? 'Its text couldn’t be read.')))
      .catch((e) => live && setErr((e as Error).message))
    return () => { live = false }
  }, [JSON.stringify(ask)])
  const meta = look && [look.bytes ? kb(look.bytes) : '', 'task' in ask ? 'as it was when the task started' : look.changed ? changedWords(look.changed) : ''].filter(Boolean).join(' · ')
  return (
    <>
      <h2>{title}</h2>
      {meta && <p className="hint">{meta}</p>}
      {err ? <p className="vis-err" role="alert"><I n="warn" c="s16" />{err}</p>
        : look?.text ? <pre className="vis-text" translate="no" tabIndex={0} aria-label={`${title}, read only`}>{look.text}</pre>
        : look ? <p className="hint">{visionLine(look)}</p>
        : <p className="hint" role="status">Reading…</p>}
      <div className="acts"><Btn onClick={close}>Close</Btn></div>
    </>
  )
}

/** a repo's file now: read again when its path or the setting changes, and on Try again; "Can't check right now"
 *  rather than an old answer */
function useLook(repo: string, key: string, skip: boolean) {
  const [look, setLook] = useState<VisionLook | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [n, setN] = useState(0)
  useEffect(() => {
    let live = true
    if (skip) return   // off: nothing to ask
    setLook(null)
    setErr(null)
    act<{ ok?: boolean; error?: string; look?: VisionLook }>({ type: 'vision', repo })
      .then((r) => { if (!live) return; if (r.look) setLook(r.look); else setErr(r.error ?? '') })
      .catch((e) => { if (live) setErr((e as Error).message) })
    return () => { live = false }
  }, [repo, key, n, skip])
  return { look, err, again: () => setN((x) => x + 1) }
}

function StateLine({ repo, name, path, pluginOn, offHere, place }: { repo: string; name: string; path: string; pluginOn: boolean; offHere: boolean; place: string }) {
  const { look, err, again } = useLook(repo, path, !pluginOn || offHere)
  // off: said at once, nothing to read
  if (!pluginOn || offHere) {
    const l: VisionLook = { state: 'off', path, ...(pluginOn ? { here: true as const } : {}) }
    return (
      <div className="vis-state" data-tone="quiet">
        <span className="vis-line" role="status"><I n="minus" c="s16" /><span>{visionLine(l)}</span></span>
        {pluginOn ? <Btn small onClick={() => void tryAct({ type: 'config', place, key: VISION_KEY, value: null }, 'Turned on')}>Turn on</Btn>
          : <Btn small onClick={() => openSettings('all', 'Plugins')}>Open Plugins</Btn>}
      </div>
    )
  }
  if (err !== null) {
    return (
      <div className="vis-state" data-tone="warn">
        <span className="vis-line" role="status"><I n="warn" c="s16" /><span>Can’t check right now{err ? <small>{err}</small> : null}</span></span>
        <Btn small onClick={again}>Try again</Btn>
      </div>
    )
  }
  if (!look) return <div className="vis-state" data-tone="quiet" aria-busy="true"><span className="vis-line" role="status"><I n="working" c="s16" /><span>Checking {path}…</span></span></div>
  const tone = visionTone(look)
  const meta = look.state === 'used' ? [look.bytes ? kb(look.bytes) : '', look.changed ? changedWords(look.changed) : ''].filter(Boolean).join(' · ') : ''
  return (
    <div className="vis-state" data-tone={tone}>
      <span className="vis-line" role="status">
        <I n={ICON[tone]} c="s16" />
        <span>{visionLine(look)}{meta && <small>{meta}</small>}{visionAssistantLine(look) && <small>{visionAssistantLine(look)}</small>}</span>
      </span>
      {look.state === 'used' && <Btn small onClick={() => openVision({ repo }, `${name}: ${look.path}`)}>Read</Btn>}
    </div>
  )
}

/** where the value comes from, for Everything's row: Shepherdr's default, or set here with Reset */
function EverythingSource({ set }: { set: boolean }) {
  return set ? (
    <small>Set here · <span className="lk" role="button" tabIndex={0} onClick={() => void tryAct({ type: 'config', place: 'all', key: VISION_KEY, value: null })}
      onKeyDown={(e) => e.key === 'Enter' && void tryAct({ type: 'config', place: 'all', key: VISION_KEY, value: null })}>Reset</span></small>
  ) : <small>Shepherdr’s default</small>
}

/** the row at `place` ('all' or 'repo:<key>'), Starting's (slice 4: Changes to the vision file is Landing's, VisionChangesHere) */
export function VisionRow({ snap, place, lv, own }: { snap: Snapshot; place: string; lv: LevelConfig; own: (k: string) => boolean }) {
  const pluginOn = snap.config?.plugins.find((p) => p.id === 'vision')?.on !== false
  const repo = place.startsWith('repo:') ? snap.config?.repos?.find((r) => r.key === place.slice(5)) : undefined
  const offHere = lv.vision === false
  const inherited = snap.config?.all.vision
  const path = typeof lv.vision === 'string' ? lv.vision : typeof inherited === 'string' ? inherited : VISION_DEFAULT
  const all = place === 'all'
  return (
    <>
    <div className="kset vis-row">
      <SRow label={<>{LABEL}{all ? <EverythingSource set={path !== VISION_DEFAULT} /> : <Own place={place} own={own(VISION_KEY)} k={VISION_KEY} />}
        <small>{all ? (pluginOn ? 'The file in each project that says what it’s for. Every new task’s agents get it; your words still win.' : 'Project vision is off.') : 'A path inside this project. A monorepo points it at its part’s file.'}</small></>} wrap>
        {/* on: back to Everything's, unless an older machine setting would keep it off (dmalis/shepherdr#640): then
            the path as this repo's own */}
        {repo && pluginOn && <Tgl label={`${LABEL} for ${repo.name}`} on={!offHere} onChange={(on) => void tryAct({ type: 'config', place, key: VISION_KEY, value: !on ? false : own(VISION_KEY) && !repo.older?.includes(VISION_KEY) ? null : path })} />}
        {all && !pluginOn && <Btn small onClick={() => openSettings('all', 'Plugins')}>Open Plugins</Btn>}
      </SRow>
      <PathField place={place} value={path} off={!pluginOn || offHere} />
      {repo && <StateLine repo={repo.key} name={repo.name} path={path} pluginOn={pluginOn} offHere={offHere} place={place} />}
    </div>
    </>
  )
}

/** fork #616, Landing's (slice 4): whether a change to the vision file waits for your Accept; with the vision off, nothing
 *  is held, so no row */
export function VisionChangesHere({ snap, place, lv, own }: { snap: Snapshot; place: string; lv: LevelConfig; own: (k: string) => boolean }) {
  return visionChangesShown(snap, lv) ? <VisionChangesRow place={place} lv={lv} own={own} /> : null
}

/** whether a level shows Changes to the vision file: the vision plugin on and the level's vision not off (Settings'
 *  search offers the row only then, #995) */
export function visionChangesShown(snap: Snapshot, lv: Pick<LevelConfig, 'vision'> | undefined): boolean {
  return snap.config?.plugins.find((p) => p.id === 'vision')?.on !== false && lv?.vision !== false
}
