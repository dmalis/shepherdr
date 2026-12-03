// Core rebuild layer 12 (docs/specs/layers/12-the-page.md), behind its switch (Settings › Plugins › Conversations and
// marks, off): the plugin's places, and only which conversations a thread shows. What it draws (views.tsx: the marks,
// the quiet lines, the pinned answered card) comes after the first screen, and only where there is something to draw,
// so the plugin costs the first screen next to nothing (its 250 kB budget, web/first-screen.ts).
import { definePlugin, useSnap, type Thread } from '@client/kernel.ts'
import { laterView } from '@client/later.tsx'
import type { PageConversation } from '@shared/marks.ts'
import type { Message, Snapshot } from '@shared/types.ts'

const Line = laterView(() => import('./views.tsx').then((m) => m.ConversationLine))
const Pins = laterView(() => import('./views.tsx').then((m) => m.AnsweredPins))
const Edge = laterView(() => import('./views.tsx').then((m) => m.MessageMarks))

/** the conversations a thread shows: a space's chat all of its space's, a task's own chat the ones about it (a
 *  hand-up's in each covered task's) */
export const mineOf = (snap: Snapshot | null, thread: Pick<Thread, 'place' | 'task'>): PageConversation[] =>
  (snap?.conversations ?? []).filter((c) => (thread.task ? c.task === thread.task.id || !!c.tasks?.includes(thread.task.id) : c.space === thread.place))

/** each conversation at its last move; its view draws its quiet line, or nothing when it is a card or pinned */
export function conversationCards(snap: Snapshot, thread: Thread) {
  return mineOf(snap, thread).map((c) => ({ key: `cv:${c.id}`, at: c.messages.at(-1)!.at, after: () => true, node: <Line c={c} snap={snap} /> }))
}

function PinsHere({ thread }: { thread: Thread }) {
  return mineOf(useSnap(), thread).length ? <Pins thread={thread} /> : null
}

function EdgeHere({ msg }: { msg: Message }) {
  return msg.delivery && msg.who === 'you' ? <Edge msg={msg} /> : null
}

export default definePlugin({
  name: 'conversations',
  setup(reg) {
    reg.chatCards.push({ order: 60, cards: conversationCards })
    reg.aboveBox.push({ order: 11, inPane: true, whenDown: true, View: PinsHere })
    reg.messageEdge.push({ order: 90, View: EdgeHere })
  },
})
