// The demo's days (?case=…) as a browser meets them: each page keeps the day it was opened with, even with two demos
// on one host (dmalis/shepherdr#466), a send on ?case=fail fails as the service's would (#313), and a row can be
// changed while a page is open (#383, POST /demo/change). A day's own tasks taking Merge and Restart (#407): cards.test.ts.
// Needs the built app (bun run build): the start page is web/dist's.
import { afterAll, expect, test } from 'bun:test'

type Demo = { url: string; port: number; stop: () => Promise<void> }
const running: Demo[] = []
afterAll(async () => { for (const d of running) await d.stop() })

/** a demo of its own on a free port (its first line names it) */
async function demo(): Promise<Demo> {
  const child = Bun.spawn(['bun', 'web/demo/serve.ts', '0'], { stdout: 'pipe', stderr: 'ignore' })
  const reader = child.stdout.getReader()
  let out = ''
  while (!/demo on (http:\/\/[\d.]+:(\d+))\//.test(out)) {
    const { value, done } = await reader.read()
    if (done) throw new Error('the demo did not start')
    out += new TextDecoder().decode(value)
  }
  const [, url, port] = /demo on (http:\/\/[\d.]+:(\d+))\//.exec(out)!
  const d = { url: url!, port: Number(port), stop: async () => { child.kill(); await child.exited } }
  running.push(d)
  return d
}

/** a browser's cookies for one host: by name only, whatever the port (RFC 6265: cookies don't isolate by port) */
class Jar {
  kept = new Map<string, string>()
  take(r: Response) { for (const c of r.headers.getSetCookie()) { const [pair] = c.split(';'); const i = pair!.indexOf('='); this.kept.set(pair!.slice(0, i), pair!.slice(i + 1)) } }
  /** what the page's own script (keep-case.ts) writes: `name=value; Path=/…` */
  write(line: string) { const [pair] = line.split(';'); const i = pair!.indexOf('='); this.kept.set(pair!.slice(0, i), pair!.slice(i + 1)) }
  get header() { return [...this.kept].map(([k, v]) => `${k}=${v}`).join('; ') }
}

/** a page opened at this address: its start page, the cookie its first script writes, then its socket's snapshots */
async function open(d: Demo, jar: Jar, address: string) {
  const r = await fetch(`${d.url}${address}`, { headers: { accept: 'text/html', cookie: jar.header } })
  jar.take(r)
  const html = await r.text()
  // the keep-case script's own line: run as a browser would, with this tab's address
  const script = /<script>((?:(?!<\/script>)[\s\S])*?sessionStorage(?:(?!<\/script>)[\s\S])*?)<\/script>/.exec(html)?.[1]
  if (script) {
    const g = globalThis as Record<string, unknown>
    const was = { location: g.location, sessionStorage: g.sessionStorage, document: g.document }
    const doc = { set cookie(v: string) { jar.write(v) }, get cookie() { return jar.header } }
    g.location = new URL(`${d.url}${address}`)
    g.sessionStorage = { getItem: () => null, setItem: () => undefined }
    g.document = doc
    try { new Function(script)() } finally { Object.assign(g, was) }
  }
  const snaps: any[] = []
  let ws!: WebSocket
  /** the page's socket (again: the app opens a new one after a dropped link, its start page untouched) */
  const connect = async () => {
    ws?.close()
    snaps.length = 0
    ws = new WebSocket(`${d.url.replace('http:', 'ws:')}/api/ws`, { headers: { cookie: jar.header } } as any)
    ws.onmessage = (e) => { const m = JSON.parse(String(e.data)); if (m.type === 'snapshot') snaps.push(m.snapshot) }
    await new Promise<void>((ok, no) => { ws.onopen = () => ok(); ws.onerror = () => no(new Error('the demo socket failed')) })
    for (let i = 0; i < 50 && !snaps.length; i++) await Bun.sleep(20)
  }
  await connect()
  // the page's own calls carry its cookies, as a browser's fetch does
  const act = (body: Record<string, unknown>) => fetch(`${d.url}/api/action`, { method: 'POST', headers: { cookie: jar.header, 'content-type': 'application/json' }, body: JSON.stringify(body) })
  const until = async (ok: (s: any) => boolean) => { for (let i = 0; i < 100 && !ok(snaps.at(-1)); i++) await Bun.sleep(20); return snaps.at(-1) }
  return { snaps, act, until, connect, close: () => ws.close() }
}

const tasksOf = (s: any) => (s.tasks as { id: string; status: string }[])

test('#466: two demos on one host each keep the day their page was opened with', async () => {
  const [a, b] = await Promise.all([demo(), demo()])
  const jar = new Jar()
  // a's page on the empty day, then b's on the normal day, in one browser
  const pa = await open(a, jar, '/?case=empty')
  const pb = await open(b, jar, '/')
  expect(tasksOf(pa.snaps[0])).toHaveLength(0)
  expect(tasksOf(pb.snaps[0]).length).toBeGreaterThan(0)
  // a's link drops and its socket opens again: still the empty day, though b's start page came after it
  await pa.connect()
  expect(tasksOf(pa.snaps[0])).toHaveLength(0)
  // and a's own calls are a's day's: a slow Files on b's ?case=slowfiles doesn't slow a's
  await open(b, jar, '/?case=slowfiles')
  const t0 = Date.now()
  await fetch(`${a.url}/api/files?space=p:mac-mini:shop&what=ls&path=`, { headers: { cookie: jar.header } })
  expect(Date.now() - t0).toBeLessThan(2000)
  for (const p of [pa, pb]) p.close()
})

test('#313: a send on ?case=fail fails as the service refuses one; a normal page beside it still sends', async () => {
  const d = await demo()
  const failing = await open(d, new Jar(), '/?case=fail')
  // the service's refusal: plain words with a 4xx, which the outbox shows as failed with Retry
  const r = await failing.act({ type: 'send', chat: 'p:mac-mini:shop', text: 'hello', cid: 'c-fail' })
  expect(r.status).toBe(400)
  expect(await r.text()).toBeTruthy()
  // another action on that day: its error in the answer, as before (a failed action's Report)
  expect(await (await failing.act({ type: 'accept', task: 'SHOP-12' })).json()).toMatchObject({ ok: false })
  // a second page on the normal day, opened later in another browser: it doesn't make the first one's sends go,
  // and its own go
  const normal = await open(d, new Jar(), '/')
  expect((await normal.act({ type: 'send', chat: 'p:mac-mini:shop', text: 'hello', cid: 'c-ok' })).status).toBe(200)
  expect((await failing.act({ type: 'send', chat: 'p:mac-mini:shop', text: 'again', cid: 'c-fail2' })).status).toBe(400)
  failing.close(); normal.close()
})

test('#383: POST /demo/change changes a named row while a page is open, and says so when there is none', async () => {
  const d = await demo()
  const p = await open(d, new Jar(), '/')
  const change = (body: unknown) => fetch(`${d.url}/demo/change`, { method: 'POST', body: JSON.stringify(body) })
  const r = await change({ tasks: 'SHOP-12', set: { name: 'Search, changed elsewhere', status: 'done' } })
  const done = await r.json()
  expect(done.ok).toBe(true)
  expect(done.days).toBeGreaterThan(0)
  const s = await p.until((x) => tasksOf(x).some((t: any) => t.name === 'Search, changed elsewhere'))
  expect(tasksOf(s).find((t) => t.id === 'SHOP-12')).toMatchObject({ status: 'done' })
  // gone from the list
  expect(await (await change({ tasks: 'SHOP-12', remove: true })).json()).toMatchObject({ ok: true })
  expect(tasksOf(await p.until((x) => !tasksOf(x).some((t) => t.id === 'SHOP-12'))).some((t) => t.id === 'SHOP-12')).toBe(false)
  // an agent's message, live in a chat being watched
  expect(await (await change({ say: 'p:mac-mini:shop', text: 'Changed while you looked' })).json()).toMatchObject({ ok: true })
  // nothing by that name: a 400 naming it, so a shot's step fails loudly
  const none = await change({ tasks: 'NOPE-1', set: { status: 'done' } })
  expect(none.status).toBe(400)
  expect(await none.text()).toContain('NOPE-1')
  // reloading the page starts the day over, as every change does
  const fresh = await open(d, new Jar(), '/')
  expect(tasksOf(fresh.snaps.at(-1)).some((t) => t.id === 'SHOP-12')).toBe(true)
  p.close(); fresh.close()
})
