// #965: a space's chat says when its Shepherdr's messages wait behind unsent words in its message box (the developer's
// own "whats the status?" held every message to that Assistant for an hour, unseen). Made-up data.
import { expect, test } from 'bun:test'
import { heldSince } from './held.tsx'
import { heldWords } from '@shared/needs-words.ts'
import type { Place, Task } from '@shared/types.ts'

const AT = 1_796_300_000_000
const snap = (held?: number) => ({ places: [{ id: 'data', chat: 'p:data', ...(held ? { held } : {}) } as unknown as Place] })

test("its space's chat is held since the time Shepherdr found it; a task's thread, or nothing held, shows nothing", () => {
  expect(heldSince(snap(AT), { chat: 'p:data' })).toBe(AT)
  expect(heldSince(snap(), { chat: 'p:data' })).toBeNull()
  expect(heldSince(snap(AT), { chat: 'p:data', task: { id: 'BD-201' } as Task })).toBeNull()
  expect(heldSince(snap(AT), { chat: 'p:other' })).toBeNull()
  expect(heldSince(null, { chat: 'p:data' })).toBeNull()
})

test('it says what holds the messages and the one thing that frees them, never that anything was cleared', () => {
  expect(heldWords('13:50')).toEqual({ title: 'Held since 13:50', body: "Unsent words in Shepherdr's message box hold its messages. Send or clear them in its terminal." })
})
