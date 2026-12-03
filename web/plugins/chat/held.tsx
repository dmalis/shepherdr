// #965: a space's chat says when its Shepherdr's messages wait behind words typed into its message box and never sent.
// The developer's own "whats the status?" sat there for an hour and held every message to that Assistant, its tasks'
// landing requests too, while nothing said so (VISION promises 1 and 2). shepherdr-task's news pass marks such an
// Assistant (news.py held_marks); the service passes it on as the space's `held`. A quiet amber card, as a stall is
// (docs/design.md, Colour: amber is waiting), at the chat's end beside its Stopped card, the way Slack and Linear say
// "message not sent" where the message is. Nothing is typed or cleared for the person: their words stay theirs.
import { useSnap, type Thread } from '@client/kernel.ts'
import { heldWords } from '@shared/needs-words.ts'
import type { Chat, Snapshot } from '@shared/types.ts'
import { day } from '../../../core/tasks.js'

/** since when this space's chat is held, or null: a task's thread, or nothing held */
export function heldSince(snap: Pick<Snapshot, 'places'> | null | undefined, thread: Pick<Thread, 'chat' | 'task'>): number | null {
  if (!snap || thread.task) return null
  const at = snap.places.find((p) => p.chat === thread.chat)?.held
  return at && at > 0 ? at : null
}

export function HeldChat({ thread }: { chat: Chat | undefined; thread: Thread }) {
  const snap = useSnap()
  const since = heldSince(snap, thread)
  if (since === null) return null
  const w = heldWords(day(since))
  return (
    <div className="card" data-card={`held:${thread.chat}`} role="status">
      <span className="t c-working">{w.title}</span>
      <span>{w.body}</span>
    </div>
  )
}
