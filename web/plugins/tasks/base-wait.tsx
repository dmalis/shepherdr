// A task whose merge waits for its base branch (dmalis/shepherdr#730, slice 3a; shepherdr_task/main_breaks.py): main is
// red on GitHub, its newest commit is still being checked, has no checks reported yet, or couldn't be read. Its own card
// in the task, as the checks card beside it: what it waits for, that it merges by itself once that's green, and the
// failing run on GitHub (GitHub's merge box: "Merging is blocked" with the failing check's Details link; Vercel's and
// Linear's status rows). A still dot, never a spinner: nothing needs the person.
import { cx, I } from '@client/ui.tsx'
import type { Task } from '@shared/types.ts'
import { redMergeHead } from '@shared/main-breaks.ts'
import './base-wait.css'

/** the head, without the row's "Waits: " (the card itself says it waits) */
export const baseWaitHead = (line: string) => {
  const s = line.replace(/^Waits: /, '')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

export const baseWaitNext = (base: string) => `It merges by itself once ${base} is green.`

export const UNQUEUE_FAILED_LINE = 'It’s still in GitHub’s merge queue: GitHub refused to take it out. Shepherdr tries again on its next pass.'

export function BaseWaitCard({ t }: { t: Task }) {
  const w = t.baseWait
  if (!w) return null
  return (
    <div className="card bwcard" data-card={`base-wait:${t.id}`} role="status">
      <span className="t bwhead">
        <svg className={cx('i bwdot', w.state === 'red' && 'c-red')} viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="4.5" /></svg>
        {baseWaitHead(w.line)}
      </span>
      <span className="s">{baseWaitNext(w.base)}</span>
      {t.unqueueFailed && <span className="s">{UNQUEUE_FAILED_LINE}</span>}
      {w.url && (
        <a className="gh lk" href={w.url} target="_blank" rel="noreferrer">
          See the failing run{w.check ? ` (${w.check})` : ''}<I n="ext" />
        </a>
      )}
    </div>
  )
}

/** merged while its base held (the person's own Accept, GitHub's admin bypass, or main's fix-forward): the record, as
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
