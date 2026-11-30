// Under an artifact's page: your answers from it and your notes on it, each until its agent has it (answers.ts). One
// quiet line each, as the chat's Sent and Not sent lines under your message: what became of it, why, and its words;
// Retry and Remove on one that didn't go through.
import { I } from '@client/ui.tsx'
import type { IconName } from '@client/icons.ts'
import { lineOf, removeAnswer, retryAnswer, useAnswers, type Answer } from './answers.ts'
import './answers.css'

const ICON: Record<ReturnType<typeof lineOf>['tone'], IconName> = { mute: 'send', ok: 'check', wait: 'clock', bad: 'warn' }

function Line({ a }: { a: Answer }) {
  const l = lineOf(a)
  return (
    <li className="ans" data-tone={l.tone}>
      <span className="ani" aria-hidden="true"><I n={ICON[l.tone]} /></span>
      <span className="ant">
        <b>{l.word}</b>{l.why ? `: ${l.why}` : ''}
        <span className="anq">{a.kind === 'note' ? 'Your note' : 'Your answer'}: “{a.text}”</span>
      </span>
      {a.state === 'failed' ? (
        <span className="ana">
          <button type="button" className="lk" onClick={() => retryAnswer(a.cid)}>Retry</button>
          <button type="button" className="lk" onClick={() => removeAnswer(a.cid)}>Remove</button>
        </span>
      ) : a.state === 'held' && !a.mark ? (
        // held by an older shepherdr-artifact, which gives nothing to ask after it by: this page can't tell when it went
        <span className="ana">
          <button type="button" className="lk" onClick={() => removeAnswer(a.cid)}>Remove</button>
        </span>
      ) : null}
    </li>
  )
}

export function Answers({ artifact }: { artifact: string }) {
  const list = useAnswers(artifact)
  if (!list.length) return null
  return (
    <div aria-live="polite">
      <ul className="ansl" aria-label="Your answers from this page">
        {list.map((a) => <Line key={a.cid} a={a} />)}
      </ul>
    </div>
  )
}
