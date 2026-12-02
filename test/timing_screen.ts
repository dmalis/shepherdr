// bun test/timing_screen.ts <page url> <chrome> <scratch dir>
// The timing harness's screen (test/timing.py): the real web app (web/dist, served by a throwaway service through
// web/demo/live.ts) in a headless Chrome, driven over the DevTools protocol. A script put in before the app's own
// times every message on the app's socket (/api/ws): when it came, and the frame after the app took it in ("drawn":
// two animation frames later, the first running before the paint that shows it; a render the app schedules for a
// frame or a task runs before the second). It prints a line per message, as timing_page.ts does, with the snapshot
// after it (web/shared/patch.ts's apply, on the app's own messages, so a test reads what this screen was given):
//   {"at": ms since the epoch it came, "drawn": ms since the epoch of that frame, "type", "bytes" (UTF-8), "snapshot"}
// and {"type": "ready"} once the page has loaded.
import { apply } from '../web/shared/patch.ts'
import { join } from 'node:path'

const [url, chrome, scratch] = Bun.argv.slice(2)
const out = (o: object) => process.stdout.write(JSON.stringify(o) + '\n')

// runs in the page before its own scripts: the listener goes on first, so it runs before the app's own onmessage
const INIT = `(() => {
  const Native = window.WebSocket
  const now = () => performance.timeOrigin + performance.now()
  class Timed extends Native {
    constructor(...args) {
      super(...args)
      if (!String(args[0]).includes('api/ws')) return
      this.addEventListener('message', (ev) => {
        if (typeof ev.data !== 'string') return
        const at = now()
        requestAnimationFrame(() => requestAnimationFrame(() => {
          const drawn = now()
          setTimeout(() => window.__timing(JSON.stringify({ at, drawn, data: ev.data })), 0)
        }))
      })
    }
  }
  window.WebSocket = Timed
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
const call = (method: string, params: object = {}) => cdp.send(JSON.stringify({ id: ++id, method, params }))
let snap: unknown = null
cdp.onmessage = (e) => {
  const m = JSON.parse(String(e.data))
  if (m.method === 'Page.loadEventFired') return out({ at: Date.now(), type: 'ready' })
  if (m.method !== 'Runtime.bindingCalled' || m.params.name !== '__timing') return
  const { at, drawn, data } = JSON.parse(m.params.payload) as { at: number; drawn: number; data: string }
  const msg = JSON.parse(data)
  const base = { at, drawn, type: msg.type, bytes: Buffer.byteLength(data) }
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
