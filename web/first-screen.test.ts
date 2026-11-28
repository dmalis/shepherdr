// The first screen's size check (web/first-screen.ts, fork #163): what it counts, that two checkouts of one commit
// count the same, and that a failure names the module that grew, its chunk and the imports that bring it in.
import { expect, test } from 'bun:test'
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { BUDGET, baseText, explain, firstScreen, grew, readBase, unhashed, via, type Base } from './first-screen.ts'
import { firstScreenMap, MAP, writeMap, type BuildMap } from './first-screen-map.ts'

const at = (p: string) => new URL(p, import.meta.url).pathname

/** a built app in a temp folder: index.html and assets/ */
function dist(files: Record<string, string>): string {
  const d = mkdtempSync(join(tmpdir(), 'first-screen-'))
  mkdirSync(join(d, 'assets'))
  for (const [f, body] of Object.entries(files)) writeFileSync(join(d, f), body)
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

test('it counts the page’s module script and what it imports, as sent with brotli, not what comes later', () => {
  const big = `export const y="${noise(3000)}"`
  const d = dist({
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
  // one big enough to gain is counted as its brotli; a tiny one as it is (the build writes no copy of it)
  expect(deep.br).toBeLessThan(deep.raw)
  expect(deep.br).toBeGreaterThan(deep.raw / 2)
  expect(r.chunks.find((c) => c.file === 'assets/pre-b1b2c3d4.js')!.br).toBe('export const x=1'.length)
  expect(r.br).toBe(r.chunks.reduce((s, c) => s + c.br, 0))
  expect(BUDGET).toBe(250 * 1024)
})

test('two checkouts of one commit count the same: the hashes in file names don’t change the count', () => {
  // the changelog's chunk follows the git history a checkout has, so its name's hash differs, and so do the bytes of a
  // chunk that names it (#4b7921b150: 255950 here, over 256000 on GitHub)
  const chunk = (h: string) => `const a=()=>import("./changelog-${h}.js"),b=()=>import("./settings-Qx9_aZ3m.js");${noise(4000)}const c=()=>import("./changelog-${h}.js");`
  const here = dist({ 'index.html': '<script type="module" src="./assets/index-a1b2c3d4.js"></script>', 'assets/index-a1b2c3d4.js': chunk('B5-omiFC') })
  const there = dist({ 'index.html': '<script type="module" src="./assets/index-a1b2c3d4.js"></script>', 'assets/index-a1b2c3d4.js': chunk('C_6bQuTv') })
  expect(firstScreen(here).br).toBe(firstScreen(there).br)
  // each hash gets a stand-in by the order it first appears in; one named twice keeps one, a name's own dashes stay
  expect(unhashed('import"./a-B5-omiFC.js";import"./b-c-B5-omiFC.js";x("./c-12345678.css")')).toBe(unhashed('import"./a-C_6bQuTv.js";import"./b-c-C_6bQuTv.js";x("./c-ZZZZZZZZ.css")'))
  const s = unhashed('import"./a-B5-omiFC.js";import"./b-c-B5-omiFC.js"')
  expect(s.match(/-([\w-]{8})\.js/g)![0]!.slice(1)).toBe(s.match(/b-c-([\w-]{8})\.js/)![1]! + '.js')
  expect(s).toContain('"./b-c-')
})

/** a build of three modules in the first screen and one later, as first-screen-map.ts writes it */
const MAP_OF = (): BuildMap => ({
  entry: 'web/index.html',
  modules: {
    'web/index.html': { chunk: 'assets/index-a1b2c3d4.js', size: 0, imports: ['web/src/main.tsx'] },
    'web/src/main.tsx': { chunk: 'assets/index-a1b2c3d4.js', size: 1000, imports: ['web/plugins/feedback/report.ts'] },
    'web/plugins/feedback/report.ts': { chunk: 'assets/index-a1b2c3d4.js', size: 1000, imports: ['web/plugins/feedback/words.ts'] },
    'web/plugins/feedback/words.ts': { chunk: 'assets/words-e1b2c3d4.js', size: 8000, imports: [] },
    'web/plugins/feedback/rows.tsx': { chunk: 'assets/rows-f1b2c3d4.js', size: 5000, imports: ['web/plugins/feedback/words.ts'], lazy: true },
  },
})

function built(): string {
  const d = dist({
    'index.html': '<script type="module" src="./assets/index-a1b2c3d4.js"></script>',
    'assets/index-a1b2c3d4.js': `import"./words-e1b2c3d4.js";const r=()=>import("./rows-f1b2c3d4.js");${noise(2000, 2)}`,
    'assets/words-e1b2c3d4.js': noise(8000, 3),
    'assets/rows-f1b2c3d4.js': noise(5000, 4),
  })
  writeMap(d, MAP_OF())
  return d
}

test('what grew: the module, its chunk, the imports that bring it in, and the later part that shares it', () => {
  const d = built()
  const r = firstScreen(d)
  const map = MAP_OF()
  expect(via(map, 'web/plugins/feedback/words.ts')).toEqual(['web/index.html', 'web/src/main.tsx', 'web/plugins/feedback/report.ts', 'web/plugins/feedback/words.ts'])
  expect(via(map, 'web/plugins/feedback/rows.tsx')).toEqual([])
  // the base, from before words.ts came in
  const base: Base = { br: 1500, modules: { 'web/src/main.tsx': 700, 'web/plugins/feedback/report.ts': 700 } }
  const g = grew(r, map, base)
  expect(g[0]).toMatchObject({ id: 'web/plugins/feedback/words.ts', chunk: 'assets/words-e1b2c3d4.js', was: 0, later: ['web/plugins/feedback/rows.tsx'] })
  // the later module is never counted
  expect(g.map((x) => x.id)).not.toContain('web/plugins/feedback/rows.tsx')
  const said = explain(r, map, base).join('\n')
  expect(said).toContain('plugins/feedback/words.ts  new in the first screen, in assets/words-e1b2c3d4.js')
  expect(said).toContain('brought in by src/main.tsx → plugins/feedback/report.ts')
  expect(said).toContain('also imported by a part that comes later (plugins/feedback/rows.tsx)')
  // with no map or no base it says what it can't tell, never nothing
  expect(explain(r, null, base)[0]).toContain('no map')
  expect(explain(r, map, null)[0]).toContain('no web/first-screen.base.json')
})

test('the base is each first-screen module’s part, one per line, and reads back', () => {
  const d = built()
  const text = baseText(firstScreen(d), MAP_OF())
  writeFileSync(join(d, 'base.json'), text)
  const base = readBase(join(d, 'base.json'))!
  expect(Object.keys(base.modules).sort()).toEqual(['web/plugins/feedback/report.ts', 'web/plugins/feedback/words.ts', 'web/src/main.tsx'])
  expect(base.br).toBe(firstScreen(d).br)
  expect(text.split('\n').filter((l) => l.includes('web/')).length).toBe(3)
  // nothing grew against itself
  expect(grew(firstScreen(d), MAP_OF(), base)).toEqual([])
})

test('a build over the budget fails, saying what grew and where', () => {
  const d = dist({
    'index.html': '<script type="module" src="./assets/index-a1b2c3d4.js"></script>',
    'assets/index-a1b2c3d4.js': `import"./big-b1b2c3d4.js";${noise(1000, 5)}`,
    'assets/big-b1b2c3d4.js': noise(BUDGET * 2, 6),
  })
  writeMap(d, {
    entry: 'web/index.html',
    modules: {
      'web/index.html': { chunk: 'assets/index-a1b2c3d4.js', size: 0, imports: ['web/src/main.tsx'] },
      'web/src/main.tsx': { chunk: 'assets/index-a1b2c3d4.js', size: 1000, imports: ['web/src/big.ts'] },
      'web/src/big.ts': { chunk: 'assets/big-b1b2c3d4.js', size: 300000, imports: [] },
    },
  })
  writeFileSync(join(d, 'base.json'), JSON.stringify({ br: 900, modules: { 'web/src/main.tsx': 900 } }))
  const run = Bun.spawnSync(['bun', at('./first-screen.ts'), d, `--base=${join(d, 'base.json')}`])
  expect(run.exitCode).toBe(1)
  const err = run.stderr.toString()
  expect(err).toMatch(/over the 250\.0 kB budget/)
  expect(err).toContain('src/big.ts  new in the first screen, in assets/big-b1b2c3d4.js')
  expect(err).toContain('brought in by src/main.tsx')
})

test('the build writes the map: each module’s chunk, size and static imports, and which are also fetched with import()', () => {
  const plugin = firstScreenMap('/repo')
  const emitted: { fileName: string; source: string }[] = []
  const info: Record<string, { isEntry: boolean; importedIds: string[]; dynamicImporters: string[] }> = {
    '/repo/web/index.html': { isEntry: true, importedIds: ['/repo/web/src/main.tsx'], dynamicImporters: [] },
    '/repo/web/src/main.tsx': { isEntry: false, importedIds: ['\0vite/preload-helper.js'], dynamicImporters: [] },
    '/repo/web/src/later.ts': { isEntry: false, importedIds: [], dynamicImporters: ['/repo/web/src/main.tsx'] },
  }
  const bundle = {
    'assets/index-a1b2c3d4.js': { type: 'chunk', fileName: 'assets/index-a1b2c3d4.js', modules: { '/repo/web/index.html': { renderedLength: 0 }, '/repo/web/src/main.tsx': { renderedLength: 120 } } },
    'assets/later-b1b2c3d4.js': { type: 'chunk', fileName: 'assets/later-b1b2c3d4.js', modules: { '/repo/web/src/later.ts': { renderedLength: 40 } } },
    'assets/index.css': { type: 'asset', fileName: 'assets/index.css' },
  }
  const ctx = { getModuleInfo: (id: string) => info[id] ?? null, emitFile: (f: { fileName: string; source: string }) => emitted.push(f) }
  ;(plugin.generateBundle as unknown as (this: typeof ctx, o: unknown, b: unknown) => void).call(ctx, {}, bundle)
  expect(emitted[0]!.fileName).toBe(MAP)
  const map = JSON.parse(emitted[0]!.source) as BuildMap
  expect(map.entry).toBe('web/index.html')
  expect(map.modules['web/src/main.tsx']).toEqual({ chunk: 'assets/index-a1b2c3d4.js', size: 120, imports: ['vite/preload-helper.js'] })
  expect(map.modules['web/src/later.ts']).toEqual({ chunk: 'assets/later-b1b2c3d4.js', size: 40, imports: [], lazy: true })
  // and the app's build uses it
  expect(readFileSync(at('./vite.config.ts'), 'utf8')).toContain("firstScreenMap(at('../'))")
})

test('the base in the repo is a saved first screen under the budget', () => {
  const base = readBase()!
  expect(base.br).toBeLessThan(BUDGET)
  expect(Object.keys(base.modules)).toContain('web/src/main.tsx')
})
