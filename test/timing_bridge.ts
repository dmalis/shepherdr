// bun test/timing_bridge.ts <db> <chrome> <scratch dir> [--runs N] [--way bridge|compiled|lean|direct]
// The bridge measurement of the core rebuild's baseline (fork/specs/communication.md, "How the Bun service reaches the
// store" and Build order row 1). A stand-in for the service, built only of what the service already uses: a watch on
// the writer's wake file, a child process started as service/spawn.ts starts one, a WebSocket to a page, and a real
// headless Chrome page that draws the patch. Each run: the Python writer commits one change and wakes; the stand-in
// reads the changed rows; it sends them as one patch; the page puts them on screen and reports the frame after.
// Ways to read: bridge (a fresh shepherdr-task process as installed: test/timing_store.py read --as-task, its package
// from $TIMING_TASK_BIN, a copy with no bytecode kept, as the installed one keeps none: sys.dont_write_bytecode),
// compiled (the same with the package's bytecode already there: what compiling it at install would give), lean (a
// fresh Python that imports only sqlite3: the cheapest a bridge command could be) and direct (bun:sqlite, read-only,
// in the service's own process: the spec's second way). Every Python way finds the standard library's own bytecode,
// as any Python does.
// Prints one JSON line per run: {n, way, committed, woken, read, sent, rendered} (ms since the epoch), then {done}.
import { watch } from 'node:fs'
import { join, dirname } from 'node:path'
import { Database } from 'bun:sqlite'
import { spawn } from '../service/spawn.ts'

const args = Bun.argv.slice(2)
const [db, chrome, scratch] = args
const opt = (name: string, d: string) => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : d }
const runs = Number(opt('--runs', '40'))
const way = opt('--way', 'bridge')
const here = dirname(new URL(import.meta.url).pathname)
const store = join(here, 'timing_store.py')
const wakeFile = join(scratch, 'wake')
await Bun.write(wakeFile, '')

// the direct way's one read module: read-only, a busy timeout, the schema version checked first
let direct: Database | null = null
if (way === 'direct') {
  direct = new Database(db, { readonly: true })
  direct.exec('PRAGMA busy_timeout = 5000')
  const v = (direct.query('PRAGMA user_version').get() as { user_version: number }).user_version
  if (v !== 1) throw new Error(`schema version ${v}, not 1: the bridge would be used`)
}

type Conv = { id: string; state: string; revision: number; envelopes: unknown[] }
const readDirect = (after: number): { seq: number; conversations: Conv[] } => {
  const rows = direct!.query('SELECT seq, kind, subject FROM changes WHERE seq > ? ORDER BY seq').all(after) as { seq: number; kind: string; subject: string }[]
  const seq = rows.length ? rows[rows.length - 1].seq : after
  const subjects = [...new Set(rows.filter((r) => r.kind === 'conversation').map((r) => r.subject))]
  const conversations: Conv[] = []
  for (const s of subjects) {
    const c = direct!.query('SELECT id, state, revision FROM conversations WHERE id = ?').get(s) as Conv | null
    if (!c) continue
    const envs = (direct!.query('SELECT id, act, kind, body FROM envelopes WHERE conversation = ? ORDER BY made').all(s) as { id: string }[])
      .map((e) => ({ ...e, marks: direct!.query('SELECT recipient, state FROM marks WHERE envelope = ?').all(e.id) }))
    conversations.push({ ...c, envelopes: envs })
  }
  return { seq, conversations }
}

const readChild = async (after: number) => {
  const cmd = way === 'lean' ? ['python3', store, 'read', db, String(after)] : ['python3', store, 'read', db, String(after), '--as-task']
  const p = spawn(cmd, { env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' }, stderr: 'pipe' })
  const out = await new Response(p.stdout).text()
  if ((await p.exited) !== 0) throw new Error(`the read failed: ${await new Response(p.stderr).text()}`)
  return JSON.parse(out) as { seq: number; conversations: Conv[] }
}

// the page: draws each patch into a list, then reports the time of the frame after it (two animation frames: the
// first runs before the paint that shows it)
const PAGE = `<!doctype html><meta charset="utf-8"><ul id="l"></ul><script>
const ws = new WebSocket('ws://' + location.host + '/ws')
ws.onmessage = (e) => {
  const p = JSON.parse(e.data)
  const l = document.getElementById('l')
  for (const c of p.conversations) {
    let li = document.getElementById(c.id)
    if (!li) { li = document.createElement('li'); li.id = c.id; l.prepend(li) }
    li.textContent = c.id + ' r' + c.revision + ': ' + c.envelopes.map((x) => x.kind + ' ' + x.marks.map((m) => m.recipient + '=' + m.state).join(',')).join(' | ')
  }
  requestAnimationFrame(() => requestAnimationFrame(() => ws.send(JSON.stringify({ n: p.n, rendered: performance.timeOrigin + performance.now() }))))
}
ws.onopen = () => ws.send(JSON.stringify({ ready: true }))
</script>`

let page: Bun.ServerWebSocket<unknown> | null = null
let ready: () => void
const isReady = new Promise<void>((r) => { ready = r })
const renders = new Map<number, (t: number) => void>()
const server = Bun.serve({
  hostname: '127.0.0.1', port: 0,
  fetch(req, srv) {
    if (new URL(req.url).pathname === '/ws') return srv.upgrade(req) ? undefined : new Response('no', { status: 400 })
    return new Response(PAGE, { headers: { 'content-type': 'text/html' } })
  },
  websocket: {
    message(ws, m) {
      const d = JSON.parse(String(m))
      if (d.ready) { page = ws; ready() } else renders.get(d.n)?.(d.rendered)
    },
  },
})
const browser = Bun.spawn([chrome, '--headless=new', '--no-sandbox', '--disable-gpu', '--use-mock-keychain', '--password-store=basic',
  `--user-data-dir=${join(scratch, 'chrome')}`, '--remote-debugging-port=0', `http://127.0.0.1:${server.port}/`], { stdout: 'ignore', stderr: 'ignore' })
const giveUp = setTimeout(() => { console.error('timed out'); browser.kill(); process.exit(1) }, 30_000 + runs * 5_000)
await isReady

const writer = Bun.spawn(['python3', store, 'write', db, wakeFile], { stdin: 'pipe', stdout: 'pipe', stderr: 'inherit' })
const lines = writer.stdout.pipeThrough(new TextDecoderStream()).getReader()
let buf = ''
const nextLine = async () => {
  while (!buf.includes('\n')) { const { value, done } = await lines.read(); if (done) throw new Error('the writer ended'); buf += value }
  const i = buf.indexOf('\n'); const l = buf.slice(0, i); buf = buf.slice(i + 1); return l
}

// the service's side: a wake starts one drain from the cursor; a wake during a drain brings one more after it
let cursor = Number((new Database(db, { readonly: true }).query('SELECT COALESCE(MAX(seq), 0) AS s FROM changes').get() as { s: number }).s)
let draining = false, again = false
let wokenAt: number | null = null  // the first wake since the last patch
const drain = async () => {
  if (draining) { again = true; return }
  draining = true
  do {
    again = false
    const t = Date.now()
    const got = way === 'direct' ? readDirect(cursor) : await readChild(cursor)
    const r = Date.now()
    if (got.seq === cursor) continue
    cursor = got.seq
    const n = sent.length
    sent.push({ woken: wokenAt ?? t, read: r, sent: Date.now() })
    wokenAt = null
    page!.send(JSON.stringify({ n, ...got }))
  } while (again)
  draining = false
}
const sent: { woken: number; read: number; sent: number }[] = []
watch(dirname(wakeFile), (_e, name) => { if (name === 'wake') { wokenAt ??= Date.now(); void drain() } })

for (let n = 0; n < runs; n++) {
  const rendered = new Promise<number>((r) => renders.set(n, r))
  writer.stdin.write('go\n')
  await writer.stdin.flush()
  const { committed } = JSON.parse(await nextLine())
  const at = await rendered
  console.log(JSON.stringify({ n, way, committed, ...sent[n], rendered: at }))
  // a pause like a person's between changes, so one run's work never overlaps the next
  await Bun.sleep(150 + Math.random() * 150)
}
clearTimeout(giveUp)
writer.stdin.end()
browser.kill()
await browser.exited
server.stop(true)
console.log(JSON.stringify({ done: runs }))
process.exit(0)
