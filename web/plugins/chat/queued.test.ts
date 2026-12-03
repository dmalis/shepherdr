import { expect, test } from 'bun:test'
import type { Chat, Question } from '@shared/types.ts'
import type { Outgoing } from '@client/outbox.ts'
import { editedDraft, heldOf, isHeld, ownAsk, queuedWords } from './queued.ts'
import type { PageConversation } from '@shared/marks.ts'
import { questionsBelow } from './newest.ts'

// #1560: messages held for the agent's turn are rows over the box (Send now, Edit, Remove) until they go in; while
// its agent's own question is open the box says your words answer it; the scroll pill says how many questions wait below.

const out = (o: Partial<Outgoing>): Outgoing => ({ cid: 'c1', chat: 'k', text: 'hi', files: [], at: 1, state: 'sent', ...o })

test('held: on purpose or waiting for its turn, never a failed one, until the chat has it', () => {
  expect(isHeld(out({ hold: true, state: 'sending' }))).toBe(true)
  expect(isHeld(out({ waiting: true, waitsFor: 'turn' }))).toBe(true)
  expect(isHeld(out({ waitsFor: 'queue' }))).toBe(false)
  expect(isHeld(out({ hold: true, state: 'failed' }))).toBe(false)
  const box = [out({ hold: true }), out({ cid: 'c2', hold: true }), out({ cid: 'c3', chat: 'other', hold: true }), out({ cid: 'c4' })]
  expect(heldOf(box, 'k').map((o) => o.cid)).toEqual(['c1', 'c2'])
  const chat: Chat = { key: 'k', cli: 'claude', messages: [{ id: 'm', who: 'you', cid: 'c1', text: 'hi' }] }
  expect(heldOf(box, 'k', chat).map((o) => o.cid)).toEqual(['c2'])
})

test('Edit puts its words back above what is typed', () => {
  expect(editedDraft('fix it', '')).toBe('fix it')
  expect(editedDraft('fix it', '  ')).toBe('fix it')
  expect(editedDraft('fix it', 'and more')).toBe('fix it\n\nand more')
})

test("the box answers only its own agent's open question", () => {
  const q = (o: Partial<Question>): Question => ({ id: 'q', kind: 'Question', title: 'Which?', to: 'k', choices: [{ label: 'A' }], other: true, ...o }) as Question
  const chat = (question: Question): Chat => ({ key: 'k', cli: 'claude', messages: [{ id: 'm', who: 'agent', question }] })
  expect(ownAsk(chat(q({})))?.id).toBe('q')
  expect(ownAsk(chat(q({ sent: 0 })))).toBeUndefined()
  expect(ownAsk(chat(q({ closed: 'Closed' })))).toBeUndefined()
  expect(ownAsk(chat(q({ queued: true })))).toBeUndefined()
  expect(ownAsk(chat(q({ other: undefined })))).toBeUndefined()
  expect(ownAsk(chat(q({ by: { ref: 'SHEP-1', chat: 'x/worker' } })))).toBeUndefined()
  expect(ownAsk(undefined)).toBeUndefined()
})

test('the pill counts questions below', () => {
  expect(questionsBelow(1)).toBe('1 question below')
  expect(questionsBelow(3)).toBe('3 questions below')
})

test("12d: a held row says what its record in the store says (why it waits), and Queued only while there is none", () => {
  const record = (state: string, cause?: string) => [{ id: 'chat:c1', space: 'p:shop', state: 'open', messages: [{ id: 'chat:c1', kind: 'chat', from: 'developer', to: ['assistant:shop'], body: 'hi', at: 1, marks: { 'assistant:shop': { state, seen: 'not-yet-confirmed', since: 1, ...(cause ? { cause } : {}) } } }] }] as unknown as PageConversation[]
  expect(queuedWords(out({ chat: 'p:shop', hold: true }), record('held', 'working'), 'p:shop')).toBe('Waiting: it is working')
  expect(queuedWords(out({ chat: 'p:shop', hold: true }), record('held', 'developer-typing'), 'p:shop')).toMatch(/^Waiting: /)
  // the switch off (no conversations), or not recorded yet: as before
  expect(queuedWords(out({ chat: 'p:shop', hold: true }), undefined, 'p:shop')).toBe('Queued')
  expect(queuedWords(out({ chat: 'p:shop', hold: true }), [], 'p:shop')).toBe('Queued')
})
