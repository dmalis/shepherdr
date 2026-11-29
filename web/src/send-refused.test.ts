// dmalis/shepherdr#313: a send the server says no to is a failed bubble with its words and Retry, never one shown as
// sent: the service's 4xx with plain words, and an answer whose body says `ok: false` (as the demo's ?case=fail gave).
import { afterEach, expect, test } from 'bun:test'
import { getState, setOutbox } from './kernel.ts'
import { send } from './send.ts'

const was = globalThis.fetch
afterEach(() => {
  globalThis.fetch = was
  setOutbox(() => [])
})

/** the server answers every send so; what the outbox then shows for it */
async function sentWith(answer: () => Response) {
  globalThis.fetch = (async (_u: string, o: { body: string }) => (JSON.parse(o.body).type === 'send' ? answer() : new Response('{"ok":true}'))) as unknown as typeof fetch
  const posted = send('p:shop', 'p:shop', 'hello')!
  for (let i = 0; i < 100; i++) {
    const o = getState().outbox.find((x) => x.cid === posted.cid)
    if (o && o.state !== 'sending') return o
    await Bun.sleep(10)
  }
  return getState().outbox.find((x) => x.cid === posted.cid)
}

test('an answer that says ok: false is a failed send, with its words', async () => {
  expect(await sentWith(() => Response.json({ ok: false, error: "That agent isn't running." }))).toMatchObject({ state: 'failed', error: "That agent isn't running." })
})

test("the service's refusal (a 400 with its words) is a failed send", async () => {
  expect(await sentWith(() => new Response("That agent isn't running.", { status: 400 }))).toMatchObject({ state: 'failed', error: "That agent isn't running." })
})

test('a plain yes is sent', async () => {
  expect(await sentWith(() => Response.json({ ok: true, at: 1 }))).toMatchObject({ state: 'sent' })
})
