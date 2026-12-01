// A task at work whose reviewer waits for the person's word (dmalis/shepherdr#741): refused, maybe by its provider,
// ended without a verdict, never confirmed its start, or can't run here. Herdr never starts it again on its own. The
// card says what happened, with how an empty end ended (#775), and the person's own Try again: the pattern of GitHub
// Actions' "Re-run failed jobs" on a failed run (one button for one reviewer, one per reviewer when several). Each tap
// goes through the service, which runs shepherdr-task as the person; from an agent's terminal review-retry refuses. A
// retry is never words an agent passes on (dmalis/shepherdr#750): the person's own tap here, or their own
// `reviewed --go-ahead` in their own terminal.
import { attempt } from '@client/kernel.ts'
import { ActBtn, ActError, I, useCardActs } from '@client/ui.tsx'
import type { Task } from '@shared/types.ts'
import { taskChat } from '@shared/view.ts'
import './reviewer-held.css'

export const HELD_HEAD = (n: number) => (n === 1 ? 'A reviewer waits for your word' : `${n} reviewers wait for your word`)
export const HELD_NEXT = "Shepherdr doesn't start it again on its own. Try again here, or answer its agent to go on without it."
export const RETRY = (who: string | null) => (who ? `Try ${who} again` : 'Try again')

export function ReviewerHeldCard({ t }: { t: Task }) {
  const h = t.reviewerHeld
  const acts = useCardActs(`reviewer-held:${t.id}`, (h ?? []).map((x) => x.agent ?? x.who).join(','))
  if (!h?.length) return null
  const can = h.filter((x) => x.agent)
  return (
    <div className="card rhcard" data-card={`reviewer-held:${t.id}`}>
      <span className="t rhhead">
        <I n="warn" />
        {HELD_HEAD(h.length)}
      </span>
      <ul role="list" className="rhrows" aria-label="Reviewers that wait">
        {h.map((x, i) => (
          <li key={i + ':' + x.who}>
            <b>{x.who}</b>: {x.why.replace(/[.\s]+$/, '')}.
            {x.exit ? <span className="rhexit">{x.exit.replace(/[.\s]+$/, '')}.</span> : null}
          </li>
        ))}
      </ul>
      <span className="s">{HELD_NEXT}</span>
      {can.length ? (
        <div className="acts">
          {can.map((x) => (
            <ActBtn
              key={x.agent}
              acts={acts}
              id={`retry:${x.agent}`}
              busy="Starting…"
              run={() => attempt({ type: 'task-reviewer-retry', chat: taskChat(t), reviewer: x.agent })}
            >
              {RETRY(h.length > 1 ? x.who : null)}
            </ActBtn>
          ))}
        </div>
      ) : null}
      <ActError acts={acts} />
    </div>
  )
}
