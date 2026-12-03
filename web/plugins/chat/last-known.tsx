// fork #596: a chat shown from before the link went, not live (kernel.ts chatLastKnown): its question stays readable as
// history, with no answer buttons and no hints that it waits, and its working sign is one still line that says it is
// last known (no bouncing dots, no Stop), until the link gives the chat again. An ask kept from a conversation no agent
// goes on with (past.ts) reads the same way, saying it no longer waits.
import type { Question, SecretAsk } from '@shared/types.ts'
import { LAST_KNOWN } from '@client/states.ts'
import { DecisionCard, Options } from '@client/decision-card.tsx'

/** why it can't be answered here: the link is gone (it can be once it is back), or it is kept from before */
export type PastWhy = 'lost' | 'kept'
const WHY: Record<PastWhy, string> = {
  lost: `${LAST_KNOWN} · it can be answered once Shepherdr is back`,
  kept: 'Asked earlier · nothing waits on it now',
}

/** a question as last shown: everything its live card said (who asks, why, the prompt it came from, each choice and
 *  what it does), kept to read, with nothing to press: the decision card read only, its why first */
export function PastQuestion({ q, why = 'lost', who, since }: { q: Question; why?: PastWhy; who?: string; since?: number }) {
  const parts = q.parts?.length ? q.parts : [{ title: q.title, choices: q.choices }]
  const one = parts.length === 1
  const opts = (p: (typeof parts)[number]) => p.choices.map((c, j) => ({ id: `c${j}`, label: c.label, ...(c.description ? { changes: c.description } : {}), ...(c.recommended ? { recommended: true } : {}) }))
  return (
    <DecisionCard id={q.id} kind={q.command !== undefined || q.trust || q.login ? 'prompt' : 'question'} readOnly={WHY[why]} who={who} since={since}
      title={(one ? parts[0]!.title : q.title) || q.title || undefined} why={q.why} options={one ? opts(parts[0]!) : undefined} data={{ 'data-past': '' }} className="past">
      {q.asks && <span className="s">{q.asks}</span>}
      {/* a sign-in: who asks and how it is done; a folder's trust: the folder, what waits, what trusting allows */}
      {q.login && <span className="s">{q.login.cli}: {q.login.how}</span>}
      {q.trust && (
        <>
          {q.trust.folder && <code className="qt">{q.trust.folder}</code>}
          <span className="s">{q.trust.waits}</span>
          <span className="s">{q.trust.allows}</span>
        </>
      )}
      {q.command !== undefined && <code className="qt">{q.command}</code>}
      {q.screen && <pre className="qt pastscr">{q.screen}</pre>}
      {!one && parts.map((p, i) => (
        <div key={i} className="pastq">
          {p.title && <span className="t">{p.title}</span>}
          {p.choices.length > 0 && <Options options={opts(p)} several={false} readOnly />}
        </div>
      ))}
      {q.plan && <p className="pastp">{q.plan}</p>}
    </DecisionCard>
  )
}

/** a request for a secret as last shown: its name and why, with no box to paste into and nothing to save or decline */
export function PastSecret({ ask, why = 'lost' }: { ask: SecretAsk; why?: PastWhy }) {
  return (
    <div className="card past" data-card={ask.id} data-past="">
      <span className="s">{WHY[why]}</span>
      <span className="t">A secret: {ask.name}</span>
      {ask.why && <span className="s">{ask.why}</span>}
    </div>
  )
}

/** the working sign as last known: a still, quiet line in words (as the background note), no live region of its own:
 *  the loss is said once by the app's region */
export function StillWork({ step }: { step: string }) {
  return <p className="bgnote" data-past="">{LAST_KNOWN} · {step || 'Working'}</p>
}
