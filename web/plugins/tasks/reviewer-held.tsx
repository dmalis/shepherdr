// A task at work whose reviewer waits for the person's word (dmalis/shepherdr#741): refused, maybe by its provider,
// ended without its findings, never confirmed its start, or can't run here. Herdr never starts it again on its own, and
// its agent asks the person what next with its question card, so this card only says what happened, in the task's own
// pane: the pattern of GitHub's merge box naming a check that needs a person, words and no button of its own. Since
// dmalis/shepherdr#750 a retry is the person's own `reviewed --go-ahead` command in their own terminal, never words
// an agent passes on: the card says so.
import { I } from '@client/ui.tsx'
import type { Task } from '@shared/types.ts'
import './reviewer-held.css'

export const HELD_HEAD = (n: number) => (n === 1 ? 'A reviewer waits for your word' : `${n} reviewers wait for your word`)
export const HELD_NEXT = "Shepherdr doesn't start it again on its own. Its agent asks you what next: to try again, you run the command it gives you in your own terminal."

export function ReviewerHeldCard({ t }: { t: Task }) {
  const h = t.reviewerHeld
  if (!h?.length) return null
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
          </li>
        ))}
      </ul>
      <span className="s">{HELD_NEXT}</span>
    </div>
  )
}
