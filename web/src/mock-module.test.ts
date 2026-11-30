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

test('every web test mocks a module through mockModule, never a bare mock.module that outlives its file', () => {
  const bare = tests(web).filter((f) => /\bmock\.module\(/.test(readFileSync(f, 'utf8').replace(/\/\/.*$/gm, '')))
  expect(bare.map((f) => relative(web, f))).toEqual([])
})
