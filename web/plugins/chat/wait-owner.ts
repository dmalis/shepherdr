import { attentionOf, holds } from '@shared/attention.ts'
import { forAssistant, waitsOnPerson, type NeedsSnap } from '@shared/needs-you.ts'

/** dmalis/shepherdr#799: is a task's live wait row in the chat the person's. A wait its Assistant answers first (a
 *  reply or attention row) is by its own wait's owner, never by something else of the task's that waits on the person:
 *  a permission there keeps its own card, and the Assistant's question stays its quiet line. Any other row, by the
 *  task (needs-you.ts waitsOnPerson), as before. */
export function rowTheirs(snap: NeedsSnap, task: string, needs: string | undefined, now = Date.now()): boolean {
  if (!needs || !forAssistant(needs)) return waitsOnPerson(snap, task, now)
  return attentionOf(snap, now).actions.some((a) => a.kind === 'wait' && a.owner === 'you' && holds(a, task))
}
