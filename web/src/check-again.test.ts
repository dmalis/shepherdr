// dmalis/shepherdr#598: a send Shepherdr said yes to whose chat copy never matched (two messages in one, its pictures
// only as markers: SHEP-22) is not yet confirmed once the log moved past it, a neutral state with Check again. Check
// again asks Shepherdr what it knows of it by its id and never sends it: went in, it goes; held, it waits again;
// anything else, it stays with why. Each answer is said once.
import { afterEach, beforeEach, expect, test } from 'bun:test'
import { getState, setOutbox, setUI } from './kernel.ts'
import { expire, forgetDone, KEEP_PAST, settle, showsAs, type Outgoing } from './outbox.ts'
import { checkAgain } from './send.ts'
import { resetSaid, saidLines } from './live.ts'
import type { Chat } from '@shared/types.ts'

const K = 'p:shop'
const realFetch = globalThis.fetch
const pics = [{ name: 'a.png', path: '~/.config/herdr-app/data/chat-attach/web-1-a.png' }, { name: 'b.png', path: '~/.config/herdr-app/data/chat-attach/web-2-b.png' }]
const sent = (o: Partial<Outgoing> = {}): Outgoing => ({ cid: 'c1', chat: K, text: 'thumbnails broken', files: [], at: 1, state: 'sent', dispatch: 'maybe', serverAt: 10_000, prior: ['old'], ...o })
const chat = (messages: Chat['messages']): Chat => ({ key: K, cli: 'Claude Code', messages })
/** the log, moved past it: a newer message of yours, after the agent's answer */
const after = [{ id: 'a1', who: 'agent' as const, at: 20_000, text: 'ok' }, { id: 'u3', who: 'you' as const, at: 30_000, text: 'hi' }]

/** Shepherdr behind a fake `POST /api/action`: its answer to send-state, and every message POST counted */
let sends = 0
let asked: Record<string, unknown>[] = []
function serve(state: (b: Record<string, unknown>) => Response) {
  globalThis.fetch = (async (_u: string, init?: RequestInit) => {
    const b = JSON.parse(String(init?.body)) as Record<string, unknown>
    if (b.type === 'send') {
      sends++
      return Response.json({ ok: true, at: 1 })
    }
    asked.push(b)
    return state(b)
  }) as unknown as typeof fetch
}

/** the row as the outbox has it once the log moved past it a minute ago */
function movedPast(o: Outgoing, back: Chat['messages']) {
  const [past] = settle([o], chat([...back, ...after]), 50_000)
  expect(past).toMatchObject({ pastAt: 50_000 })
  const [now] = expire([past!], 50_000 + KEEP_PAST + 1)
  return now!
}

beforeEach(() => {
  sends = 0
  asked = []
  forgetDone()
  resetSaid()
  setUI({ offline: null, files: {}, reply: {} })
})
afterEach(() => {
  globalThis.fetch = realFetch
  setOutbox(() => [])
  resetSaid()
})

test('two messages in one: not yet confirmed, neutral, why in a few words; Check again finds it went in, and it goes', async () => {
  const o = movedPast(sent(), [{ id: 'u2', who: 'you', at: 10_800, text: 'thumbnails brokenand more' }])
  expect(o).toMatchObject({ cid: 'c1', state: 'unsure', error: "The chat doesn't show it as sent.", text: 'thumbnails broken' })
  expect(showsAs(o)).toEqual({ unsure: "The chat doesn't show it as sent." })
  setOutbox(() => [o])
  resetSaid()
  serve(() => Response.json({ ok: true, state: 'went', at: 10_500 }))
  await checkAgain('c1')
  expect(asked).toEqual([{ type: 'send-state', cid: 'c1' }])
  expect(getState().outbox).toEqual([])
  expect(saidLines().map((l) => l.text)).toEqual(['Your message was delivered.'])
  expect(sends).toBe(0)
})

test('its pictures only as markers: not yet confirmed; Check again finds it held for its agent, and it waits again', async () => {
  const o = movedPast(sent({ text: '', files: pics }), [{ id: 'u2:n', who: 'you', at: 10_800, images: 2 }])
  expect(o).toMatchObject({ state: 'unsure', files: pics })
  setOutbox(() => [o])
  resetSaid()
  serve(() => Response.json({ ok: true, state: 'waiting', waitsFor: 'answer' }))
  await checkAgain('c1')
  expect(getState().outbox).toMatchObject([{ cid: 'c1', state: 'sent', waiting: true, waitsFor: 'answer', files: pics }])
  expect(saidLines().map((l) => l.text)).toEqual(['Your message is waiting for its agent.'])
  expect(sends).toBe(0)
})

test('no record, a no, or no answer: it stays not yet confirmed with why, said once, never sent again', async () => {
  const o = movedPast(sent(), [{ id: 'u2', who: 'you', at: 10_800, text: 'thumbnails brokenand more' }])
  setOutbox(() => [o])
  resetSaid()
  serve(() => Response.json({ ok: true, state: 'unknown' }))
  await checkAgain('c1')
  expect(getState().outbox).toMatchObject([{ cid: 'c1', state: 'unsure', error: 'Shepherdr has no record of it.' }])
  serve(() => Response.json({ ok: true, state: 'failed', error: "It stayed in the agent's message box." }))
  await checkAgain('c1')
  expect(getState().outbox).toMatchObject([{ cid: 'c1', state: 'unsure', error: "It stayed in the agent's message box." }])
  serve(() => new Response('Bad Gateway', { status: 502 }))
  await checkAgain('c1')
  expect(getState().outbox).toMatchObject([{ cid: 'c1', state: 'unsure', error: "It stayed in the agent's message box." }])
  expect(saidLines().map((l) => l.text)).toEqual([
    'Your message is still not confirmed: Shepherdr has no record of it.',
    "Your message is still not confirmed: It stayed in the agent's message box.",
    "Couldn't check your message: Bad Gateway",
  ])
  expect(sends).toBe(0)
})

test('only one not yet confirmed is checked, one ask at a time', async () => {
  let answer: (r: Response) => void = () => {}
  serve(() => new Promise<Response>((ok) => (answer = ok)) as unknown as Response)
  setOutbox(() => [sent({ cid: 'ok1' }), { ...sent({ cid: 'u1' }), state: 'unsure', error: 'No answer from Shepherdr.' }])
  await checkAgain('ok1')
  expect(asked).toEqual([])
  const first = checkAgain('u1')
  void checkAgain('u1')
  await new Promise((r) => setTimeout(r, 5))
  expect(asked.length).toBe(1)
  answer(Response.json({ ok: true, state: 'went', at: 1 }))
  await first
  expect(getState().outbox.map((o) => o.cid)).toEqual(['ok1'])
  expect(sends).toBe(0)
})
