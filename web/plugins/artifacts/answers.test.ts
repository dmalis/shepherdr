// dmalis/shepherdr#535 and #381: an answer from an artifact's page said "Sent" when it was only held for its agent,
// and one that never landed left no trace. Each now shows under the page until its agent has it: Sent, Held (asked
// after until it went), or Not sent with Retry, as the chat's outbox does.
import { afterAll, beforeEach, expect, test } from 'bun:test'
import { afterAsk, afterSend, HELD, KEEP_SENDING, lineOf, LOST, merged, nextDue, removeAnswer, retryAnswer, sendAnswer, SHOW_SENT, tidy, toAsk, allAnswers, ask, UNFOLLOWED, type Answer } from './answers.ts'

const base: Answer = { cid: 'c1', artifact: 'plan-1a2b', place: 'p1', v: 2, kind: 'say', text: 'Ship it', at: 1000, state: 'sending' }

test('a sent answer says Sent, a held one Held with why, a failed one Not sent with why', () => {
  const sent = afterSend(base, { ok: true }, 2000)
  expect(sent).toMatchObject({ state: 'sent', wentAt: 2000 })
  expect(lineOf(sent)).toMatchObject({ word: 'Sent', tone: 'ok' })
  const held = afterSend(base, { ok: true, held: true, said: "its agent is waiting on a question, and this goes to it once that's answered.", mark: 'ab12cd34ef56ab78' }, 2000)
  expect(held).toMatchObject({ state: 'held', mark: 'ab12cd34ef56ab78' })
  expect(lineOf(held)).toEqual({ word: 'Held', why: "its agent is waiting on a question, and this goes to it once that's answered.", tone: 'wait' })
  // an older shepherdr-artifact says nothing more: the plain words
  expect(lineOf(afterSend(base, { ok: true, held: true }, 2000)).why).toBe(`${HELD} ${UNFOLLOWED}`)
  const failed = afterSend(base, { ok: false, error: "Couldn't reach vm-2." }, 2000)
  expect(lineOf(failed)).toEqual({ word: 'Not sent', why: "Couldn't reach vm-2.", tone: 'bad' })
})

test('a held answer asked after: still held, then sent once it went, or Not sent once it was dropped', () => {
  const held = afterSend(base, { ok: true, held: true, mark: 'ab12cd34ef56ab78' }, 2000)
  expect(toAsk([held, { ...base, cid: 'c2' }])).toEqual([{ artifact: 'plan-1a2b', place: 'p1', marks: ['ab12cd34ef56ab78'] }])
  expect(afterAsk(held, 'held', 3000)).toBe(held)
  expect(afterAsk(held, undefined, 3000)).toBe(held)
  expect(afterAsk(held, 'sent', 3000)).toMatchObject({ state: 'sent', wentAt: 3000 })
  expect(afterAsk(held, 'lost', 3000)).toMatchObject({ state: 'failed', error: LOST, lost: true })
})

test('Sent shows a while, then goes; one left sending by a reload is Not sent; a held one stays', () => {
  const sent = { ...base, state: 'sent' as const, wentAt: 5000 }
  const held = { ...base, cid: 'c2', state: 'held' as const, mark: 'ab12cd34ef56ab78' }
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
  expect(sent[0]).toMatchObject({ type: 'artifact-say', place: 'p1', artifact: 'a-sent', v: 1, text: 'Ship it', cid: expect.stringMatching(/^ans-/) })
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
  expect(sent[0]).toMatchObject({ type: 'artifact-note', place: 'p1', artifact: 'a-note', v: 1, note: 'x', spot: { x: 0.5, y: 0.2 } })
  expect(stored().some((a) => a.artifact === 'a-note')).toBe(false)
})

// the review's cases
test('one left sending by a reload is due at its time, and is Not sent then, with Retry', () => {
  const left = { ...base, at: 1000 }
  expect(nextDue([left], 1000)).toBe(KEEP_SENDING + 50)
  expect(tidy([left], 1000 + KEEP_SENDING - 1)[0]!.state).toBe('sending')
  expect(tidy([left], 1000 + KEEP_SENDING + 1)[0]).toMatchObject({ state: 'failed', error: 'It may not have gone through.' })
  expect(nextDue([], 1000)).toBe(Infinity)
})

test('a Retry after an answer lost on the way sends the same send id, so the service tells it once', async () => {
  answers = [new DOMException('The operation timed out.', 'TimeoutError')]
  expect(await sendAnswer({ kind: 'say', artifact: 'a-once', place: 'p1', v: 1, text: 'Ship it' })).toBe('failed')
  const mine = stored().find((a) => a.artifact === 'a-once')!
  expect(mine.error).toBe('It may not have gone through.')
  answers = [{ ok: true, to: 't9' }]
  retryAnswer(mine.cid)
  await Bun.sleep(20)
  expect(sent[1]!.cid).toBe(sent[0]!.cid)
  removeAnswer(mine.cid)
})

test('a held one that was dropped is sent anew on Retry, under a new send id', async () => {
  answers = [{ ok: true, held: true, mark: 'cd34ef56ab78ab12' }]
  await sendAnswer({ kind: 'say', artifact: 'a-lost', place: 'p1', v: 1, text: 'Later' })
  answers = [{ ok: true, marks: { cd34ef56ab78ab12: 'lost' } }]
  await ask()
  const mine = stored().find((a) => a.artifact === 'a-lost')!
  expect(mine).toMatchObject({ state: 'failed', error: LOST, lost: true })
  answers = [{ ok: true, to: 't9' }]
  retryAnswer(mine.cid)
  await Bun.sleep(20)
  expect(sent[2]!.cid).not.toBe(sent[0]!.cid)
  expect(stored().find((a) => a.artifact === 'a-lost')).toMatchObject({ state: 'sent' })
  removeAnswer(mine.cid)
})

test('a held one on another machine is asked after there, and stays held while that machine is out of reach', async () => {
  answers = [{ ok: true, held: true, mark: 'ef56ab78ab12cd34', machine: 'vm-2' }]
  await sendAnswer({ kind: 'say', artifact: 'a-far', place: 'p1', v: 1, text: 'Later' })
  answers = [{ ok: false, error: "Couldn't reach vm-2." }]
  await ask()
  expect(sent[1]).toEqual({ type: 'artifact-held', place: 'p1', artifact: 'a-far', marks: ['ef56ab78ab12cd34'], machine: 'vm-2' })
  expect(stored().find((a) => a.artifact === 'a-far')).toMatchObject({ state: 'held', machine: 'vm-2' })
  removeAnswer(stored().find((a) => a.artifact === 'a-far')!.cid)
})

test("two tabs: each writes its own answers by id, and keeps the other's", () => {
  const a = { ...base, cid: 'tab-a', state: 'failed' as const, error: 'x' }
  const b = { ...base, cid: 'tab-b', at: 1500, state: 'failed' as const, error: 'y' }
  // tab B adds its own to what storage has now (tab A's)
  expect(merged([a], [b]).map((x) => x.cid)).toEqual(['tab-a', 'tab-b'])
  // tab A's Retry changes only its own, in its place
  expect(merged([a, b], [{ ...a, state: 'sending' }])).toEqual([{ ...a, state: 'sending' }, b])
  // and a Remove takes only its own
  expect(merged([a, b], [], ['tab-a'])).toEqual([b])
})

test('one held by an older shepherdr-artifact says this page cannot follow it, and goes after a day', () => {
  const held = afterSend(base, { ok: true, held: true }, 2000)
  expect(lineOf(held).why).toContain(UNFOLLOWED)
  expect(tidy([held], 1000 + 25 * 60 * 60_000)).toEqual([])
  expect(nextDue([held], 2000)).toBe(Infinity)
})
