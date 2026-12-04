// Core rebuild layer 12 (docs/specs/layers/12-the-page.md), behind its switch (Settings › Plugins › Conversations and
// marks, off): the plugin's places, and only which conversations a thread shows. What it draws (views.tsx: the marks,
// the quiet lines, the answered rows on the chat's pinned bar) comes after the first screen, and only where there is something to draw,
// so the plugin costs the first screen next to nothing (its 250 kB budget, web/first-screen.ts).
import { definePlugin, type Thread } from '@client/kernel.ts'
import { laterView } from '@client/later.tsx'
import { lineOf, type PageConversation } from '@shared/marks.ts'
import type { Message, Snapshot } from '@shared/types.ts'

const Line = laterView(() => import('./views.tsx').then((m) => m.ConversationLine))
const Pins = laterView(() => import('./views.tsx').then((m) => m.AnsweredPins))
const Edge = laterView(() => import('./views.tsx').then((m) => m.MessageMarks))

/** the conversations a thread shows: a space's chat all of its space's, a task's own chat the ones about it (a
 *  hand-up's in each covered task's) */
export const mineOf = (snap: Snapshot | null, thread: Pick<Thread, 'place' | 'task'>): PageConversation[] =>
  (snap?.conversations ?? []).filter((c) => (thread.task ? c.task === thread.task.id || !!c.tasks?.includes(thread.task.id) : c.space === thread.place))

/** each conversation at its last move; its view draws its quiet line, or nothing when it is a card or pinned. A
 *  space's chat says first how many the read left out (#634: older settled ones past its limit), never a silent cut */
export function conversationCards(snap: Snapshot, thread: Thread) {
  const mine = mineOf(snap, thread)
  const cards = mine.map((c) => ({ key: `cv:${c.id}`, at: c.messages.at(-1)!.at, after: () => true, node: <Line c={c} snap={snap} /> }))
  const n = snap.conversationsLeftOut?.[thread.place] ?? 0
  if (!n || thread.task) return cards
  const at = Math.min(...mine.map((c) => c.messages[0]!.at)) - 1
  return [{ key: 'cv:left-out', at: Number.isFinite(at) ? at : 0, after: () => true, node: <p className="fold quiet" data-left-out={n}>{leftOutWords(n)}</p> }, ...cards]
}
export const leftOutWords = (n: number) => `${n} older conversation${n === 1 ? '' : 's'} not shown`

/** the developer's answers still on their way to their askers (lineOf: pinned): each stays on the chat's pinned bar,
 *  quiet, until its asker has it (docs/specs/ui-rebuild.md slice 2, "An answered item") */
export const answeredCount = (snap: Snapshot, thread: Pick<Thread, 'place' | 'task'>) => mineOf(snap, thread).filter((c) => lineOf(c, String).show === 'pinned').length

function EdgeHere({ msg }: { msg: Message }) {
  return msg.delivery && msg.who === 'you' ? <Edge msg={msg} /> : null
}

export default definePlugin({
  name: 'conversations',
  setup(reg) {
    reg.chatCards.push({ order: 60, cards: conversationCards })
    reg.pinned.push({ order: 10, count: answeredCount, View: Pins })
    reg.messageEdge.push({ order: 90, View: EdgeHere })
  },
})
