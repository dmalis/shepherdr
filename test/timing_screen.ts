// bun test/timing_screen.ts <page url> <chrome> <scratch dir>
// The timing harness's screen (test/timing.py): the real web app (web/dist, served by a throwaway service through
// web/demo/live.ts) in a headless Chrome, driven over the DevTools protocol.
//
// What the developer sees is a look: a check of the page itself (a task's row and the state its status icon says,
// the Proof switch's position), run in the page on every animation frame until it holds. It reports that frame's
// time: the frame that paints the page as the check found it ("drawn"). Lines on stdin (JSON):
//   {"look": id, "js": an expression over the page}  -> {"type": "look", "id", "at", "drawn"} once it holds
//   {"eval": id, "js": an expression}                 -> {"type": "eval", "id", "at", "value"}
//   "drop" / "open": the page leaves (about:blank, its socket closed with it) / comes back
// The page has helpers for looks: __row(title) (a task's row as drawn, or null), __ring(title) (what its status icon
// says), __text(title) (its words), __closeSockets() (the app's socket drops, and the app opens it again itself),
// __away (true: the network is gone, the app's socket can't open) and __lastMessage (when its last message came).
// It also prints a line per message on the app's socket (/api/ws), as timing_page.ts does, with the snapshot after it
// (web/shared/patch.ts's apply on the app's own messages), for the socket-side figures and the rig's own waits:
//   {"at": ms since the epoch it came, "type", "bytes" (UTF-8), "snapshot"}, and {"type": "ready"} once loaded.
import { apply } from '../web/shared/patch.ts'
import { join } from 'node:path'

const [url, chrome, scratch] = Bun.argv.slice(2)
const out = (o: object) => process.stdout.write(JSON.stringify(o) + '\n')

// runs in the page before its own scripts
const INIT = `(() => {
  const now = () => performance.timeOrigin + performance.now()
  const send = (o) => window.__timing(JSON.stringify(o))
  const Native = window.WebSocket
  const socks = new Set()
  // while __away (the network gone), the app's socket can't open: it goes to a closed port and fails, as offline
  class Timed extends Native {
    constructor(url, ...rest) {
      const ours = String(url).includes('api/ws')
      super(ours && window.__away ? 'ws://127.0.0.1:9/api/ws' : url, ...rest)
      if (!ours) return
      socks.add(this)
      this.addEventListener('close', () => socks.delete(this))
      this.addEventListener('message', (ev) => {
        if (typeof ev.data !== 'string') return
        window.__lastMessage = now()
        send({ at: window.__lastMessage, data: ev.data })
      })
    }
  }
  window.__away = false
  window.WebSocket = Timed
  window.__closeSockets = () => { for (const s of socks) s.close() }
  // a task's row as the list draws it: its title is the row's first line, and it takes up room on the page
  window.__row = (title) => {
    for (const r of document.querySelectorAll('[data-task-row]')) {
      const l1 = r.querySelector('.l1')
      if (l1 && l1.textContent.trim().endsWith(title) && r.getClientRects().length) return r
    }
    return null
  }
  window.__ring = (title) => window.__row(title)?.querySelector('.tring')?.getAttribute('aria-label') ?? null
  window.__text = (title) => window.__row(title)?.innerText ?? null
  // looks: each checked in every frame's callback, before that frame paints, so a look that holds there is on screen
  const looks = new Map()
  window.__look = (id, fn) => { looks.set(id, fn); if (looks.size === 1) requestAnimationFrame(tick) }
  function tick() {
    const drawn = now()
    for (const [id, fn] of looks) {
      let ok = false
      try { ok = !!fn() } catch { ok = false }
      if (ok) { looks.delete(id); send({ look: id, drawn }) }
    }
    if (looks.size) requestAnimationFrame(tick)
  }
})()`

const profile = join(scratch, 'chrome-screen')
const browser = Bun.spawn([chrome, '--headless=new', '--no-sandbox', '--disable-gpu', '--use-mock-keychain', '--password-store=basic',
  '--window-size=1280,900', `--user-data-dir=${profile}`, '--remote-debugging-port=0', 'about:blank'],
  { stdout: 'ignore', stderr: 'ignore' })
process.on('SIGTERM', () => { browser.kill(); process.exit(0) })

// Chrome picks its own port and names it in DevToolsActivePort
type Target = { type: string; webSocketDebuggerUrl: string }
let target: Target | undefined
for (let i = 0; i < 400 && !target; i++) {
  try {
    const port = (await Bun.file(join(profile, 'DevToolsActivePort')).text()).split('\n')[0]
    target = ((await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()) as Target[]).find((t) => t.type === 'page')
  } catch { /* not up yet */ }
  if (!target) await Bun.sleep(50)
}
if (!target) { console.error('Chrome never opened its page'); browser.kill(); process.exit(1) }

const cdp = new WebSocket(target.webSocketDebuggerUrl)
let id = 0
const answers = new Map<number, (m: { result?: { result?: { value?: unknown } } }) => void>()
const call = (method: string, params: object = {}, then?: (m: { result?: { result?: { value?: unknown } } }) => void) => {
  if (then) answers.set(id + 1, then)
  cdp.send(JSON.stringify({ id: ++id, method, params }))
}
let snap: unknown = null
cdp.onmessage = (e) => {
  const m = JSON.parse(String(e.data))
  if (m.id && answers.has(m.id)) { answers.get(m.id)!(m); answers.delete(m.id); return }
  if (m.method === 'Page.loadEventFired') return out({ at: Date.now(), type: 'ready' })
  if (m.method !== 'Runtime.bindingCalled' || m.params.name !== '__timing') return
  const got = JSON.parse(m.params.payload) as { at?: number; data?: string; look?: string; drawn?: number }
  if (got.look) return out({ type: 'look', id: got.look, at: got.drawn, drawn: got.drawn })
  const data = got.data!
  const msg = JSON.parse(data)
  const base = { at: got.at, type: msg.type, bytes: Buffer.byteLength(data) }
  if (msg.type === 'snapshot') snap = msg.snapshot
  else if (msg.type === 'patch' && snap) snap = apply(snap as never, msg.patch)
  else return out(base)
  out({ ...base, snapshot: snap })
}
cdp.onopen = () => {
  call('Runtime.enable')
  call('Page.enable')
  call('Runtime.addBinding', { name: '__timing' })
  call('Page.addScriptToEvaluateOnNewDocument', { source: INIT })
  call('Page.navigate', { url })
}
cdp.onclose = () => { browser.kill(); process.exit(0) }

for await (const line of console) {
  const w = line.trim()
  if (w === 'drop') { snap = null; call('Page.navigate', { url: 'about:blank' }); continue }
  if (w === 'open') { call('Page.navigate', { url }); continue }
  if (!w) continue
  const ask = JSON.parse(w) as { look?: string; eval?: string; js: string }
  if (ask.look) call('Runtime.evaluate', { expression: `window.__look(${JSON.stringify(ask.look)}, () => (${ask.js}))` })
  else if (ask.eval) {
    const e = ask.eval
    call('Runtime.evaluate', { expression: ask.js, returnByValue: true }, (m) => out({ type: 'eval', id: e, at: Date.now(), value: m.result?.result?.value ?? null }))
  }
}
