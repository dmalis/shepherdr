// dmalis/shepherdr#313: a send the server says no to is never shown as sent. dmalis/shepherdr#598: and once it was
// asked, a no is not proof it never went in (the service turns an exception into a 400, maybe after the paste), so it
// is not yet confirmed with its words, never Send again: the service's 4xx, an answer whose body says `ok: false`, any
// other HTTP error and an answer that can't be read. Only a plain yes is sent.
import { afterEach, expect, test } from 'bun:test'
import { getState, setOutbox } from './kernel.ts'
import { showsAs } from './outbox.ts'
import { send } from './send.ts'

const was = globalThis.fetch
afterEach(() => {
  globalThis.fetch = was
  setOutbox(() => [])
})

/** the server answers every send so; what the outbox then shows for it, and how many sends it was asked */
async function sentWith(answer: () => Response) {
  let asked = 0
  globalThis.fetch = (async (_u: string, o: { body: string }) => {
    if (JSON.parse(o.body).type !== 'send') return new Response('{"ok":true}')
    asked++
    return answer()
  }) as unknown as typeof fetch
  const posted = send('p:shop', 'p:shop', 'hello')!
  for (let i = 0; i < 100; i++) {
    const o = getState().outbox.find((x) => x.cid === posted.cid)
    if (o && o.state !== 'sending') return { ...o, asked }
    await Bun.sleep(10)
  }
  return { ...getState().outbox.find((x) => x.cid === posted.cid)!, asked }
}

test('an answer that says ok: false is not yet confirmed, with its words, never Send again', async () => {
  const o = await sentWith(() => Response.json({ ok: false, error: "That agent isn't running." }))
  expect(o).toMatchObject({ state: 'unsure', error: "That agent isn't running.", asked: 1 })
  expect(showsAs(o)).toEqual({ unsure: "That agent isn't running." })
})

test("the service's refusal (a 400 with its words) is not yet confirmed", async () => {
  expect(await sentWith(() => new Response("That agent isn't running.", { status: 400 }))).toMatchObject({ state: 'unsure', error: "That agent isn't running.", asked: 1 })
})

test('a generic HTTP error and an answer that cannot be read are not yet confirmed, asked once', async () => {
  expect(await sentWith(() => new Response('Internal Server Error', { status: 500 }))).toMatchObject({ state: 'unsure', asked: 1 })
  // a proxy's 502 (the network, once a retry): asked once all the same, it may have gone in
  expect(await sentWith(() => new Response('Bad Gateway', { status: 502 }))).toMatchObject({ state: 'unsure', asked: 1 })
  expect(await sentWith(() => new Response('<html>proxy</html>', { status: 200 }))).toMatchObject({ state: 'unsure', error: "Shepherdr's answer couldn't be read.", asked: 1 })
  expect(await sentWith(() => Response.json({ waiting: true }))).toMatchObject({ state: 'unsure', asked: 1 })
  // an answer whose fields are not what a send answers: its no without words, a yes held in a way no send is
  expect(await sentWith(() => Response.json({ ok: false, error: {} }))).toMatchObject({ state: 'unsure', error: "Shepherdr said it didn't go in.", asked: 1 })
  expect(await sentWith(() => Response.json({ ok: true, waiting: 'yes', waitsFor: 'unknown' }))).toMatchObject({ state: 'unsure', error: "Shepherdr's answer couldn't be read.", asked: 1 })
  expect(await sentWith(() => Response.json({ ok: true, waiting: true, waitsFor: 'later' }))).toMatchObject({ state: 'unsure', asked: 1 })
  expect(await sentWith(() => Response.json({ ok: true, at: 'now' }))).toMatchObject({ state: 'unsure', asked: 1 })
  expect(await sentWith(() => Response.json([]))).toMatchObject({ state: 'unsure', asked: 1 })
  // an error whose body's error is not words: its words are not made up from it, and it is not yet confirmed
  expect(await sentWith(() => Response.json({ error: { message: 'Bad gateway' } }, { status: 502 }))).toMatchObject({ state: 'unsure', error: 'Something went wrong.', asked: 1 })
})

test('a plain yes is sent', async () => {
  expect(await sentWith(() => Response.json({ ok: true, at: 1 }))).toMatchObject({ state: 'sent', dispatch: 'maybe', asked: 1 })
})

test("layer 12c: refused before anything was typed (notSent) is not delivered, with Send again under the same id", async () => {
  const o = await sentWith(() => Response.json({ ok: false, notSent: true, error: 'Not sent: a message chat:x with other words is recorded already.' }))
  expect(o).toMatchObject({ state: 'failed', dispatch: 'none', error: 'Not sent: a message chat:x with other words is recorded already.', asked: 1 })
  expect(showsAs(o)).toEqual({ failed: 'Not sent: a message chat:x with other words is recorded already.' })
  // only that plain no: notSent that isn't true stays not yet confirmed
  expect(await sentWith(() => Response.json({ ok: false, notSent: 'yes', error: 'x' }))).toMatchObject({ state: 'unsure', asked: 1 })
})
