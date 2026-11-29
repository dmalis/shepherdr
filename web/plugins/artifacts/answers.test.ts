// dmalis/shepherdr#535 and #381: an answer from an artifact's page said "Sent" when it was only held for its agent,
// and one that never landed left no trace. Each now shows under the page until its agent has it: Sent, Held (asked
// after until it went), or Not sent with Retry, as the chat's outbox does.
import { afterAll, beforeEach, expect, test } from 'bun:test'
import { afterAsk, afterSend, HELD, lineOf, LOST, removeAnswer, retryAnswer, sendAnswer, SHOW_SENT, tidy, toAsk, allAnswers, ask, type Answer } from './answers.ts'

const base: Answer = { cid: 'c1', artifact: 'plan-1a2b', place: 'p1', v: 2, kind: 'say', text: 'Ship it', at: 1000, state: 'sending' }

test('a sent answer says Sent, a held one Held with why, a failed one Not sent with why', () => {
  const sent = afterSend(base, { ok: true }, 2000)
  expect(sent).toMatchObject({ state: 'sent', wentAt: 2000 })
  expect(lineOf(sent)).toMatchObject({ word: 'Sent', tone: 'ok' })
  const held = afterSend(base, { ok: true, held: true, said: "its agent is waiting on a question, and this goes to it once that's answered.", mark: 'ab12cd34ef56ab78' }, 2000)
  expect(held).toMatchObject({ state: 'held', mark: 'ab12cd34ef56ab78' })
  expect(lineOf(held)).toEqual({ word: 'Held', why: "its agent is waiting on a question, and this goes to it once that's answered.", tone: 'wait' })
  // an older herdr-artifact says nothing more: the plain words
  expect(lineOf(afterSend(base, { ok: true, held: true }, 2000)).why).toBe(HELD)
  const failed = afterSend(base, { ok: false, error: "Couldn't reach vm-2." }, 2000)
  expect(lineOf(failed)).toEqual({ word: 'Not sent', why: "Couldn't reach vm-2.", tone: 'bad' })
})

test('a held answer asked after: still held, then sent once it went, or Not sent once it was dropped', () => {
  const held = afterSend(base, { ok: true, held: true, mark: 'ab12cd34ef56ab78' }, 2000)
  expect(toAsk([held, { ...base, cid: 'c2' }])).toEqual(new Map([['plan-1a2b', { place: 'p1', marks: ['ab12cd34ef56ab78'] }]]))
  expect(afterAsk(held, 'held', 3000)).toBe(held)
  expect(afterAsk(held, undefined, 3000)).toBe(held)
  expect(afterAsk(held, 'sent', 3000)).toMatchObject({ state: 'sent', wentAt: 3000 })
  expect(afterAsk(held, 'lost', 3000)).toMatchObject({ state: 'failed', error: LOST })
})

test('Sent shows a while, then goes; one left sending by a reload is Not sent; a held one stays', () => {
  const sent = { ...base, state: 'sent' as const, wentAt: 5000 }
  const held = { ...base, cid: 'c2', state: 'held' as const }
  expect(tidy([sent, held], 5000 + SHOW_SENT - 1)).toEqual([sent, held])
  expect(tidy([sent, held], 5000 + SHOW_SENT + 1)).toEqual([held])
  expect(tidy([base], 1000 + 10 * 60_000)[0]).toMatchObject({ state: 'failed', error: 'It may not have gone through.' })
  expect(tidy([held], 1000 + 2 * 24 * 60 * 60_000)).toEqual([held])
})

// the real send, against a faked service
const real = globalThis.fetch
let answers: unknown[] = []
const sent: Record<string, unknown>[] = []
beforeEach(() => {
  answers = []
  sent.length = 0
  globalThis.fetch = (async (_u: string, init: RequestInit) => {
    sent.push(JSON.parse(String(init.body)))
    const next = answers.shift()
    if (next instanceof Error) throw next
    return new Response(JSON.stringify(next ?? { ok: true }))
  }) as unknown as typeof fetch
})
afterAll(() => { globalThis.fetch = real })
const stored = allAnswers


test('an answer that went: Sent', async () => {
  answers = [{ ok: true, to: 't9' }]
  expect(await sendAnswer({ kind: 'say', artifact: 'a-sent', place: 'p1', v: 1, text: 'Ship it' })).toBe('sent')
  expect(sent[0]).toEqual({ type: 'artifact-say', place: 'p1', artifact: 'a-sent', v: 1, text: 'Ship it' })
})

test('a held answer is asked after, and says Sent once its agent has it', async () => {
  answers = [{ ok: true, to: 't9', held: true, said: 'its agent has stopped, and this goes to it once it\'s running again.', mark: 'ab12cd34ef56ab78' }]
  expect(await sendAnswer({ kind: 'say', artifact: 'a-held', place: 'p1', v: 1, text: 'Later' })).toBe('held')
  answers = [{ ok: true, marks: { ab12cd34ef56ab78: 'sent' } }]
  await ask()
  expect(sent[1]).toEqual({ type: 'artifact-held', place: 'p1', artifact: 'a-held', marks: ['ab12cd34ef56ab78'] })
  expect(stored().find((a) => a.artifact === 'a-held')).toMatchObject({ state: 'sent' })
})

test('one that failed says Not sent, and Retry sends the same answer again', async () => {
  answers = [new TypeError('Failed to fetch')]
  expect(await sendAnswer({ kind: 'say', artifact: 'a-fail', place: 'p1', v: 1, text: 'Ship it' })).toBe('failed')
  answers = [{ ok: true, to: 't9' }]
  const mine = stored().find((a) => a.artifact === 'a-fail')!
  expect(mine).toMatchObject({ state: 'failed', error: 'Failed to fetch' })
  retryAnswer(mine.cid)
  await Bun.sleep(20)
  expect(sent[1]).toEqual(sent[0])
  expect(stored().find((a) => a.artifact === 'a-fail')).toMatchObject({ state: 'sent' })
  removeAnswer(mine.cid)
  expect(stored().find((a) => a.artifact === 'a-fail')).toBeUndefined()
})

test('a Mark up note that failed stays in its box, not here', async () => {
  answers = [{ ok: false, error: 'Write the note first.' }]
  expect(await sendAnswer({ kind: 'note', artifact: 'a-note', place: 'p1', v: 1, text: 'x', spot: { x: 0.5, y: 0.2 } })).toBe('failed')
  expect(sent[0]).toEqual({ type: 'artifact-note', place: 'p1', artifact: 'a-note', v: 1, note: 'x', spot: { x: 0.5, y: 0.2 } })
  expect(stored().some((a) => a.artifact === 'a-note')).toBe(false)
})
