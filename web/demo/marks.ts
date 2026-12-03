// `?case=marks` (core rebuild layer 12, docs/specs/layers/12-the-page.md): #shop's conversations as the store's read
// gives them (outbox.py messages_of: each mark with what its sender sees of it, from the contract's seen(mark)), made
// into the page's through the service's own reader (service/conversations.ts). One quiet line between agents
// delivered, one held while its Assistant works (a clock, why and for whom), an answer one recipient hasn't got (amber,
// naming which and why), a note that couldn't be delivered (amber, its cause), your answer pinned until its asker has
// it, your answer its asker has (folded into its line), and your own messages (12c: each its `chat:<cid>` record, found
// by the chat through the page's own join, marks.ts withDelivery): waiting, one check and two. Three older ones left out.
import type { Message, Snapshot } from '../shared/types.ts'
import type { PageConversation } from '../shared/marks.ts'
import { Contract } from '../../service/protocol/contract.ts'
import { pageConversations, type StoreConversation } from '../../service/conversations.ts'
import type { Mark } from '../shared/protocol-gen.ts'

const AS = 'assistant:shop'
const min = 60_000
let contract: Contract | null = null

type M = { state: Mark; ago: number; cause?: string }
type StoreMessage = StoreConversation['messages'][number]
const marksOf = (now: number, ms: Record<string, M>) =>
  Object.fromEntries(Object.entries(ms).map(([to, m]) => [to, { state: m.state, since: now - m.ago * min, seen: (contract ??= Contract.load()).seen(m.state), ...(m.cause ? { cause: m.cause } : {}) }]))
const rec = (now: number, id: string, ago: number, kind: string, from: string, to: string[], marks: Record<string, M>, more: Partial<StoreMessage> = {}): StoreMessage =>
  ({ id, kind, from, to, at: now - ago * min, marks: marksOf(now, marks), ...more })
const q = (title: string, options: [string, string][]) => ({ need: 'decision', title, options: options.map(([id, label]) => ({ id, label })) })
const taken = (ago: number): M => ({ state: 'taken', ago })

export function marksConversations(now: number, tasks: Snapshot['tasks']): PageConversation[] {
  const conv = (id: string, state: string, task: string, msgs: StoreMessage[]): StoreConversation =>
    ({ id, kind: msgs[0]!.kind, state, space: 'shop', messages: msgs.map((m, i) => (i ? m : { ...m, re: `task:${task}` })) })
  return pageConversations([
    conv('q-thumbs', 'closed', 'SHOP-21', [
      rec(now, 'q-thumbs', 42, 'question', 'worker:SHOP-21', [AS], { [AS]: taken(42) }, { payload: q('Which image library should the thumbnails use?', [['sharp', 'Keep sharp'], ['squoosh', 'Move to squoosh']]) }),
      rec(now, 'a-thumbs', 40, 'answer', AS, ['worker:SHOP-21'], { 'worker:SHOP-21': taken(39) }, { re: 'q-thumbs', payload: { outcome: 'answered', pick: 'sharp' } }),
    ]),
    conv('q-debounce', 'open', 'SHOP-25', [
      rec(now, 'q-debounce', 6, 'question', 'worker:SHOP-25', [AS], { [AS]: { state: 'held', ago: 6, cause: 'working' } }, { payload: q('Debounce the suggestions by 150 ms or 300 ms?', [['150', '150 ms'], ['300', '300 ms']]) }),
    ]),
    conv('q-button', 'closed', 'SHOP-15', [
      rec(now, 'q-button', 18, 'question', 'worker:SHOP-15', [AS], { [AS]: taken(18) }, { payload: q('Keep the button full width on tablets too?', [['yes', 'Yes, full width'], ['no', 'Only on phones']]) }),
      rec(now, 'a-button', 15, 'answer', AS, ['worker:SHOP-15', 'reviewer:SHOP-15'], { 'worker:SHOP-15': taken(14), 'reviewer:SHOP-15': { state: 'held', ago: 15, cause: 'working' } },
        { re: 'q-button', payload: { outcome: 'answered', pick: 'no' } }),
    ]),
    conv('n-deps', 'closed', 'SHOP-16', [
      rec(now, 'n-deps', 9, 'note', AS, ['worker:SHOP-16'], { 'worker:SHOP-16': { state: 'failed', ago: 8, cause: 'no-agent' } }, { body: 'Main moved: rebase before you update the lockfile.' }),
    ]),
    conv('q-index', 'closed', 'SHOP-12', [
      rec(now, 'q-index', 30, 'question', 'worker:SHOP-12', ['developer'], { developer: taken(29) }, { payload: q('Ship the new search index behind a flag?', [['flag', 'Behind a flag'], ['all', 'For everyone']]) }),
      rec(now, 'a-index', 3, 'answer', 'developer', ['worker:SHOP-12'], { 'worker:SHOP-12': { state: 'held', ago: 3, cause: 'prompt-open' } }, { re: 'q-index', payload: { outcome: 'answered', pick: 'flag' } }),
    ]),
    conv('q-checklist', 'closed', 'SHOP-22', [
      rec(now, 'q-checklist', 25, 'question', 'worker:SHOP-22', ['developer'], { developer: taken(24) }, { payload: q('Share the checklist with the whole team or reviewers only?', [['team', 'The whole team'], ['reviewers', 'Reviewers only']]) }),
      rec(now, 'a-checklist', 20, 'answer', 'developer', ['worker:SHOP-22'], { 'worker:SHOP-22': taken(19) }, { re: 'q-checklist', payload: { outcome: 'answered', pick: 'reviewers' } }),
    ]),
    ...MINE.map(([cid, text, ago, m]) => ({ id: `chat:${cid}`, kind: 'chat', state: 'open', space: 'shop', messages: [rec(now, `chat:${cid}`, ago, 'chat', 'developer', [AS], { [AS]: m }, { body: text })] })),
  ], null, tasks).map((c) => ({ ...c, space: 'p:mac-mini:shop' }))   // the demo's #shop: the serving machine's own
}

export const marksDay = (s: Snapshot, now = Date.now()): Snapshot => ({ ...s, conversations: marksConversations(now, s.tasks), conversationsLeftOut: { 'p:mac-mini:shop': 3 } })

/** your messages to #shop's Assistant, by the id the page gave each: one it took into its turn (two checks), one typed
 *  and not yet confirmed (one), one held while it works (a clock, why) */
const MINE: [string, string, number, M][] = [
  ['mk-1', 'Can you check the thumbnails on a slow phone too?', 5, taken(5)],
  ['mk-2', 'And keep the old ones as a fallback.', 2, { state: 'typed', ago: 2 }],
  ['mk-3', 'Then the checkout button.', 1, { state: 'held', ago: 1, cause: 'working' }],
]
/** those messages as #shop's chat has them from its Assistant's log: their words and ids, no marks of their own */
export const marksMessages = (now = Date.now()): Message[] =>
  MINE.map(([cid, text, ago]) => ({ id: cid, cid, who: 'you', at: now - ago * min, text }) as Message)
