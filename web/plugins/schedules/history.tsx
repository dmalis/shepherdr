// A schedule's History dialog: a plain list of earlier runs, newest first, each with how it ended; each opens its task.
// fork #596: it reads the schedule from what shows now, by its id, so a dialog left open through a loss says its runs
// are last known meanwhile, then shows the runs the link brings back, or that the schedule is gone.
import { openTask, useLastKnown, useSnap } from '@client/kernel.ts'
import { LAST_KNOWN, withoutLeft } from '@client/states.ts'
import { Btn, I, Row } from '@client/ui.tsx'
import { dayLabel } from '@plugins/chat/days.ts'
import { doneWords, schedulesOf, statusWord, taskLine, taskOf, tstate } from '@shared/view.ts'

const clock = (at: number) => {
  const d = new Date(at)
  return `${dayLabel(at)} ${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`
}

/** the dialog's body for the schedule `id`, named `name` when it was opened */
export function History({ id, name, close }: { id: string; name: string; close: () => void }) {
  const snap = useSnap()
  const past = useLastKnown()
  const x = snap ? schedulesOf(snap).find((s) => s.id === id) : undefined
  const runs = [...(x?.runs ?? [])].sort((a, b) => b.at - a.at)
  return (
    <>
      <h2>{x?.name ?? name}</h2>
      <p>{!x ? 'This schedule is gone, so it has no runs to show.' : past ? `${LAST_KNOWN} · earlier runs` : 'Earlier runs'}</p>
      {/* min-width 0: a long line (a reason it failed) ends in an ellipsis instead of widening the dialog */}
      {x && snap && (
        <div style={{ minWidth: 0 }}>
          {runs.map((r) => {
            const t = taskOf(snap, r.task)
            // dmalis/shepherdr#229: a run its check settled started no task
            const how = r.error ? `Did not start · ${r.error}` : r.lifted ? `Resumed by itself · ${r.lifted}` : r.checkFailed ? `Check failed · ${r.checkFailed}` : r.checked ? 'Nothing to do · checked first' : t ? (tstate(t) === 'done' || tstate(t) === 'archived' ? doneWords(t) : past ? withoutLeft(taskLine(t) || statusWord(t).word) : taskLine(t) || statusWord(t).word) : 'Done'
            return <Row key={r.at} icon={r.checkFailed ? 'warn' : 'check'} label={clock(r.at)} sub={how} end={t ? <I n="right" c="s16" /> : undefined} disabled={!t} onClick={() => { close(); if (t) openTask(t.id) }} />
          })}
          {!runs.length && <div className="empty"><span>It has not run yet.</span></div>}
        </div>
      )}
      <div className="acts"><Btn onClick={close}>Close</Btn></div>
    </>
  )
}
