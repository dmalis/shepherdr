// The first screen's script, as the built app sends it (fork #163, docs/design.md Performance: "Script for the first
// screen: 250 kB sent, compressed"): the page's own module script and every chunk it imports before it can run,
// followed through each chunk's static imports, counted as the brotli copies the build writes (web/compress.ts) and the
// service sends. What comes later (an `import()`) isn't counted. `bun web/first-screen.ts [dist]` after `bun run build`
// fails above the budget, and then says which module grew, in which chunk, and the imports that bring it in.
//
// The same code counts the same on every commit and every checkout, deep or shallow, here and on GitHub: the first
// screen's scripts name the files that come later by keys in the page's import map, never by their hashed names, which
// change whenever those files do (the changelog's with every commit and with how much git history a checkout has:
// dmalis/shepherdr#728). stray() fails a build whose first screen names one by its hashed name again. And brotli gives
// the same bytes under Node and Bun.
//
// What grew is told against web/first-screen.base.json, each first-screen module's own code as brotli when it was last
// saved: `bun web/first-screen.ts --save` after making room. Gzip (a browser without brotli) is shown, not checked.
import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { basename, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { MAP, type BuildMap } from './first-screen-map.ts'

/** docs/design.md's budget, which the check holds every build to */
export const BUDGET = 250 * 1024
/** under this much left, a passing check warns, with what grew: the pull request that eats the room is told, not the
 *  next one (dmalis/shepherdr#724) */
export const NEAR = 3 * 1024

export const BASE = fileURLToPath(new URL('./first-screen.base.json', import.meta.url))

export interface Chunk { file: string; raw: number; br: number; gz: number }
export interface Report { chunks: Chunk[]; raw: number; br: number; gz: number }
/** what the first screen held: its size, and each module's own code as brotli */
export interface Base { br: number; modules: Record<string, number> }

/** the scripts a page loads before it can run: its module scripts and preloads, and what they import, in turn. A script
 *  names another by its key in the page's import map, which says the file (web/vite.config.ts chunkImportMap) */
export function firstScripts(dist: string): string[] {
  const html = readFileSync(join(dist, 'index.html'), 'utf8')
  const start = [...html.matchAll(/<script\b[^>]*\btype="module"[^>]*\bsrc="([^"]+)"|<link\b[^>]*\brel="modulepreload"[^>]*\bhref="([^"]+)"/g)].map((m) => clean(m[1] ?? m[2]!))
  const map = importMap(html)
  const seen = new Set<string>()
  const walk = (file: string) => {
    if (seen.has(file)) return
    seen.add(file)
    const js = readFileSync(join(dist, file), 'utf8')
    // static imports only (import … from "./x.js", import "./x.js", export … from "./x.js"); import("…") comes later
    for (const m of js.matchAll(/(?:^|[;}\s])(?:import|export)\s*(?:[\w$*{}\s,]+?\s*from\s*)?["'](\.\/[^"']+\.js)["']/g)) {
      const next = join(file, '..', m[1]!).replace(/^\.\//, '')
      walk(map[next] ?? next)
    }
  }
  start.forEach(walk)
  return [...seen]
}

/** the page's import map, each key to its file, both as paths in the build */
export function importMap(html: string): Record<string, string> {
  const json = /<script\b[^>]*\btype="importmap"[^>]*>([^<]*)<\/script>/.exec(html)?.[1]
  if (!json) return {}
  const { imports = {} } = JSON.parse(json) as { imports?: Record<string, string> }
  return Object.fromEntries(Object.entries(imports).map(([k, v]) => [clean(k), clean(v)]))
}

/** the first-screen scripts that name another built file by its own name, hash and all, and which: that hash changes
 *  whenever the file does (the changelog's with every commit), and would move the first screen's size with it
 *  (dmalis/shepherdr#728). Named by its import map key, it doesn't */
export function stray(dist: string): { file: string; names: string[] }[] {
  const built = readdirSync(join(dist, 'assets')).filter((f) => /\.(js|css)$/.test(f))
  return firstScripts(dist)
    .map((file) => {
      const js = readFileSync(join(dist, file), 'utf8')
      return { file, names: built.filter((n) => n !== basename(file) && names(js, n)) }
    })
    .filter((s) => s.names.length)
}

/** whether a script holds a file's name whole ("./x-1a2b3c4d.js", "x-1a2b3c4d.js", not "ax-1a2b3c4d.js"): a plain
 *  search, as a pattern over a long script is slow */
function names(js: string, name: string): boolean {
  for (let i = js.indexOf(name); i >= 0; i = js.indexOf(name, i + 1)) if (i === 0 || !/[\w.-]/.test(js[i - 1]!)) return true
  return false
}

const clean = (src: string) => src.replace(/^\.?\//, '')
const size = (p: string) => (existsSync(p) ? statSync(p).size : 0)

/** each first-screen script's size: as it is, and its brotli and gzip copies (none: sent as it is) */
export function firstScreen(dist: string): Report {
  const chunks = firstScripts(dist).map((file) => {
    const p = join(dist, file)
    const raw = size(p)
    return { file, raw, br: size(p + '.br') || raw, gz: size(p + '.gz') || raw }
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

/** each first-screen module's own code as brotli: it grows when the module gets longer or harder to compress */
export function shares(r: Report, map: BuildMap): Record<string, number> {
  const first = new Set(r.chunks.map((c) => c.file))
  const out: Record<string, number> = {}
  for (const [id, m] of Object.entries(map.modules)) if (first.has(m.chunk) && m.br) out[id] = m.br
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

/** the parts that come later and import a module too (a module in no chunk is a dropped re-export, not a part): such a
 *  module comes whole, with what only they use */
export function laterUsers(map: BuildMap, first: Set<string>, id: string): string[] {
  return Object.entries(map.modules).filter(([, m]) => m.chunk && !first.has(m.chunk) && m.imports.includes(id)).map(([u]) => u)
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
  const out = [`what grew since web/first-screen.base.json was saved at ${kB(base.br)} (each module's own code, as brotli):`]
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

/** the room left, said on every run: over the budget fails, under NEAR warns, else it is only said */
export function headroom(br: number): { level: 'ok' | 'near' | 'over'; text: string } {
  const left = BUDGET - br
  if (left < 0) return { level: 'over', text: `the first screen's script is ${kB(br)} sent, ${kB(-left)} over the ${kB(BUDGET)} budget` }
  const text = `headroom: ${kB(left)} left of the first screen's ${kB(BUDGET)} budget (${kB(br)} sent)`
  return left < NEAR ? { level: 'near', text: `${text}, under ${kB(NEAR)}: make room before it runs out (web/src/later.tsx)` } : { level: 'ok', text }
}

/** on GitHub, a warning or an error also shows on the pull request's checks (a workflow command), and the headroom in
 *  the run's summary */
function onGitHub(h: ReturnType<typeof headroom>) {
  if (process.env.GITHUB_ACTIONS !== 'true') return
  if (h.level !== 'ok') console.log(`::${h.level === 'over' ? 'error' : 'warning'} title=First screen::${h.text}`)
  const summary = process.env.GITHUB_STEP_SUMMARY
  if (summary) try { writeFileSync(summary, `${h.level === 'ok' ? '' : '⚠️ '}${h.text}\n`, { flag: 'a' }) } catch { /* only a summary */ }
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
  const named = stray(dist)
  for (const s of named) console.error(`${s.file} names ${s.names.join(', ')} by its hashed file name, so the first screen's size moves whenever that file changes: name it by its key in the page's import map (web/vite.config.ts chunkImportMap)`)
  if (save) {
    if (!map) (console.error('no map of the chunks in this build: build it first (bun run build)'), process.exit(1))
    // a base over the budget would hide what grew: make room first; and one whose size follows a hash isn't a base
    if (r.br > BUDGET) (console.error(`not saved: ${kB(r.br - BUDGET)} over the budget`), process.exit(1))
    if (named.length) (console.error('not saved: its size follows other files’ hashes'), process.exit(1))
    writeFileSync(basePath, baseText(r, map))
    console.log(`saved ${basePath === BASE ? "web/first-screen.base.json" : basePath}`)
  }
  const h = headroom(r.br)
  onGitHub(h)
  if (h.level === 'over') {
    console.error(`${h.text}: move what it doesn't need into a part that comes later (web/src/later.tsx)`)
    for (const l of explain(r, map, readBase(basePath))) console.error(l)
    process.exit(1)
  }
  if (named.length) process.exit(1)
  console.log(h.text)
  // close to it: a warning, with what grew, in the pull request that ate the room, before it stops someone's change
  if (h.level === 'near') for (const l of explain(r, map, readBase(basePath), 3)) console.log(l)
}
