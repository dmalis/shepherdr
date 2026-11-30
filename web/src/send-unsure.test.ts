// dmalis/shepherdr#598: a message the composer may have handed to Shepherdr keeps its one id and is never sent again by
// this screen: a lost answer, a reload, the live link coming back, its line's controls, the clock, an older screen's
// saved rows and a held one the server lost track of each leave it Not yet confirmed, with one POST in all. One that
// provably never went (its file didn't go up) is Not delivered, and Send again sends it by its first id. A message the
// outbox can't keep is not sent: the box keeps it.
// Only names main had too (send, retry, resumeSending, recheckWaiting, loadOutbox, expire, settle), so the same file
// runs against main for the before-check; the line's own controls are read from the chat plugin where it is drawn.
// In a real browser, through the message box: web/demo/send-check.ts.
import { afterEach, beforeEach, expect, test } from 'bun:test'
import { getState, setOutbox, setUI } from './kernel.ts'
import { expire, forgetDone, loadOutbox, partsOf, settle, showsAs, type Outgoing } from './outbox.ts'
import { attach, recheckWaiting, resumeSending, retry, send } from './send.ts'
import { wakeAll } from './uploads.ts'
import type { Chat } from '@shared/types.ts'

const K = 'p:shop'
const STORE = 'shepherdr.outbox.2'
const realFetch = globalThis.fetch
const g = globalThis as { localStorage?: unknown }
const realStorage = g.localStorage

/** the device's storage, a map; `refuse(n)`: the outbox's nth write from now on is refused (storage full) */
function storage() {
  const map = new Map<string, string>()
  let writes = 0
  let refuseAt = Infinity
  g.localStorage = {
    getItem: (k: string) => map.get(k) ?? null,
    setItem: (k: string, v: string) => {
      if (k === STORE && ++writes >= refuseAt) throw new DOMException('full', 'QuotaExceededError')
      map.set(k, v)
    },
    removeItem: (k: string) => map.delete(k),
  }
  return { map, refuse: (n: number) => (refuseAt = writes + n) }
}

/** Shepherdr behind a fake `POST /api/action` (and `api/upload`): every message POST counted */
let posts: Record<string, unknown>[] = []
let others: Record<string, unknown>[] = []
function serve(onSend: (b: Record<string, unknown>) => Response | Promise<Response>, onOther: (b: Record<string, unknown>) => Response = () => Response.json({ ok: true }), onUpload: () => Response = () => Response.json({ path: '/u/a.png' })) {
  globalThis.fetch = (async (u: string, init?: RequestInit) => {
    if (String(u).includes('api/upload')) return onUpload()
    const b = JSON.parse(String(init?.body)) as Record<string, unknown>
    if (b.type === 'send') {
      posts.push(b)
      return onSend(b)
    }
    others.push(b)
    return onOther(b)
  }) as unknown as typeof fetch
}

const tick = () => new Promise((r) => setTimeout(r, 5))
/** a barrier: every try waiting for its turn goes now (the network back, the page shown again), and the promises settle */
async function windows(n = 6) {
  for (let i = 0; i < n; i++) {
    wakeAll()
    await tick()
  }
}
async function until(ok: () => boolean) {
  for (let i = 0; i < 200 && !ok(); i++) await tick()
  expect(ok()).toBe(true)
}
const row = (cid: string) => getState().outbox.find((o) => o.cid === cid)
/** a reload: what the device kept, read as a new page reads it, and what a new page then does by itself */
async function reload() {
  forgetDone()
  const kept = loadOutbox()
  setOutbox(() => kept)
  resumeSending()
  await windows()
}

beforeEach(() => {
  posts = []
  others = []
  forgetDone()
  setUI({ offline: null, files: {}, reply: {} })
})
afterEach(async () => {
  globalThis.fetch = realFetch
  g.localStorage = realStorage
  setOutbox(() => [])
  setUI({ offline: null, files: {}, reply: {} })
})

test('its answer lost after Shepherdr took it: one POST, the same id, Not yet confirmed, through reconnect, reload, its controls and the clock', async () => {
  const st = storage()
  // Shepherdr takes it (one dispatch), and the answer is lost on the way back
  serve(() => {
    throw new TypeError('Failed to fetch')
  })
  const posted = send(K, K, 'deploy it')!
  await until(() => posts.length >= 1)
  // the windows a send went again in by itself
  await windows()
  // the live link drops and comes back
  setUI({ offline: Date.now() })
  await tick()
  setUI({ offline: null })
  await windows()
  // a reload from what the device kept
  expect(st.map.has(STORE)).toBe(true)
  await reload()
  await recheckWaiting()
  // its line's controls: Send again's own call, and the clock past every window there is
  retry(posted.cid)
  await windows()
  setOutbox((all) => expire(all, Date.now() + 2 * 60 * 60_000))
  resumeSending()
  retry(posted.cid)
  await windows()
  await reload()
  const mine = getState().outbox.filter((o) => o.chat === K)
  expect(posts.length).toBe(1)
  expect(posts[0]).toMatchObject({ cid: posted.cid, text: 'deploy it' })
  expect(mine.map((o) => o.cid)).toEqual([posted.cid])
  expect(mine[0]).toMatchObject({ state: 'unsure', text: 'deploy it' })
})

test('Not yet confirmed: neutral, its words and Remove, never Send again; Not delivered: red, Send again, real buttons', async () => {
  const { renderToStaticMarkup } = await import('react-dom/server')
  const { SendState } = await import('../plugins/chat/client.tsx')
  const unsure = { cid: 'u1', chat: K, text: 'deploy it', files: [], at: 1, state: 'unsure', dispatch: 'maybe', error: 'No answer from Shepherdr.' } as Outgoing
  const s = showsAs(unsure)
  const html = renderToStaticMarkup(SendState({ cid: 'u1', ...s }))
  expect(html).toContain('Not yet confirmed · No answer from Shepherdr.')
  expect(html).not.toContain('Send again')
  expect(html).toContain('<span id="sst-u1" class="c-mute">Not yet confirmed · No answer from Shepherdr.</span>')
  expect(html).toContain('<button type="button" class="lk" aria-describedby="sst-u1">Remove</button>')
  expect(html).not.toContain('Check again')
  expect(partsOf(unsure).map((m) => m.text)).toEqual(['deploy it'])
  const failed = renderToStaticMarkup(SendState({ cid: 'f1', failed: 'The file is gone.' }))
  expect(failed).toContain('<span id="sst-f1" class="c-red">Not delivered · The file is gone.</span>')
  // a button: Tab reaches it, Enter and Space press it
  expect(failed).toContain('<button type="button" class="lk" aria-describedby="sst-f1">Send again</button>')
})

test('a saved "sending" row from an older screen: Not yet confirmed after a reload, no POST', async () => {
  const st = storage()
  serve(() => Response.json({ ok: true, at: 1 }))
  st.map.set(STORE, JSON.stringify([{ cid: 'old1', chat: K, text: 'ship it', files: [], at: Date.now() - 60_000, state: 'sending', prior: [] }]))
  await reload()
  retry('old1')
  await windows()
  expect(posts.length).toBe(0)
  expect(row('old1')).toMatchObject({ state: 'unsure', text: 'ship it' })
})

test('a missing echo (an older screen\'s with `was`, and one of this screen\'s): Not yet confirmed, no POST', async () => {
  const st = storage()
  serve(() => Response.json({ ok: true, at: 1 }))
  st.map.set(STORE, JSON.stringify([{ cid: 'again', was: 'first', chat: K, text: 'ship it', files: [], at: Date.now() - 60_000, state: 'failed', lost: true, error: "It didn't show up in the chat." }]))
  await reload()
  retry('again')
  await windows()
  expect(row('again')).toMatchObject({ state: 'unsure', cid: 'again' })
  // sent, and it never came back from the log
  setOutbox((all) => [...all, { cid: 'gone', chat: K, text: 'and this', files: [], at: Date.now() - 10 * 60_000, serverAt: 1, state: 'sent', dispatch: 'maybe' } as Outgoing])
  setOutbox((all) => expire(all, Date.now()))
  retry('gone')
  await windows()
  await reload()
  expect(posts.length).toBe(0)
  expect(row('gone')).toMatchObject({ state: 'unsure', cid: 'gone' })
})

test('an unrelated message with the same words, the id guessed from them, or the log moving on never settle it', () => {
  const o = { cid: 'u1', chat: K, text: 'yes', files: [], at: 1_000, serverAt: 1_000, state: 'unsure', dispatch: 'maybe', error: 'No answer from Shepherdr.', prior: [] } as Outgoing
  const chat = (messages: Chat['messages']): Chat => ({ key: K, cli: 'Claude Code', messages }) as Chat
  const out = [o]
  for (const c of [
    chat([{ id: 'm1', who: 'you', text: 'yes', at: 1_500 }]),
    chat([{ id: 'm1', who: 'you', text: 'yes', at: 1_500, cid: 'u1' }]),
    chat([{ id: 'm1', who: 'you', text: 'yes', at: 1_500 }, { id: 'a1', who: 'agent', text: 'ok', at: 9_000 }, { id: 'm2', who: 'you', text: 'next', at: 99_000 }]),
  ]) {
    const left = settle(out, c, 200_000)
    expect(left.map((x) => [x.cid, x.state])).toEqual([['u1', 'unsure']])
    expect(expire(left, 200_000 + 70_000).map((x) => x.state)).toEqual(['unsure'])
    // and it still shows, its own bubble
    expect(partsOf(left[0]!, c).length).toBe(1)
  }
})

test('held for an answer, then unknown to Shepherdr: Not yet confirmed, and no message POST', async () => {
  storage()
  serve(() => Response.json({ ok: true, waiting: true, waitsFor: 'answer' }), (b) => Response.json(b.type === 'send-state' ? { ok: true, state: 'unknown' } : { ok: true }))
  setOutbox(() => [{ cid: 'w1', chat: K, text: 'and the linter', files: [], at: Date.now(), state: 'sent', dispatch: 'maybe', waiting: true, waitsFor: 'answer' } as Outgoing])
  await recheckWaiting()
  await recheckWaiting()
  await windows()
  expect(others.filter((b) => b.type === 'send-state').length).toBeGreaterThan(0)
  expect(posts.length).toBe(0)
  expect(row('w1')).toMatchObject({ state: 'unsure', cid: 'w1' })
})

test('dmalis/shepherdr#671: unknown while it went in, then went: it is sent after all, never a second POST', async () => {
  storage()
  let state = 'unknown'
  serve(() => Response.json({ ok: true }), (b) => Response.json(b.type === 'send-state' ? { ok: true, state, ...(state === 'went' ? { at: 1234 } : {}) } : { ok: true }))
  setOutbox(() => [{ cid: 'w2', chat: K, text: 'and the tests', files: [], at: Date.now(), state: 'sent', dispatch: 'maybe', waiting: true, waitsFor: 'answer' } as Outgoing])
  await recheckWaiting()
  expect(row('w2')).toMatchObject({ state: 'unsure' })
  // still unknown, or going in right now: it stays as it is, and is asked about again
  for (const s of ['unknown', 'sending']) {
    state = s
    await recheckWaiting()
    expect(row('w2')).toMatchObject({ state: 'unsure' })
  }
  state = 'went'
  await recheckWaiting()
  await windows()
  expect(row('w2')).toMatchObject({ state: 'sent', serverAt: 1234 })
  expect(row('w2')?.error).toBeUndefined()
  expect(showsAs(row('w2')!)).toEqual({ mark: 'sent' })
  expect(others.filter((b) => b.type === 'send-state').length).toBe(4)
  expect(posts.length).toBe(0)
})

test('dmalis/shepherdr#671: one an older page doubted as lost, kept on the device: asked again after a reload, and sent on went', async () => {
  const st = storage()
  serve(() => Response.json({ ok: true }), (b) => Response.json(b.type === 'send-state' ? { ok: true, state: 'went', at: 77 } : { ok: true }))
  // as the page before this fix saved it: not yet confirmed for the lost reason, without askAgain
  const old = { cid: 'o1', chat: K, text: 'the old one', files: [], at: Date.now() - 60_000, state: 'unsure', dispatch: 'maybe', error: 'Shepherdr lost track of it while it waited.' }
  st.map.set(STORE, JSON.stringify([old]))
  await reload()
  expect(row('o1')).toMatchObject({ state: 'unsure' })
  await recheckWaiting()
  expect(others.filter((b) => b.type === 'send-state' && b.cid === 'o1').length).toBe(1)
  expect(row('o1')).toMatchObject({ state: 'sent', serverAt: 77 })
  expect(posts.length).toBe(0)
})

test('dmalis/shepherdr#671: asked again, a doubt that is final stays: failed, or Shepherdr says no', async () => {
  storage()
  let answer: () => Response = () => Response.json({ ok: true, state: 'unknown' })
  serve(() => Response.json({ ok: true }), (b) => (b.type === 'send-state' ? answer() : Response.json({ ok: true })))
  setOutbox(() => [
    { cid: 'f1', chat: K, text: 'a', files: [], at: Date.now(), state: 'sent', dispatch: 'maybe', waiting: true, waitsFor: 'answer' } as Outgoing,
    { cid: 'f2', chat: K, text: 'b', files: [], at: Date.now(), state: 'sent', dispatch: 'maybe', waiting: true, waitsFor: 'answer' } as Outgoing,
  ])
  await recheckWaiting()
  answer = () => Response.json({ ok: true, state: 'failed', error: 'That agent isn’t running.' })
  await recheckWaiting()
  answer = () => Response.json({ ok: true, state: 'went', at: 1 })
  await recheckWaiting()
  expect(row('f1')).toMatchObject({ state: 'unsure', error: 'That agent isn’t running.' })
  expect(row('f2')).toMatchObject({ state: 'unsure', error: 'That agent isn’t running.' })
  expect(posts.length).toBe(0)
})

test('a generic HTTP error or an answer that cannot be read: one POST each, never Send again', async () => {
  storage()
  for (const answer of [() => new Response('Internal Server Error', { status: 500 }), () => new Response('not json', { status: 200 })]) {
    posts = []
    serve(answer)
    const p = send(K, K, 'hello')!
    await until(() => row(p.cid)?.state !== 'sending')
    await windows()
    retry(p.cid)
    await windows()
    expect(posts.length).toBe(1)
    const o = row(p.cid)!
    expect(o.state).toBe('unsure')
    expect('failed' in showsAs(o)).toBe(false)
  }
})

test('its file failed to go up before it was asked: Not delivered; Send again sends it by its first id, with its words and file', async () => {
  storage()
  let uploads = 0
  serve(() => Response.json({ ok: true, at: 1 }), undefined, () => (++uploads === 1 ? Response.json({ error: 'Upload refused' }, { status: 400 }) : Response.json({ path: '/u/a.png' })))
  attach(K, K, [new File(['x'], 'a.png', { type: 'image/png' })])
  const p = send(K, K, 'see this')!
  await until(() => row(p.cid)?.state === 'failed')
  expect(posts.length).toBe(0)
  expect(showsAs(row(p.cid)!)).toEqual({ failed: 'Upload refused' })
  retry(p.cid)
  await until(() => row(p.cid)?.state === 'sent')
  expect(posts.length).toBe(1)
  expect(posts[0]).toMatchObject({ type: 'send', cid: p.cid, chat: K, text: 'see this', attachments: ['/u/a.png'] })
})

test('the outbox cannot keep it: no POST, the box keeps its file and quoted reply', async () => {
  const st = storage()
  serve(() => Response.json({ ok: true, at: 1 }))
  const reply = { id: 'a7', text: 'Which one?', who: 'agent' as const }
  setUI({ files: { [K]: [{ name: 'a.png', id: 'f1', path: '/u/a.png' }] }, reply: { [K]: reply } })
  st.refuse(1)
  expect(send(K, K, 'this one')).toBeUndefined()
  await windows()
  expect(posts.length).toBe(0)
  expect(getState().outbox.filter((o) => o.chat === K)).toEqual([])
  expect(getState().ui.files[K]?.map((f) => f.name)).toEqual(['a.png'])
  expect(getState().ui.reply[K]).toEqual(reply)
})

test('kept, but the outbox cannot keep that it is about to go: not sent, Not delivered with Send again', async () => {
  const st = storage()
  serve(() => Response.json({ ok: true, at: 1 }))
  // the first write (it is in the outbox) is kept; the next (it goes now) is refused
  st.refuse(2)
  const p = send(K, K, 'this one')!
  await until(() => row(p.cid)?.state === 'failed')
  expect(posts.length).toBe(0)
  expect(row(p.cid)).toMatchObject({ state: 'failed', dispatch: 'none', error: "The browser couldn't save it, so it wasn't sent." })
  // storage works again and the page reloads: what the device kept still says "sending", and it doesn't go by itself
  st.refuse(Infinity)
  await reload()
  expect(posts.length).toBe(0)
  expect(row(p.cid)).toMatchObject({ state: 'failed', dispatch: 'none' })
  // Send again is the person's: by its first id
  retry(p.cid)
  await until(() => row(p.cid)?.state === 'sent')
  expect(posts.map((b) => b.cid)).toEqual([p.cid])
})

test('storage the browser blocks (its getter throws): nothing is sent, the box keeps it', async () => {
  serve(() => Response.json({ ok: true, at: 1 }))
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    get() {
      throw new DOMException('blocked', 'SecurityError')
    },
  })
  try {
    expect(send(K, K, 'this one')).toBeUndefined()
    await windows()
    expect(posts.length).toBe(0)
  } finally {
    Object.defineProperty(globalThis, 'localStorage', { configurable: true, writable: true, value: realStorage })
  }
})

// the chat's own seams this relies on: a suggested reply waits only on a send on its way (not one left for you to
// settle), and is used up only once the outbox kept it; the line under a bubble is held back only by its own next part
test('the seams in the chat plugin: suggested replies and the line under its bubble', async () => {
  const { readFileSync } = await import('node:fs')
  const src = readFileSync(new URL('../plugins/chat/client.tsx', import.meta.url), 'utf8')
  expect(src).toContain("const sending = useStore((s) => s.outbox.some((o) => o.chat === key && (o.state === 'sending' || o.state === 'sent')))")
  expect(src).toContain('if (send(key, key, t, false, true, undefined, bubbleQuote(chat, sug.id))) spent.add(sug.id)')
  expect(src).toContain('if (sc && (!nx || outCid(nx) !== sc)) out.push(<SendState')
  expect(src).toContain('const replied = useStore((s) => !!sg && s.outbox.some((o) => o.chat === key && o.reply?.id === sg.id))')
  expect(src).toContain('spent: spent.has(sg.id) || replied')
})

test('a browser page with no storage at all: nothing is sent, the box keeps it', async () => {
  serve(() => Response.json({ ok: true, at: 1 }))
  const w = globalThis as { window?: unknown }
  const hadWindow = 'window' in w
  g.localStorage = undefined
  w.window = globalThis
  try {
    expect(send(K, K, 'this one')).toBeUndefined()
    await windows()
    expect(posts.length).toBe(0)
  } finally {
    if (!hadWindow) delete w.window
    g.localStorage = realStorage
  }
})
