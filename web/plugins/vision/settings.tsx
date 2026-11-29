// Settings › Project vision (dmalis/shepherdr#581): which file in a project is its vision, and what Shepherdr makes of
// it. Settings › Tasks' shape: Applies to (VS Code's User / Workspace scope), then the path with "Same as Everything" or
// "Set here · Reset" under it, as GitHub's repo settings override the organisation's. The path is a text field saved on
// Enter or when it loses focus, as VS Code's and Linear's settings fields; Esc puts it back. Under it, the state of that
// repo's file now, as herdr-task reads it on the repo's own machine (service/vision.ts): a status word with an icon, as
// GitHub's checks list says passed or failed. Its code comes when Settings first shows it (web/src/later.tsx).
import { useEffect, useId, useState } from 'react'
import { act, tryAct, useSnap } from '@client/kernel.ts'
import { AppliesTo, useAppliesTo } from '@client/applies-to.tsx'
import { Own, SRow } from '@client/settings-rows.tsx'
import { Btn, I } from '@client/ui.tsx'
import type { IconName } from '@client/icons.ts'
import type { RepoConfig } from '@shared/types.ts'
import { VISION_DEFAULT, VISION_KEY, VISION_PATH_MAX, VISION_WORDS, type VisionLook, visionAbout, visionPathProblem } from '@shared/vision.ts'

/** the state's icon and tone: green when agents get it, amber when a file is there but can't be used, quiet when none */
const TONE: Record<VisionLook['state'], [IconName, string]> = {
  used: ['check', 'ok'], too_big: ['warn', 'warn'], unreadable: ['warn', 'warn'], outside: ['warn', 'warn'], missing: ['minus', 'none'], off: ['minus', 'none'],
}

/** where the path comes from, in the page's words */
const fromWords = (from: string | undefined, repo: RepoConfig, own: boolean) =>
  own ? `set for ${repo.name}` : from === 'Everywhere' ? 'set for Everything' : from && from !== 'default' && from !== 'repo' ? from : 'the default'

/** the path field: saved on Enter or blur when changed and fine; Esc puts the saved one back */
function PathField({ place, value }: { place: string; value: string }) {
  const [v, setV] = useState(value)
  const [err, setErr] = useState<string | null>(null)
  const id = useId()
  useEffect(() => { setV(value); setErr(null) }, [value, place])
  const save = () => {
    const next = v.trim()
    if (next === value) return setV(value)
    const p = visionPathProblem(next)
    setErr(p)
    if (!p) void tryAct({ type: 'config', place, key: VISION_KEY, value: next }, 'Saved')
  }
  return (
    <div className="fld vis-fld">
      <input id={id} className="inp" name="vision-path" value={v} maxLength={VISION_PATH_MAX} placeholder={VISION_DEFAULT}
        autoComplete="off" autoCapitalize="off" autoCorrect="off" spellCheck={false} aria-label="Vision file, a path inside the project"
        aria-invalid={err ? true : undefined} aria-describedby={err ? `${id}-err` : undefined}
        onChange={(e) => { setV(e.target.value); if (err) setErr(null) }} onBlur={save}
        onKeyDown={(e) => {
          if (e.key === 'Enter') { e.preventDefault(); save() }
          if (e.key === 'Escape' && v !== value) { e.preventDefault(); e.stopPropagation(); setV(value); setErr(null) }
        }} />
      {err && <span className="vis-err" id={`${id}-err`} role="alert"><I n="warn" c="s16" />{err}</span>}
    </div>
  )
}

/** one repo's file now, read again when its path or the repo changes, and on Check again */
function StateRow({ repo, path, own }: { repo: RepoConfig; path: string; own: boolean }) {
  const [look, setLook] = useState<VisionLook | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [n, setN] = useState(0)
  useEffect(() => {
    let live = true
    setErr(null)
    act<{ ok?: boolean; error?: string; look?: VisionLook }>({ type: 'vision', repo: repo.key })
      .then((r) => { if (!live) return; if (r.look) setLook(r.look); else { setLook(null); setErr(r.error ?? 'Its file couldn’t be checked.') } })
      .catch((e) => { if (live) { setLook(null); setErr((e as Error).message) } })
    return () => { live = false }
  }, [repo.key, path, n])
  const [icon, tone]: [IconName, string] = look ? TONE[look.state] : ['minus', 'none']
  return (
    <SRow label={<>
      <span className="vis-state" data-tone={err ? 'warn' : tone} role="status" aria-live="polite">
        {err || look ? <I n={err ? 'warn' : icon} c="s16" /> : null}
        <b>{err ? 'Couldn’t check' : look ? VISION_WORDS[look.state] : 'Checking…'}</b>
        {look && <span className="vis-path">{look.path}, {fromWords(look.from, repo, own)}</span>}
      </span>
      <small>{err ?? (look ? visionAbout(look) : `Looking for ${path} in ${repo.name}.`)}</small>
    </>} wrap>
      <Btn small onClick={() => setN((x) => x + 1)} aria-label={`Check ${repo.name}’s vision file again`}>Check again</Btn>
    </SRow>
  )
}

export function VisionSettings({ place }: { place: string }) {
  const snap = useSnap()
  const repo = useAppliesTo(snap!)
  if (!snap?.config || place !== 'all') return null
  const at = repo ? `repo:${repo.key}` : 'all'
  const lv = repo ?? snap.config.all
  const own = repo ? repo.own.includes(VISION_KEY) : false
  const path = lv.vision ?? VISION_DEFAULT
  return (
    <>
      <p className="hint">
        A short file in a project that says what it’s for and what to keep. Every new task’s agents read it, the worker and its reviewer, and the space’s Shepherdr. It guides them; your words still win.
      </p>
      <AppliesTo snap={snap} repo={repo} />
      <SRow label={<>Vision file<Own place={at} own={own} k={VISION_KEY} /><small>A path inside the project. In a monorepo, point it at the part’s own file.</small></>} wrap>
        <PathField place={at} value={path} />
      </SRow>
      {repo ? <StateRow repo={repo} path={path} own={own} /> : <p className="hint">Pick a repo under Applies to to see whether its file is there and used.</p>}
    </>
  )
}
