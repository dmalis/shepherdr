// fork #596: a chat shown from before the link went, not live (kernel.ts chatLastKnown): its question stays readable as
// history, with no answer buttons and no hints that it waits, and its working sign is one still line that says it is
// last known (no bouncing dots, no Stop), until the link gives the chat again.
import type { Question } from '@shared/types.ts'
import { LAST_KNOWN } from '@client/states.ts'

/** a question as last shown: its words and choices, kept to read; answered once Shepherdr is back */
export function PastQuestion({ q }: { q: Question }) {
  const parts = q.parts?.length ? q.parts : [{ title: q.title, choices: q.choices }]
  return (
    <div className="card past" data-card={q.id} data-past="">
      <span className="s">{LAST_KNOWN} · it can be answered once Shepherdr is back</span>
      {parts.map((p, i) => (
        <div key={i} className="pastq">
          {/* its words, as the bubble over a live card would say them (the chat leaves that bubble out meanwhile) */}
          {(p.title || (!i && q.title)) && <span className="t">{p.title || q.title}</span>}
          {i === 0 && q.command !== undefined && <code className="qt">{q.command}</code>}
          {p.choices.length > 0 && (
            <ul className="pastc">
              {p.choices.map((c, j) => <li key={j}>{c.label}</li>)}
            </ul>
          )}
        </div>
      ))}
      {q.plan && <p className="pastp">{q.plan}</p>}
    </div>
  )
}

/** the working sign as last known: a still, quiet line in words (as the background note), no live region of its own:
 *  the loss is said once by the app's region */
export function StillWork({ step }: { step: string }) {
  return <p className="bgnote" data-past="">{LAST_KNOWN} · {step || 'Working'}</p>
}
