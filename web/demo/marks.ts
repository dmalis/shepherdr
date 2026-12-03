// `?case=marks` (core rebuild layer 12, docs/specs/layers/12-the-page.md): #shop's conversations as Delivery would give
// them, each made from a store record through the service's own reader (service/protocol/page-record.ts), so every mark
// carries what the contract says its sender sees. One quiet line between agents delivered, one waiting on a working
// Assistant, an answer one recipient hasn't got (amber, naming which), a note that couldn't be delivered (amber, its
// cause), your answer pinned until its asker has it, your answer its asker has (folded into its line), and two of your
// own messages: one check and two.
import type { Message, Snapshot } from '../shared/types.ts'
import type { PageConversation } from '../shared/marks.ts'
import { pageMessage, type DeliveryRecord } from '../../service/protocol/page-record.ts'

const SHOP = 'p:mac-mini:shop'
const AS = 'assistant:shop'
const min = 60_000

type Marks = DeliveryRecord['marks']
const rec = (now: number, id: string, ago: number, kind: DeliveryRecord['envelope']['kind'], to: string[], marks: Marks, more: Partial<DeliveryRecord['envelope']> = {}): DeliveryRecord =>
  ({ id, at: now - ago * min, envelope: { kind, to, ...more }, marks })
const q = (title: string, options: [string, string][]) => ({ need: 'decision', title, options: options.map(([id, label]) => ({ id, label })) })
const taken = (now: number, ago: number) => ({ state: 'taken' as const, since: now - ago * min })

export function marksConversations(now: number): PageConversation[] {
  const conv = (id: string, state: PageConversation['state'], task: string, about: string, msgs: [DeliveryRecord, string][]): PageConversation =>
    ({ id, space: SHOP, state, task, about, messages: msgs.map(([r, from]) => pageMessage(r, from)) })
  return [
    conv('q-thumbs', 'closed', 'SHOP-21', 'Thumbnails on the product list', [
      [rec(now, 'q-thumbs', 42, 'question', [AS], { [AS]: taken(now, 42) }, { payload: q('Which image library should the thumbnails use?', [['sharp', 'Keep sharp'], ['squoosh', 'Move to squoosh']]) }), 'worker:SHOP-21'],
      [rec(now, 'a-thumbs', 40, 'answer', ['worker:SHOP-21'], { 'worker:SHOP-21': taken(now, 39) }, { re: 'q-thumbs', payload: { outcome: 'answered', pick: 'sharp' } }), AS],
    ]),
    conv('q-debounce', 'open', 'SHOP-25', 'Search suggestions as you type', [
      [rec(now, 'q-debounce', 6, 'question', [AS], { [AS]: { state: 'held', since: now - 6 * min, cause: 'working' } }, { payload: q('Debounce the suggestions by 150 ms or 300 ms?', [['150', '150 ms'], ['300', '300 ms']]) }), 'worker:SHOP-25'],
    ]),
    conv('q-button', 'closed', 'SHOP-15', 'Bigger checkout button on phones', [
      [rec(now, 'q-button', 18, 'question', [AS], { [AS]: taken(now, 18) }, { payload: q('Keep the button full width on tablets too?', [['yes', 'Yes, full width'], ['no', 'Only on phones']]) }), 'worker:SHOP-15'],
      [rec(now, 'a-button', 15, 'answer', ['worker:SHOP-15', 'reviewer:SHOP-15'], { 'worker:SHOP-15': taken(now, 14), 'reviewer:SHOP-15': { state: 'held', since: now - 15 * min, cause: 'working' } },
        { re: 'q-button', payload: { outcome: 'answered', pick: 'no' } }), AS],
    ]),
    conv('n-deps', 'closed', 'SHOP-16', 'Dependency check', [
      [rec(now, 'n-deps', 9, 'note', ['worker:SHOP-16'], { 'worker:SHOP-16': { state: 'failed', since: now - 8 * min, cause: 'no-agent' } }, { body: 'Main moved: rebase before you update the lockfile.' }), AS],
    ]),
    conv('q-index', 'closed', 'SHOP-12', 'Faster product search', [
      [rec(now, 'q-index', 30, 'question', ['developer'], { developer: taken(now, 29) }, { payload: q('Ship the new search index behind a flag?', [['flag', 'Behind a flag'], ['all', 'For everyone']]) }), 'worker:SHOP-12'],
      [rec(now, 'a-index', 3, 'answer', ['worker:SHOP-12'], { 'worker:SHOP-12': { state: 'typed', since: now - 3 * min } }, { re: 'q-index', payload: { outcome: 'answered', pick: 'flag' } }), 'developer'],
    ]),
    conv('q-checklist', 'closed', 'SHOP-22', 'Share the review checklist', [
      [rec(now, 'q-checklist', 25, 'question', ['developer'], { developer: taken(now, 24) }, { payload: q('Share the checklist with the whole team or reviewers only?', [['team', 'The whole team'], ['reviewers', 'Reviewers only']]) }), 'worker:SHOP-22'],
      [rec(now, 'a-checklist', 20, 'answer', ['worker:SHOP-22'], { 'worker:SHOP-22': taken(now, 19) }, { re: 'q-checklist', payload: { outcome: 'answered', pick: 'reviewers' } }), 'developer'],
    ]),
  ]
}

export const marksDay = (s: Snapshot, now = Date.now()): Snapshot => ({ ...s, conversations: marksConversations(now) })

/** your two messages to #shop's Assistant: one it took into its turn (two checks), one typed and not yet confirmed (one) */
export function marksMessages(now = Date.now()): Message[] {
  const to = [AS]
  const one = (id: string, text: string, ago: number, state: 'taken' | 'typed') =>
    ({ id, who: 'you', at: now - ago * min, text, delivery: { to, marks: pageMessage(rec(now, id, ago, 'chat', to, { [AS]: { state, since: now - ago * min } }), 'developer').marks } }) as Message
  return [one('mk-1', 'Can you check the thumbnails on a slow phone too?', 5, 'taken'), one('mk-2', 'And keep the old ones as a fallback.', 1, 'typed')]
}
