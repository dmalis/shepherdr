// dmalis/shepherdr#728: the real app, built, sends the same first screen whatever the hashes of the files that come
// later, and the check still fails a first screen grown past its budget. The same code on a branch head and on its pull
// request's merge commit measured 55 bytes under and 19 over: the first screen's script held the changelog's file name,
// whose hash changes with every commit. Each build here changes every later file (the changelog's too), as a new commit
// changes the changelog's, so each gets a new hash.
import { expect, test } from 'bun:test'
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { build, type Plugin } from 'vite'
import { BUDGET, firstScreen, stray } from './first-screen.ts'
import { buildId } from './shared/build.ts'

const at = (p: string) => new URL(p, import.meta.url).pathname

/** text brotli can't shrink much */
const noise = (n: number) => {
  let x = 7
  let s = ''
  while (s.length < n) (x = Math.imul(x ^ (x >>> 13), 0x5bd1e995) >>> 0, (s += x.toString(36)))
  return s.slice(0, n)
}

/** the app built into a temp folder, every later file given a line of its own, and the first screen's maybe grown */
async function app(seed: string, grow = 0): Promise<string> {
  const out = mkdtempSync(join(tmpdir(), 'first-screen-build-'))
  const vary: Plugin = {
    name: 'test-vary',
    // the entry's own chunk is only a line that imports the first screen's, which the page then loads itself
    renderChunk: (code, chunk) =>
      chunk.isEntry ? null : chunk.name === 'first' ? (grow ? `${code}\nglobalThis.__grown=${JSON.stringify(noise(grow))};` : null) : `${code}\nglobalThis.__seed=${JSON.stringify(seed)};`,
  }
  await build({ configFile: at('./vite.config.ts'), logLevel: 'silent', plugins: [vary], build: { outDir: out, emptyOutDir: true } })
  return out
}

const later = (d: string) => readdirSync(join(d, 'assets')).filter((f) => f.endsWith('.js') && !f.startsWith('first-')).sort()
const first = (d: string) => firstScreen(d).chunks.map((c) => readFileSync(join(d, c.file + '.br')))

test('two builds whose later files have new hashes send the same first screen, byte for byte', async () => {
  const [a, b] = [await app('one'), await app('two')]
  try {
    // every later file has a new name, the changelog's too
    const [la, lb] = [later(a), later(b)]
    expect(la.length).toBeGreaterThan(5)
    expect(la.filter((f) => lb.includes(f))).toEqual([])
    expect(la.some((f) => f.includes('changelog'))).toBe(true)
    // the first screen: the same files, the same bytes sent, the same size
    expect(firstScreen(a).chunks.map((c) => c.file)).toEqual(firstScreen(b).chunks.map((c) => c.file))
    expect(Buffer.concat(first(a)).equals(Buffer.concat(first(b)))).toBe(true)
    expect(firstScreen(a).br).toBe(firstScreen(b).br)
    expect(stray(a)).toEqual([])
    // the page maps the names: its import map holds each later file's hashed name
    const page = readFileSync(join(b, 'index.html'), 'utf8')
    expect(page).toContain('<script type="importmap">')
    for (const f of lb) expect(page).toContain(`./assets/${f}`)
    // so an open page still learns of the new build (web/shared/build.ts) though its first screen's file is the same,
    // and reloads before it asks for a later file the service no longer has
    expect(buildId(page)).not.toBe(buildId(readFileSync(join(a, 'index.html'), 'utf8')))
  } finally {
    for (const d of [a, b]) rmSync(d, { recursive: true, force: true })
  }
}, 180_000)

test('a real build whose first screen grew past the budget fails the check', async () => {
  const d = await app('one', 80 * 1024)
  try {
    expect(firstScreen(d).br).toBeGreaterThan(BUDGET)
    const run = Bun.spawnSync(['bun', at('./first-screen.ts'), d], { env: { ...process.env, GITHUB_ACTIONS: '' } })
    expect(run.exitCode).toBe(1)
    expect(run.stderr.toString()).toMatch(/over the 250\.0 kB budget/)
  } finally {
    rmSync(d, { recursive: true, force: true })
  }
}, 180_000)
