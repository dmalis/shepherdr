// A task whose merge waits for its base branch (dmalis/shepherdr#730, slice 3a; shepherdr_task/main_breaks.py): main is
// red on GitHub, its newest commit is still being checked, has no checks reported yet, or couldn't be read. Its own card
// in the task, as the checks card beside it: what it waits for, that it merges by itself once that's green, and the
// failing run on GitHub (GitHub's merge box: "Merging is blocked" with the failing check's Details link; Vercel's and
// Linear's status rows). A still dot, never a spinner: nothing needs the person.
// dmalis/shepherdr#934: unless only its red base holds it and its own checks pass: then the hold names the person's
// Accept (main_breaks.hold's base_wait.accept, read through redAccept), and the card asks for it, as GitHub's merge
// box offers "Merge without waiting for requirements to be met (bypass rules)" under a red base: the decision first,
// why it waits and that it still lands by itself once the base is green, the failing run, then the one Merge button.
import { attempt } from '@client/kernel.ts'
import { ActBtn, ActError, cx, I, useCardActs } from '@client/ui.tsx'
import type { Task } from '@shared/types.ts'
import { redAccept, redMergeHead } from '@shared/main-breaks.ts'
import './base-wait.css'

/** the head, without the row's "Waits: " (the card itself says it waits) */
export const baseWaitHead = (line: string) => {
  const s = line.replace(/^Waits: /, '')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

export const baseWaitNext = (base: string) => `It merges by itself once ${base} is green.`

export const UNQUEUE_FAILED_LINE = 'It’s still in GitHub’s merge queue: GitHub refused to take it out. Shepherdr tries again on its next pass.'

/** #934: the Merge button's words, and while it goes */
export const redAcceptGo = (base: string) => `Merge into ${base}`
export const baseWaitOr = (base: string) => `Or it merges by itself once ${base} is green.`

/** pin: in its chat's pinned decision, whose row already says the decision (as the Ready card's pin) */
export function BaseWaitCard({ t, pin }: { t: Task; pin?: boolean }) {
  const w = t.baseWait
  const a = redAccept(t)
  // its button answers at once and waits until the task moves on (accepted, merging, or a new head to accept)
  const acts = useCardActs(`base-wait:${t.id}`, `${a?.head ?? ''}|${t.status ?? ''}|${t.accepting ? 'a' : ''}`)
  if (!w) return null
  const dot = <svg className={cx('i bwdot', w.state === 'red' && 'c-red')} viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="4.5" /></svg>
  const run = w.url && (
    <a className="gh lk" href={w.url} target="_blank" rel="noreferrer">
      See the failing run{w.check ? ` (${w.check})` : ''}<I n="ext" />
    </a>
  )
  if (a)
    // a card that asks: the decision first, then why it waits for you, then its button (docs/design.md, Information
    // order). No live region: it holds a button, and its row under Needs you is what tells the person
    return (
      <div className="card bwcard" data-card={`base-wait:${t.id}`}>
        {!pin && <span className="t bwhead">{dot}{a.words}</span>}
        <span className="s">{baseWaitHead(w.line)}. {baseWaitOr(w.base)}</span>
        {t.unqueueFailed && <span className="s">{UNQUEUE_FAILED_LINE}</span>}
        {run}
        <div className="acts">
          {/* the person's own Accept of the commit this card shows, into the branch it names: refused, nothing merged,
              when the task has moved on since (service/actions.ts accept, landing.card_moved) */}
          <ActBtn acts={acts} id="accept" kind="pri" busy="Merging…" run={() => attempt({ type: 'accept', task: t.id, commit: a.head, into: w.base })}>
            {redAcceptGo(w.base)}
          </ActBtn>
        </div>
        <ActError acts={acts} />
      </div>
    )
  return (
    <div className="card bwcard" data-card={`base-wait:${t.id}`} role="status">
      <span className="t bwhead">{dot}{baseWaitHead(w.line)}</span>
      <span className="s">{baseWaitNext(w.base)}</span>
      {t.unqueueFailed && <span className="s">{UNQUEUE_FAILED_LINE}</span>}
      {run}
    </div>
  )
}

/** merged while its base held (only on the person's own Accept: GitHub's admin bypass): the record, as
 *  GitHub's "merged by bypassing rules" line in its timeline, with the run that was failing */
export function RedMergeCard({ t }: { t: Task }) {
  const r = t.redMerge
  if (!r) return null
  return (
    <div className="card bwcard" data-card={`red-merge:${t.id}`}>
      <span className="t bwhead">
        <svg className={cx('i bwdot', r.state === 'red' && 'c-red')} viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="4.5" /></svg>
        {redMergeHead(r)}
      </span>
      {r.url && (
        <a className="gh lk" href={r.url} target="_blank" rel="noreferrer">
          See the run that was failing{r.check ? ` (${r.check})` : ''}<I n="ext" />
        </a>
      )}
    </div>
  )
}
