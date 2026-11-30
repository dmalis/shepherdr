// dmalis/shepherdr#274: a merge an agent asked for, on a task that waits for you (herdr_task/merge_ask.py). Nothing
// merged: Merge is your own Accept, with the pair its Ready card shows (herdr-task accept), and Not now drops the request
// (herdr-task override --request <id> --no). In the task's thread, beside its Ready card. The pattern of GitHub's and
// Linear's approval requests, as the settings request beside it (override-ask.tsx): the ask in one line, then the two.
import { attempt } from '@client/kernel.ts'
import { ActBtn, ActError, useCardActs } from '@client/ui.tsx'
import { askerWords, type MergeAsk } from '@shared/merge-ask.ts'
import type { Task } from '@shared/types.ts'
import { acceptPair } from '@shared/vision-changes.ts'

export function MergeAskCard({ t, r }: { t: Task; r: MergeAsk }) {
  const acts = useCardActs(`merge-ask:${t.id}:${r.id}`, r.id)
  return (
    <div className="card" data-card={`merge-ask:${r.id}`} data-ask="">
      <span className="t">{t.name ? `Merge ${t.name}?` : 'Merge it?'}</span>
      <span>{`${askerWords(r.by)} asked. Nothing merges until you say yes.`}</span>
      <div className="chips">
        <ActBtn acts={acts} id="yes" chip busy="Merging…" run={() => attempt({ type: 'accept', task: t.id, ...acceptPair(t) })}>Merge</ActBtn>
        <ActBtn acts={acts} id="no" chip busy="Keeping it…" run={() => attempt({ type: 'task-override', chat: `${t.id}/worker`, request: r.id, yes: false })}>Not now</ActBtn>
      </div>
      <ActError acts={acts} />
    </div>
  )
}

/** the task thread's card list entry (web/plugins/tasks/client.tsx taskCards): its open request, while it is Ready */
export const mergeAskCards = (t: Task) =>
  t.mergeAsk && t.status === 'ready' ? [{ key: `merge-ask:${t.mergeAsk.id}`, at: t.mergeAsk.at || undefined, after: () => true, node: <MergeAskCard t={t} r={t.mergeAsk} /> }] : []
