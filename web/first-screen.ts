// The first screen's script, as the built app sends it (fork #163, docs/design.md Performance: "Script for the first
// screen: 250 kB sent, compressed"): the page's own module script and every chunk it imports before it can run,
// followed through each chunk's static imports, counted as brotli with the build's own settings (web/compress.ts).
// What comes later (an `import()`) isn't counted. `bun web/first-screen.ts [dist]` after `bun run build` fails above the
// budget, and then says which module grew, in which chunk, and the imports that bring it in.
//
// The same commit counts the same here and on GitHub: each chunk is counted with every hashed file name in it made
// alike first. A name's hash follows its file's content, and some content follows the checkout (the changelog's chunk
// holds the git history it was built from, and a shallow clone has less), so the bytes sent differ by a few dozen
// between two checkouts of one commit. Brotli itself gives the same bytes under Node and Bun.
//
// What grew is told against web/first-screen.base.json, what the first screen held when it was last saved:
// `bun web/first-screen.ts --save` after making room. Gzip (a browser without brotli) is shown, not checked.
import { existsSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { brotliCompressSync } from 'node:zlib'
import { brotliOpts, worthIt } from './compress.ts'
import { MAP, type BuildMap } from './first-screen-map.ts'

/** docs/design.md's budget, which the check holds every build to */
export const BUDGET = 250 * 1024
/** under this much left, a passing check says what grew too */
const NEAR = 5 * 1024

export const BASE = fileURLToPath(new URL('./first-screen.base.json', import.meta.url))

export interface Chunk { file: string; raw: number; br: number; gz: number }
export interface Report { chunks: Chunk[]; raw: number; br: number; gz: number }
/** what the first screen held: its size, and each module's part of it */
export interface Base { br: number; modules: Record<string, number> }

/** the scripts a page loads before it can run: its module scripts and preloads, and what they import, in turn */
export function firstScripts(dist: string): string[] {
  const html = readFileSync(join(dist, 'index.html'), 'utf8')
  const start = [...html.matchAll(/<script\b[^>]*\btype="module"[^>]*\bsrc="([^"]+)"|<link\b[^>]*\brel="modulepreload"[^>]*\bhref="([^"]+)"/g)].map((m) => clean(m[1] ?? m[2]!))
  const seen = new Set<string>()
  const walk = (file: string) => {
    if (seen.has(file)) return
    seen.add(file)
    const js = readFileSync(join(dist, file), 'utf8')
    // static imports only (import … from "./x.js", import "./x.js", export … from "./x.js"); import("…") comes later
    for (const m of js.matchAll(/(?:^|[;}\s])(?:import|export)\s*(?:[\w$*{}\s,]+?\s*from\s*)?["'](\.\/[^"']+\.js)["']/g))
      walk(join(file, '..', m[1]!).replace(/^\.\//, ''))
  }
  start.forEach(walk)
  return [...seen]
}

const clean = (src: string) => src.replace(/^\.?\//, '')
const size = (p: string) => (existsSync(p) ? statSync(p).size : 0)

const HASH_CHARS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-'
/** the n-th stand-in for a hash: as random-looking as a real one (so it compresses as one does), and the same each time */
function standIn(n: number): string {
  let x = (n + 1) * 0x9e3779b1
  let s = ''
  for (let i = 0; i < 8; i++) (x = Math.imul(x ^ (x >>> 15), 0x2c1b3c6d) >>> 0, (s += HASH_CHARS[x & 63]))
  return s
}

/** every hashed file name in a chunk (name-AbC12_x9.js, as Vite names them) with a stand-in for its hash, by the order
 *  the hashes first appear in it (one hash named twice keeps one stand-in), so its count doesn't follow the content of
 *  the files it names */
export function unhashed(js: string): string {
  const seen = new Map<string, string>()
  return js.replace(/-([\w-]{8})\.(js|css)\b/g, (_, h: string, ext: string) => {
    if (!seen.has(h)) seen.set(h, standIn(seen.size))
    return `-${seen.get(h)}.${ext}`
  })
}

/** a script as sent with brotli, counted with its hashed names alike; one too small to gain is sent as it is */
export function sent(raw: Buffer): number {
  const even = Buffer.from(unhashed(raw.toString('utf8')))
  const br = brotliCompressSync(even, brotliOpts(even)).length
  return worthIt(even.length, br) ? br : raw.length
}

/** each first-screen script's size: as it is, sent with brotli, and its gzip copy (none: as it is) */
export function firstScreen(dist: string): Report {
  const chunks = firstScripts(dist).map((file) => {
    const p = join(dist, file)
    const raw = readFileSync(p)
    return { file, raw: raw.length, br: sent(raw), gz: size(p + '.gz') || raw.length }
  })
  const sum = (k: 'raw' | 'br' | 'gz') => chunks.reduce((s, c) => s + c[k], 0)
  return { chunks, raw: sum('raw'), br: sum('br'), gz: sum('gz') }
}

/** the build's map of what each chunk holds (first-screen-map.ts); none for a build made without it */
export function readMap(dist: string): BuildMap | null {
  try {
    return JSON.parse(readFileSync(join(dist, MAP), 'utf8')) as BuildMap
  } catch {
    return null
  }
}

/** each first-screen module's part of what is sent: its chunk's size shared by the bytes each module renders there */
export function shares(r: Report, map: BuildMap): Record<string, number> {
  const br = new Map(r.chunks.map((c) => [c.file, c.br]))
  const rendered = new Map<string, number>()
  for (const m of Object.values(map.modules)) if (br.has(m.chunk)) rendered.set(m.chunk, (rendered.get(m.chunk) ?? 0) + m.size)
  const out: Record<string, number> = {}
  for (const [id, m] of Object.entries(map.modules))
    if (br.has(m.chunk) && m.size) out[id] = Math.round((m.size / rendered.get(m.chunk)!) * br.get(m.chunk)!)
  return out
}

/** the chain of static imports from the page to a module: why it is in the first screen */
export function via(map: BuildMap, id: string): string[] {
  const from = new Map<string, string>([[map.entry, '']])
  const queue = [map.entry]
  while (queue.length && !from.has(id)) {
    const m = queue.shift()!
    for (const i of map.modules[m]?.imports ?? []) if (!from.has(i)) (from.set(i, m), queue.push(i))
  }
  if (!from.has(id)) return []
  const chain: string[] = []
  for (let c = id; c; c = from.get(c)!) chain.unshift(c)
  return chain
}

/** the parts that come later and import a module too: such a module comes whole, with what only they use */
export function laterUsers(map: BuildMap, first: Set<string>, id: string): string[] {
  return Object.entries(map.modules).filter(([, m]) => !first.has(m.chunk) && m.imports.includes(id)).map(([u]) => u)
}

export interface Growth { id: string; chunk: string; was: number; now: number; via: string[]; later: string[]; lazy: boolean }

/** the first-screen modules that grew since the base, or came into it, most first */
export function grew(r: Report, map: BuildMap, base: Base): Growth[] {
  const now = shares(r, map)
  const first = new Set(r.chunks.map((c) => c.file))
  return Object.entries(now)
    .map(([id, n]) => ({ id, n, was: base.modules[id] ?? 0 }))
    .filter((x) => x.n - x.was > 0)
    .sort((a, b) => b.n - b.was - (a.n - a.was))
    .map(({ id, n, was }) => ({ id, chunk: map.modules[id]!.chunk, was, now: n, via: via(map, id), later: laterUsers(map, first, id), lazy: !!map.modules[id]!.lazy }))
}

const kB = (n: number) => `${(n / 1024).toFixed(1)} kB`
const short = (id: string) => id.replace(/^web\//, '')

/** what a failed check says: the modules that grew most, each with its chunk and the imports that bring it in */
export function explain(r: Report, map: BuildMap | null, base: Base | null, top = 5): string[] {
  if (!map) return ['(this build has no map of its chunks, so what grew is unknown: build with web/vite.config.ts)']
  if (!base) return ['(no web/first-screen.base.json to compare with: what grew is unknown)']
  const g = grew(r, map, base).slice(0, top)
  if (!g.length) return [`nothing grew since web/first-screen.base.json (${kB(base.br)})`]
  const out = [`what grew since web/first-screen.base.json was saved at ${kB(base.br)}:`]
  for (const x of g) {
    out.push(`  ${`+${kB(x.now - x.was)}`.padStart(9)}  ${short(x.id)}  ${x.was ? `${kB(x.was)} → ${kB(x.now)}` : 'new in the first screen'}, in ${x.chunk}`)
    if (x.via.length > 1) out.push(`              brought in by ${x.via.slice(1, -1).map(short).join(' → ') || 'the page'}`)
    if (x.later.length) out.push(`              also imported by a part that comes later (${x.later.slice(0, 2).map(short).join(', ')}${x.later.length > 2 ? ', …' : ''}): the whole file comes with the first screen, so move what only that part needs into a file of its own`)
    else if (x.lazy) out.push('              also fetched with import() somewhere, which saves nothing while a static import holds it here')
  }
  return out
}

export function readBase(path = BASE): Base | null {
  try {
    return JSON.parse(readFileSync(path, 'utf8')) as Base
  } catch {
    return null
  }
}

/** the base to save: the first screen's size and each module's part, one per line so a change diffs by module */
export function baseText(r: Report, map: BuildMap): string {
  const s = shares(r, map)
  const ids = Object.keys(s).sort()
  return `{\n  "br": ${r.br},\n  "modules": {\n${ids.map((id) => `    ${JSON.stringify(id)}: ${s[id]}`).join(',\n')}\n  }\n}\n`
}

if (import.meta.main) {
  const args = process.argv.slice(2)
  const save = args.includes('--save')
  const dist = args.find((a) => !a.startsWith('--')) ?? fileURLToPath(new URL('./dist', import.meta.url))
  // --base=<file>: another base to compare with or save to (a test's)
  const basePath = args.find((a) => a.startsWith('--base='))?.slice(7) ?? BASE
  const r = firstScreen(dist)
  const map = readMap(dist)
  for (const c of r.chunks) console.log(`${c.file.padEnd(48)} ${kB(c.raw).padStart(9)}  br ${kB(c.br).padStart(9)}  gzip ${kB(c.gz).padStart(9)}`)
  console.log(`first screen: ${r.chunks.length} scripts, ${kB(r.raw)}, sent as ${kB(r.br)} (brotli), ${kB(r.gz)} (gzip); budget ${kB(BUDGET)}, ${r.br > BUDGET ? `${kB(r.br - BUDGET)} over` : `${kB(BUDGET - r.br)} left`}`)
  if (save) {
    if (!map) (console.error('no map of the chunks in this build: build it first (bun run build)'), process.exit(1))
    writeFileSync(basePath, baseText(r, map))
    console.log("saved web/first-screen.base.json")
  }
  if (r.br > BUDGET) {
    console.error(`the first screen's script is ${kB(r.br)} sent, ${kB(r.br - BUDGET)} over the ${kB(BUDGET)} budget: move what it doesn't need into a part that comes later (web/src/later.tsx)`)
    for (const l of explain(r, map, readBase(basePath))) console.error(l)
    process.exit(1)
  }
  // close to it: said early, with what grew, before it stops someone's change
  if (BUDGET - r.br < NEAR) for (const l of [`under ${kB(NEAR)} left of the budget`, ...explain(r, map, readBase(basePath), 3)]) console.log(l)
}
