import { expect, test } from 'bun:test'
import { mkdtempSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, relative } from 'node:path'

// dmalis/shepherdr#687: a web test file passes the same alone, with the others, and in any order. A module mock or a
// shared store a file fills goes back when that file ends (mock-module.ts). The demo-data tests once failed together
// in one bun process: another file's useSnap and the alerts bell were still in place.

const web = join(import.meta.dir, '..')
const tests = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.name === 'node_modules' || e.name === 'generated' ? [] : e.isDirectory() ? tests(join(dir, e.name)) : /\.test\.tsx?$/.test(e.name) ? [join(dir, e.name)] : [],
  )

test('a module mock and a filled store go back when their file ends: the next file in the process gets the real ones', () => {
  // two files of their own in one bun process, in this order (./ paths keep it)
  const dir = mkdtempSync(join(tmpdir(), 'mock-module-'))
  const helper = join(import.meta.dir, 'mock-module.ts')
  writeFileSync(join(dir, 'm.ts'), "export const f = () => 'real'\nexport const list: string[] = []\n")
  writeFileSync(
    join(dir, 'a.test.ts'),
    `import { expect, test } from 'bun:test'\nimport { mockModule, putBack } from '${helper}'\nimport { list } from './m.ts'\n` +
      `const real = await mockModule(import.meta, './m.ts', () => ({ f: () => 'mock' }))\nconst store = { list }\nputBack(store)\n` +
      `test('a', async () => { expect((await import('./m.ts')).f()).toBe('mock'); expect(real.f()).toBe('real'); store.list.push('x') })\n`,
  )
  writeFileSync(
    join(dir, 'b.test.ts'),
    "import { expect, test } from 'bun:test'\nimport { f, list } from './m.ts'\ntest('b', () => { expect(f()).toBe('real'); expect(list).toEqual([]) })\n",
  )
  const run = Bun.spawnSync([process.execPath, 'test', './a.test.ts', './b.test.ts'], { cwd: dir, env: { ...process.env } })
  const out = run.stdout.toString() + run.stderr.toString()
  expect(out).toContain(' 2 pass')
  expect(out).toContain(' 0 fail')
})

test('each demo-data test file leaves the shared store as it found it: no day, no plugin parts, the same open space', () => {
  // a probe after every file, in one bun process: what a file left in the kernel (a snapshot, a registry entry, the
  // UI it opened) is what the next file would have read
  const dir = mkdtempSync(join(tmpdir(), 'store-probe-'))
  const kernel = join(import.meta.dir, 'kernel.ts')
  // each probe against the one before it, so a file is named only for what it changed itself
  const fresh = join(dir, 'before.json')
  const files = tests(web).filter((f) => !f.endsWith('mock-module.test.ts') && /demo\/data\.ts'/.test(readFileSync(f, 'utf8')))
  const probe = (n: number) => {
    const f = join(dir, `probe-${n}.test.ts`)
    writeFileSync(
      f,
      `import { expect, test } from 'bun:test'\nimport { existsSync, readFileSync, writeFileSync } from 'node:fs'\nimport { getState, registry } from '${kernel}'\n` +
        `const now = JSON.stringify({ snap: getState().snap, ui: getState().ui, registry: Object.fromEntries(Object.entries(registry).map(([k, v]) => [k, Array.isArray(v) ? v.length : v && typeof v === 'object' ? Object.keys(v) : v])) })\n` +
        `test(${JSON.stringify(`the store after ${n ? relative(web, files[n - 1]!) : 'nothing'}`)}, () => {\n` +
        `  const was = existsSync('${fresh}') ? readFileSync('${fresh}', 'utf8') : now\n  writeFileSync('${fresh}', now)\n  expect(JSON.parse(now)).toEqual(JSON.parse(was))\n})\n`,
    )
    return f
  }
  const order = [probe(0), ...files.flatMap((f, i) => [`./${relative(join(web, '..'), f)}`, probe(i + 1)])]
  const run = Bun.spawnSync([process.execPath, 'test', ...order], { cwd: join(web, '..'), env: { ...process.env } })
  const out = run.stdout.toString() + run.stderr.toString()
  const left = [...out.matchAll(/\(fail\) the store after (\S+)/g)].map((m) => m[1])
  expect(left).toEqual([])
  expect(out).toMatch(/ 0 fail/)
}, 120_000)

test('every web test mocks a module through mockModule, never a bare mock.module that outlives its file', () => {
  const bare = tests(web).filter((f) => /\bmock\.module\(/.test(readFileSync(f, 'utf8').replace(/\/\/.*$/gm, '')))
  expect(bare.map((f) => relative(web, f))).toEqual([])
})
