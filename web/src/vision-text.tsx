// A project's vision file, read only, in a dialog (dmalis/shepherdr#581): a repo's now (Settings › Tasks, "Project
// vision", vision-row.tsx) or the copy a task kept from its start (the vision plugin). Its own file, so the vision
// plugin's first-screen code doesn't bring the whole Settings row with it (web/first-screen.ts). Patterns followed:
// a read-only viewer in a dialog (GitHub's file view).
import { useEffect, useState } from 'react'
import { act } from './kernel.ts'
import { openDialog } from './overlay.tsx'
import { Btn, I } from './ui.tsx'
import { changedWords, kb, type VisionLook, visionLine } from '@shared/vision.ts'
import './vision-row.css'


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
