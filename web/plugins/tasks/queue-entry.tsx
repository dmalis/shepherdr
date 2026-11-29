// An older record's earlier merge queue entry (dmalis/shepherdr#576): a failed hand-in couldn't take a pull request out
// of GitHub's merge queue, and that record doesn't say which one, so Herdr never acts on it. Its own card in the task,
// beside any other problem (a failing check or a conflict never replaces it), until the person says they checked GitHub:
// the pattern of GitHub's and Linear's dismissable notices, one line of what to look at and one button that says it's done.
import { attempt } from '@client/kernel.ts'
import { ActBtn, ActError, I, useCardActs } from '@client/ui.tsx'
import type { Task } from '@shared/types.ts'
import { taskChat } from '@shared/view.ts'
import './queue-entry.css'

export const QUEUE_ENTRY_HEAD = 'An earlier merge queue entry may still be active'
export const QUEUE_ENTRY_LINE = "A failed hand-in couldn't take it out of GitHub's merge queue, and Shepherdr's older record doesn't say which pull request it was. Look on GitHub, then say you checked."

export function QueueEntryCard({ t }: { t: Task }) {
  const acts = useCardActs(`queue-entry:${t.id}`, t.queueUnsure ? '1' : '0')
  if (!t.queueUnsure) return null
  return (
    <div className="card qecard" data-card={`queue-entry:${t.id}`}>
      <span className="t qehead">
        <I n="warn" />
        {QUEUE_ENTRY_HEAD}
      </span>
      <span className="s">{QUEUE_ENTRY_LINE}</span>
      <div className="acts">
        <ActBtn acts={acts} id="checked" busy="Saving…" run={() => attempt({ type: 'task-queue-checked', chat: taskChat(t) })}>
          I checked GitHub
        </ActBtn>
      </div>
      <ActError acts={acts} />
    </div>
  )
}
