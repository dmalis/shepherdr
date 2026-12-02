// dmalis/shepherdr#617 ("Switches are law"; docs/specs/settings-are-law.md): a change to a task's own Review, Review
// rounds, Final check, Merge or Who decides that an agent asked for. Nothing changed: it applies only when the person
// says yes here (shepherdr-task override --request <id> --yes), and No drops it. In the task's thread, where it came up,
// one card per request: what it would change and who asked, never the agent's words (those stay in shepherdr-task show).
// The pattern of GitHub's and Linear's approval requests: the change in one line, then Approve and Decline.
import { attempt } from '@client/kernel.ts'
import { ActBtn, ActError, useCardActs } from '@client/ui.tsx'
import { askWords } from '@shared/overrides.ts'
import type { OverrideAsk, Task } from '@shared/types.ts'

const whoAsked = (by: string) => (by === 'the Assistant' || by === 'assistant' ? 'Shepherdr' : by === 'its worker' ? 'Its task agent' : 'An agent')

export function OverrideAskCard({ t, r }: { t: Task; r: OverrideAsk }) {
  const acts = useCardActs(`override:${t.id}:${r.id}`, r.id)
  const answer = (yes: boolean) => () => attempt({ type: 'task-override', chat: `${t.id}/worker`, request: r.id, yes })
  return (
    <div className="card" data-card={`override:${r.id}`} data-ask="">
      <span className="t">{`Change ${askWords(r)}?`}</span>
      <span>{`${whoAsked(r.by)} asked. Nothing changes until you say yes.`}</span>
      <div className="chips">
        <ActBtn acts={acts} id="yes" chip busy="Changing…" run={answer(true)}>Change it</ActBtn>
        <ActBtn acts={acts} id="no" chip busy="Keeping it…" run={answer(false)}>Keep it</ActBtn>
      </div>
      <ActError acts={acts} />
    </div>
  )
}

/** the task thread's card list entries (web/plugins/tasks/client.tsx taskCards): one per open request */
export const overrideCards = (t: Task) =>
  (t.settings?.overrideAsks ?? []).map((r) => ({ key: `override:${r.id}`, at: r.at || undefined, after: () => true, node: <OverrideAskCard t={t} r={r} /> }))
