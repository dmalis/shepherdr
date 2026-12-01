// The first screen's size check (web/first-screen.ts, fork #163): what it counts, that the same code sends the same
// size whatever the later files' hashes, and that a failure names the module that grew, its chunk and the imports that bring it in.
import { expect, test } from 'bun:test'
import { existsSync, mkdtempSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { compressDir } from './compress.ts'
import { BUDGET, NEAR, baseText, explain, firstScreen, grew, headroom, importMap, readBase, stray, via, type Base } from './first-screen.ts'
import { firstScreenMap, MAP, writeMap, type BuildMap } from './first-screen-map.ts'

const at = (p: string) => new URL(p, import.meta.url).pathname

/** a built app in a temp folder: index.html and assets/, with the brotli and gzip copies the build writes */
async function dist(files: Record<string, string>): Promise<string> {
  const d = mkdtempSync(join(tmpdir(), 'first-screen-'))
  mkdirSync(join(d, 'assets'))
  for (const [f, body] of Object.entries(files)) writeFileSync(join(d, f), body)
  await compressDir(join(d, 'assets'))
  return d
}

/** text brotli can't shrink much, the same each run */
function noise(n: number, seed = 1): string {
  let x = seed
  let s = ''
  while (s.length < n) (x = Math.imul(x ^ (x >>> 13), 0x5bd1e995) >>> 0, (s += x.toString(36)))
  return s.slice(0, n)
}

const PAGE = '<script type="module" crossorigin src="./assets/index-a1b2c3d4.js"></script><link rel="modulepreload" crossorigin href="./assets/pre-b1b2c3d4.js">'

test('it counts the page’s module script and what it imports, as the brotli copies sent, not what comes later', async () => {
  const big = `export const y="${noise(3000)}"`
  const d = await dist({
    'index.html': PAGE,
    'assets/index-a1b2c3d4.js': 'import{a as b}from"./shared-c1b2c3d4.js";import"./pre-b1b2c3d4.js";const s=()=>import("./later-d1b2c3d4.js");',
    'assets/pre-b1b2c3d4.js': 'export const x=1',
    'assets/shared-c1b2c3d4.js': 'export{y as a}from"./deep-e1b2c3d4.js"',
    'assets/deep-e1b2c3d4.js': big,
    'assets/later-d1b2c3d4.js': noise(9000),
  })
  const r = firstScreen(d)
  expect(r.chunks.map((c) => c.file).sort()).toEqual(['assets/deep-e1b2c3d4.js', 'assets/index-a1b2c3d4.js', 'assets/pre-b1b2c3d4.js', 'assets/shared-c1b2c3d4.js'])
  const deep = r.chunks.find((c) => c.file === 'assets/deep-e1b2c3d4.js')!
  // one with a brotli copy is counted as that copy; a tiny one as it is (the build writes no copy of it)
  expect(deep.br).toBe(readFileSync(join(d, 'assets/deep-e1b2c3d4.js.br')).length)
  expect(deep.br).toBeLessThan(deep.raw)
  expect(r.chunks.find((c) => c.file === 'assets/pre-b1b2c3d4.js')!.br).toBe('export const x=1'.length)
  expect(r.br).toBe(r.chunks.reduce((s, c) => s + c.br, 0))
  expect(BUDGET).toBe(250 * 1024)
})

// dmalis/shepherdr#728: a first-screen script names the files that come later by keys in the page's import map, so its
// bytes don't hold their hashes (the changelog's changed with every commit and moved the size by up to ~75 bytes)
const MAPPED = (log: string) =>
  `<script type="importmap">{"imports":{"./assets/shared-K1K1K1K1.js":"./assets/shared-c1b2c3d4.js","./assets/changelog-K2K2K2K2.js":"./assets/changelog-${log}.js"}}</script><script type="module" src="./assets/index-a1b2c3d4.js"></script>`

test('a static import named by its import map key is followed to its file, and counted', async () => {
  const d = await dist({
    'index.html': MAPPED('Hx6KnXkX'),
    'assets/index-a1b2c3d4.js': 'import{a}from"./shared-K1K1K1K1.js";const l=()=>import("./changelog-K2K2K2K2.js");',
    'assets/shared-c1b2c3d4.js': `export const a="${noise(3000)}"`,
    'assets/changelog-Hx6KnXkX.js': noise(9000),
  })
  expect(firstScreen(d).chunks.map((c) => c.file).sort()).toEqual(['assets/index-a1b2c3d4.js', 'assets/shared-c1b2c3d4.js'])
  expect(importMap(readFileSync(join(d, 'index.html'), 'utf8'))['assets/changelog-K2K2K2K2.js']).toBe('assets/changelog-Hx6KnXkX.js')
  expect(stray(d)).toEqual([])
})

test('the same script sends the same size whatever the later files’ hashes; one that names a hashed file fails', async () => {
  const script = `const l=()=>import("./changelog-K2K2K2K2.js");export const y="${noise(6000, 3)}";`
  const build = (log: string, js: string) => dist({ 'index.html': MAPPED(log), 'assets/index-a1b2c3d4.js': js, 'assets/shared-c1b2c3d4.js': 'export const a=1', [`assets/changelog-${log}.js`]: noise(9000) })
  const [a, b] = await Promise.all([build('Hx6KnXkX', script), build('vk9DlL-I', script)])
  expect(firstScreen(a).br).toBe(firstScreen(b).br)
  // the size held is the brotli copy the service sends, byte for byte
  expect(firstScreen(a).br).toBe(readFileSync(join(a, 'assets/index-a1b2c3d4.js.br')).length)
  // by its hashed name, the script's bytes follow the hash: the check fails and says why
  const c = await build('Hx6KnXkX', `const l=()=>import("./changelog-Hx6KnXkX.js");export const y="${noise(6000, 3)}";`)
  expect(stray(c)).toEqual([{ file: 'assets/index-a1b2c3d4.js', names: ['changelog-Hx6KnXkX.js'] }])
  const run = Bun.spawnSync(['bun', at('./first-screen.ts'), c], { env: { ...process.env, GITHUB_ACTIONS: '' } })
  expect(run.exitCode).toBe(1)
  expect(run.stderr.toString()).toContain("assets/index-a1b2c3d4.js names changelog-Hx6KnXkX.js by its hashed file name, so the first screen's size moves whenever that file changes")
  // and it is never saved as the base
  writeMap(c, { entry: 'web/index.html', modules: { 'web/index.html': { chunk: 'assets/index-a1b2c3d4.js', size: 0, imports: [] } } })
  const save = Bun.spawnSync(['bun', at('./first-screen.ts'), c, '--save', `--base=${join(c, 'base.json')}`], { env: { ...process.env, GITHUB_ACTIONS: '' } })
  expect(save.exitCode).toBe(1)
  expect(save.stderr.toString()).toContain('not saved')
  expect(existsSync(join(c, 'base.json'))).toBe(false)
  // named without a path too (new URL("x.js", import.meta.url)), but not as the end of a longer name
  const bare = await build('Hx6KnXkX', `const u=new URL("changelog-Hx6KnXkX.js",import.meta.url);export const y=1;`)
  expect(stray(bare)).toEqual([{ file: 'assets/index-a1b2c3d4.js', names: ['changelog-Hx6KnXkX.js'] }])
  const longer = await build('Hx6KnXkX', `const u="mychangelog-Hx6KnXkX.js";export const y=1;`)
  expect(stray(longer)).toEqual([])
})

test('pinned: the build names later files through an import map', () => {
  expect(readFileSync(at('./vite.config.ts'), 'utf8')).toContain('chunkImportMap: true')
})

/** a build of three modules in the first screen and one later, as first-screen-map.ts writes it */
const MAP_OF = (): BuildMap => ({
  entry: 'web/index.html',
  modules: {
    'web/index.html': { chunk: 'assets/index-a1b2c3d4.js', size: 0, imports: ['web/src/main.tsx'] },
    'web/src/main.tsx': { chunk: 'assets/index-a1b2c3d4.js', size: 1000, imports: ['web/plugins/feedback/report.ts'], br: 700 },
    'web/plugins/feedback/report.ts': { chunk: 'assets/index-a1b2c3d4.js', size: 1000, imports: ['web/plugins/feedback/index.ts'], br: 700 },
    // a re-export the bundle dropped: in no chunk, but on the way
    'web/plugins/feedback/index.ts': { chunk: '', size: 0, imports: ['web/plugins/feedback/words.ts'] },
    'web/plugins/feedback/words.ts': { chunk: 'assets/words-e1b2c3d4.js', size: 8000, imports: [], br: 5000 },
    'web/plugins/feedback/rows.tsx': { chunk: 'assets/rows-f1b2c3d4.js', size: 5000, imports: ['web/plugins/feedback/words.ts'], lazy: true },
  },
})

const built = () =>
  dist({
    'index.html': '<script type="module" src="./assets/index-a1b2c3d4.js"></script>',
    'assets/index-a1b2c3d4.js': `import"./words-e1b2c3d4.js";const r=()=>import("./rows-f1b2c3d4.js");${noise(2000, 2)}`,
    'assets/words-e1b2c3d4.js': noise(8000, 3),
    'assets/rows-f1b2c3d4.js': noise(5000, 4),
  }).then((d) => (writeMap(d, MAP_OF()), d))

test('what grew: the module, its chunk, the imports that bring it in, and the later part that shares it', async () => {
  const r = firstScreen(await built())
  const map = MAP_OF()
  expect(via(map, 'web/plugins/feedback/words.ts')).toEqual(['web/index.html', 'web/src/main.tsx', 'web/plugins/feedback/report.ts', 'web/plugins/feedback/index.ts', 'web/plugins/feedback/words.ts'])
  expect(via(map, 'web/plugins/feedback/rows.tsx')).toEqual([])
  // the base, from before words.ts came in
  const base: Base = { br: 1500, modules: { 'web/src/main.tsx': 700, 'web/plugins/feedback/report.ts': 700 } }
  const g = grew(r, map, base)
  expect(g).toHaveLength(1)
  expect(g[0]).toMatchObject({ id: 'web/plugins/feedback/words.ts', chunk: 'assets/words-e1b2c3d4.js', was: 0, now: 5000, later: ['web/plugins/feedback/rows.tsx'] })
  const said = explain(r, map, base).join('\n')
  expect(said).toContain('plugins/feedback/words.ts  new in the first screen, in assets/words-e1b2c3d4.js')
  expect(said).toContain('brought in by src/main.tsx → plugins/feedback/report.ts → plugins/feedback/index.ts')
  expect(said).toContain('also imported by a part that comes later (plugins/feedback/rows.tsx)')
  // with no map or no base it says what it can't tell, never nothing
  expect(explain(r, null, base)[0]).toContain('no map')
  expect(explain(r, map, null)[0]).toContain('no web/first-screen.base.json')
})

test('a module that got harder to compress is named, though no longer, and not its unchanged neighbours', async () => {
  const r = firstScreen(await built())
  const base: Base = { br: 6400, modules: { 'web/src/main.tsx': 700, 'web/plugins/feedback/report.ts': 700, 'web/plugins/feedback/words.ts': 5000 } }
  const map = MAP_OF()
  // report.ts: the same 1000 bytes rendered, its own code now 400 bytes more as brotli
  map.modules['web/plugins/feedback/report.ts']!.br = 1100
  expect(grew(r, map, base).map((x) => [x.id, x.was, x.now])).toEqual([['web/plugins/feedback/report.ts', 700, 1100]])
})

test('the base is each first-screen module’s own brotli, one per line, and reads back', async () => {
  const d = await built()
  const text = baseText(firstScreen(d), MAP_OF())
  writeFileSync(join(d, 'base.json'), text)
  const base = readBase(join(d, 'base.json'))!
  expect(base.modules).toEqual({ 'web/plugins/feedback/report.ts': 700, 'web/plugins/feedback/words.ts': 5000, 'web/src/main.tsx': 700 })
  expect(base.br).toBe(firstScreen(d).br)
  expect(text.split('\n').filter((l) => l.includes('web/')).length).toBe(3)
  // nothing grew against itself
  expect(grew(firstScreen(d), MAP_OF(), base)).toEqual([])
})

test('a build over the budget fails, saying what grew and where, and is never saved as the base', async () => {
  const d = await dist({
    'index.html': '<script type="module" src="./assets/index-a1b2c3d4.js"></script>',
    'assets/index-a1b2c3d4.js': `import"./big-b1b2c3d4.js";${noise(1000, 5)}`,
    'assets/big-b1b2c3d4.js': noise(BUDGET * 2, 6),
  })
  writeMap(d, {
    entry: 'web/index.html',
    modules: {
      'web/index.html': { chunk: 'assets/index-a1b2c3d4.js', size: 0, imports: ['web/src/main.tsx'] },
      'web/src/main.tsx': { chunk: 'assets/index-a1b2c3d4.js', size: 1000, imports: ['web/src/big.ts'], br: 900 },
      'web/src/big.ts': { chunk: 'assets/big-b1b2c3d4.js', size: 300000, imports: [], br: 300000 },
    },
  })
  const saved = JSON.stringify({ br: 900, modules: { 'web/src/main.tsx': 900 } })
  writeFileSync(join(d, 'base.json'), saved)
  const run = Bun.spawnSync(['bun', at('./first-screen.ts'), d, `--base=${join(d, 'base.json')}`])
  expect(run.exitCode).toBe(1)
  const err = run.stderr.toString()
  expect(err).toMatch(/over the 250\.0 kB budget/)
  expect(err).toContain('src/big.ts  new in the first screen, in assets/big-b1b2c3d4.js')
  expect(err).toContain('brought in by src/main.tsx')
  const save = Bun.spawnSync(['bun', at('./first-screen.ts'), d, '--save', `--base=${join(d, 'base.json')}`])
  expect(save.exitCode).toBe(1)
  expect(save.stderr.toString()).toContain('not saved')
  expect(readFileSync(join(d, 'base.json'), 'utf8')).toBe(saved)
})

test('the build writes the map: each module’s chunk, size, static imports, own brotli in the first screen, and import()', () => {
  const plugin = firstScreenMap('/repo')
  const emitted: { fileName: string; source: string }[] = []
  const info: Record<string, { isEntry: boolean; importedIds: string[]; dynamicImporters: string[] }> = {
    '/repo/web/index.html': { isEntry: true, importedIds: ['/repo/web/src/main.tsx'], dynamicImporters: [] },
    '/repo/web/src/main.tsx': { isEntry: false, importedIds: ['\0vite/preload-helper.js', '/repo/web/src/again.ts'], dynamicImporters: [] },
    '/repo/web/src/again.ts': { isEntry: false, importedIds: ['/repo/web/src/shared.ts'], dynamicImporters: [] },
    '/repo/web/src/shared.ts': { isEntry: false, importedIds: [], dynamicImporters: [] },
    '/repo/web/src/later.ts': { isEntry: false, importedIds: [], dynamicImporters: ['/repo/web/src/main.tsx'] },
  }
  const code = `export const x = "${'shepherdr '.repeat(300)}"`
  const bundle = {
    'assets/index-a1b2c3d4.js': { type: 'chunk', fileName: 'assets/index-a1b2c3d4.js', isEntry: true, imports: ['assets/shared-c1b2c3d4.js'], modules: { '/repo/web/index.html': { renderedLength: 0, code: '' }, '/repo/web/src/main.tsx': { renderedLength: code.length, code } } },
    'assets/shared-c1b2c3d4.js': { type: 'chunk', fileName: 'assets/shared-c1b2c3d4.js', isEntry: false, imports: [], modules: { '/repo/web/src/shared.ts': { renderedLength: 30, code: 'export const s = "shared code"' } } },
    'assets/later-b1b2c3d4.js': { type: 'chunk', fileName: 'assets/later-b1b2c3d4.js', isEntry: false, imports: [], modules: { '/repo/web/src/later.ts': { renderedLength: 40, code: 'x'.repeat(40) } } },
    'assets/index.css': { type: 'asset', fileName: 'assets/index.css' },
  }
  const ctx = { getModuleInfo: (id: string) => info[id] ?? null, getModuleIds: () => Object.keys(info)[Symbol.iterator](), emitFile: (f: { fileName: string; source: string }) => emitted.push(f) }
  ;(plugin.generateBundle as unknown as (this: typeof ctx, o: unknown, b: unknown) => void).call(ctx, {}, bundle)
  expect(emitted[0]!.fileName).toBe(MAP)
  const map = JSON.parse(emitted[0]!.source) as BuildMap
  expect(map.entry).toBe('web/index.html')
  const main = map.modules['web/src/main.tsx']!
  expect(main).toMatchObject({ chunk: 'assets/index-a1b2c3d4.js', size: code.length, imports: ['vite/preload-helper.js', 'web/src/again.ts'] })
  expect(main.br).toBeGreaterThan(0)
  expect(main.br).toBeLessThan(code.length / 10)
  // a first-screen chunk reached by a static import gets its modules' sizes too; one that comes later doesn't
  expect(map.modules['web/src/shared.ts']!.br).toBeGreaterThan(0)
  expect(map.modules['web/src/later.ts']).toEqual({ chunk: 'assets/later-b1b2c3d4.js', size: 40, imports: [], lazy: true })
  // a re-export in no chunk keeps the chain of imports through it
  expect(map.modules['web/src/again.ts']).toEqual({ chunk: '', size: 0, imports: ['web/src/shared.ts'] })
  // and the app's build uses it
  expect(readFileSync(at('./vite.config.ts'), 'utf8')).toContain("firstScreenMap(at('../'))")
})

// dmalis/shepherdr#724: the room left is said on every run, and a pull request that brings it under 3 kB is warned
test('the headroom is said on every run: over the budget fails, under 3 kB warns, else it is only said', () => {
  expect(NEAR).toBe(3 * 1024)
  expect(headroom(BUDGET - 20 * 1024)).toEqual({ level: 'ok', text: "headroom: 20.0 kB left of the first screen's 250.0 kB budget (230.0 kB sent)" })
  expect(headroom(BUDGET - NEAR).level).toBe('ok')
  const near = headroom(BUDGET - NEAR + 1)
  expect(near.level).toBe('near')
  expect(near.text).toContain('under 3.0 kB')
  expect(headroom(BUDGET).level).toBe('near')
  expect(headroom(BUDGET + 1024)).toEqual({ level: 'over', text: "the first screen's script is 251.0 kB sent, 1.0 kB over the 250.0 kB budget" })
})

test('under 3 kB left the check still passes, and on GitHub warns on the pull request, with what grew', async () => {
  const d = await dist({ 'index.html': '<script type="module" src="./assets/index-a1b2c3d4.js"></script>', 'assets/index-a1b2c3d4.js': noise(4000, 7) })
  // the copy sent is what is counted: 1 kB left
  writeFileSync(join(d, 'assets/index-a1b2c3d4.js.br'), Buffer.alloc(BUDGET - 1024))
  writeMap(d, { entry: 'web/index.html', modules: { 'web/index.html': { chunk: 'assets/index-a1b2c3d4.js', size: 0, imports: ['web/src/main.tsx'] }, 'web/src/main.tsx': { chunk: 'assets/index-a1b2c3d4.js', size: 4000, imports: [], br: 3000 } } })
  writeFileSync(join(d, 'base.json'), JSON.stringify({ br: 1000, modules: { 'web/src/main.tsx': 1000 } }))
  const summary = join(d, 'summary.md')
  const env = { ...process.env, GITHUB_ACTIONS: 'true', GITHUB_STEP_SUMMARY: summary }
  const run = Bun.spawnSync(['bun', at('./first-screen.ts'), d, `--base=${join(d, 'base.json')}`], { env })
  expect(run.exitCode).toBe(0)
  const out = run.stdout.toString()
  expect(out).toContain("::warning title=First screen::headroom: 1.0 kB left of the first screen's 250.0 kB budget")
  expect(out).toContain('+2.0 kB  src/main.tsx  1.0 kB → 2.9 kB')
  expect(readFileSync(summary, 'utf8')).toContain('1.0 kB left')
  // off GitHub, the same words with no workflow command; with room, no warning
  const local = Bun.spawnSync(['bun', at('./first-screen.ts'), d, `--base=${join(d, 'base.json')}`], { env: { ...process.env, GITHUB_ACTIONS: '' } })
  expect(local.stdout.toString()).toContain('headroom: 1.0 kB left')
  expect(local.stdout.toString()).not.toContain('::warning')
  writeFileSync(join(d, 'assets/index-a1b2c3d4.js.br'), Buffer.alloc(BUDGET - 10 * 1024))
  const roomy = Bun.spawnSync(['bun', at('./first-screen.ts'), d, `--base=${join(d, 'base.json')}`], { env })
  expect(roomy.exitCode).toBe(0)
  expect(roomy.stdout.toString()).toContain('headroom: 10.0 kB left')
  expect(roomy.stdout.toString()).not.toContain('::warning')
})

test('the first screen is built as one file: every module the page imports statically, in one group', () => {
  expect(readFileSync(at('./vite.config.ts'), 'utf8')).toContain("codeSplitting: { groups: [{ name: 'first', tags: ['$initial'] }] }")
})

test('what the first screen does not need comes later: an MCP app’s view, the vision reader, What’s new, New space’s folder field', () => {
  const src = (p: string) => readFileSync(at(p), 'utf8')
  expect(src('./plugins/mcp-apps/client.tsx')).toContain("later(() => import('./view.tsx'), 'mcp-apps')")
  // until it is here, the card's loading shell holds its place at the view's first height
  expect(src('./plugins/mcp-apps/client.tsx')).toContain('<div className="mcpv-b" style={{ height: 180 }}>')
  expect(src('./plugins/mcp-apps/view.tsx')).toContain('const [height, setHeight] = useState(180)')
  expect(src('./plugins/mcp-apps/client.tsx')).not.toMatch(/from '\.\/(view|bridge)\.tsx?'/)
  expect(src('./plugins/vision/client.tsx')).toContain("later(() => import('@client/vision-row.tsx'), 'vision')")
  expect(src('./plugins/vision/client.tsx')).not.toMatch(/from '@client\/vision-row\.tsx'/)
  expect(src('./plugins/whatsnew/client.tsx')).toContain("laterView(() => import('./whats-new.tsx').then((m) => m.WhatsNew)")
  expect(src('./plugins/whatsnew/client.tsx')).not.toMatch(/from '\.\/whats-new\.tsx'/)
  expect(src('./src/list.tsx')).toContain("const folderField = later(() => import('./folder-field.tsx'))")
  // one dialog however often it is asked for while the field comes (later.tsx's openLater)
  expect(src('./src/list.tsx')).toContain('= openLater(folderField, (_m, machine?: string, pre?: { name: string; folder: string }) => openNewSpace(machine, pre))')
  expect(src('./plugins/vision/client.tsx')).toContain('const openReader = openLater(reader, ')
  // an MCP view whose code can't come says so in its card, with Reload (a browser may keep a failed module fetch)
  expect(src('./plugins/mcp-apps/client.tsx')).toContain('failed={failed} reload={updateNow} />')
  expect(src('./plugins/mcp-apps/client.tsx')).toContain('}, [!!app, View, failed])')
  expect(src('./src/list.tsx')).not.toMatch(/from '\.\/folder-field\.tsx'/)
})

test('the base in the repo is a saved first screen under the budget', () => {
  const base = readBase()!
  expect(base.br).toBeLessThan(BUDGET)
  expect(Object.keys(base.modules)).toContain('web/src/main.tsx')
})
