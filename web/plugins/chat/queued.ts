// Messages held for the agent's turn (#1560): sent with Ctrl/Cmd+Enter, or a long press on Send on a phone, while it
// works. Shepherdr keeps them (service/actions.ts `held`) and sends them once it is free; until then each is a row over
// the box with Send now, Edit and Remove, so a wrong one can still be fixed or taken back.
import type { Chat, Question } from '@shared/types.ts'
import type { Outgoing } from '@client/outbox.ts'
import { deliveryOf, markWords, ticksOf, type PageConversation } from '@shared/marks.ts'

/** one held for its turn, for the answer to its agent's question (dmalis/shepherdr#59), or a new Assistant's first
 *  message for it to be ready (layer 7), not one that failed or is
 *  not yet confirmed (dmalis/shepherdr#598: it shows in the chat with its line) */
export const isHeld = (o: Outgoing) => o.state !== 'failed' && o.state !== 'unsure' && (!!o.hold || o.waitsFor === 'turn' || o.waitsFor === 'answer' || o.waitsFor === 'start')

/** this chat's held ones, oldest first, until the chat has them (they went in) */
export function heldOf(outbox: Outgoing[], key: string, chat?: Chat): Outgoing[] {
  return outbox.filter((o) => o.chat === key && isHeld(o) && !chat?.messages.some((m) => m.cid === o.cid))
}

/** 12d (switch Conversations and marks): a held row's line, from its record in the store (why it waits, the marks'
 *  own words); Queued while the store has none (the switch off, or not read yet) */
export function queuedWords(o: Outgoing, conversations: PageConversation[] | undefined, key: string): string {
  const d = deliveryOf(conversations, o.cid, key)
  return d ? markWords(ticksOf(d)) : 'Queued'
}

/** Edit on a held one: its words back in the box, above what is typed there now */
export const editedDraft = (held: string, now: string) => (now.trim() ? `${held}\n\n${now}` : held)

/** a question this chat's own agent asks with quick answers and room for your own (not a permission, a plan, or a
 *  worker's question copied here): while one is open, the box says to answer it first */
export function ownAsk(chat?: Chat): Question | undefined {
  for (let i = (chat?.messages.length ?? 0) - 1; i >= 0; i--) {
    const q = chat!.messages[i]!.question
    if (q && q.other && !q.queued && !q.by && q.sent === undefined && !q.closed) return q
  }
  return undefined
}
