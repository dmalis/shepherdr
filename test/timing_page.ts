// bun test/timing_page.ts <port> <token file>
// The timing harness's page (test/timing.py): connects to a throwaway service's WebSocket as a page on screen does,
// keeps the snapshot as a page keeps it (web/shared/patch.ts's apply), and prints a line per message, as soon as it
// comes: {"at": ms since the epoch, "type", "bytes" (UTF-8), "snapshot": the whole snapshot after it (snapshot and patch only)}.
// A lost socket is opened again as the page's link does (web/src/link.ts: at once, then 0.5, 1, 2 and 3 s apart).
// Lines on stdin: "drop" closes the socket and keeps it closed (a tab gone); "open" opens it again; each prints
// {"at", "type": "closed" | "opening"}, and a socket that opens prints {"at", "type": "open"}.
import { apply } from '../web/shared/patch.ts'

const [port, tokenFile] = Bun.argv.slice(2)
const token = (await Bun.file(tokenFile).text()).trim()
const BACKOFF = [0, 500, 1000, 2000, 3000]
let snap: unknown = null
let ws = null as WebSocket | null
let wanted = true, tries = 0

const at = () => performance.timeOrigin + performance.now()
const say = (o: object) => process.stdout.write(JSON.stringify({ at: at(), ...o }) + '\n')

const open = () => {
  say({ type: 'opening' })
  const s = new WebSocket(`ws://127.0.0.1:${port}/api/ws`, { headers: { authorization: `Bearer ${token}`, host: `127.0.0.1:${port}` } } as any)
  ws = s
  s.onopen = () => {
    tries = 0
    say({ type: 'open' })
    s.send(JSON.stringify({ type: 'watch', chats: [], term: null, visible: true, push: null }))
  }
  s.onmessage = (e) => {
    const t = at()
    const text = String(e.data)
    const m = JSON.parse(text)
    if (m.type === 'snapshot') snap = m.snapshot
    else if (m.type === 'patch' && snap) snap = apply(snap, m.patch)
    else { process.stdout.write(JSON.stringify({ at: t, type: m.type, bytes: Buffer.byteLength(text) }) + '\n'); return }
    process.stdout.write(JSON.stringify({ at: t, type: m.type, bytes: Buffer.byteLength(text), snapshot: snap }) + '\n')
  }
  s.onclose = () => {
    if (ws !== s) return
    ws = null
    say({ type: 'closed' })
    if (wanted) setTimeout(open, BACKOFF[Math.min(tries++, BACKOFF.length - 1)])
  }
}
open()

for await (const line of console) {
  const w = line.trim()
  if (w === 'drop') { wanted = false; const s: WebSocket | null = ws; ws = null; s?.close(); say({ type: 'closed' }) }
  else if (w === 'open') { wanted = true; tries = 0; open() }
}
