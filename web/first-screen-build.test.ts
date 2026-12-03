// dmalis/shepherdr#728: the real app, built, sends the same first screen whatever the hashes of the files that come
// later, and the check still fails a first screen grown past its budget. The same code on a branch head and on its pull
// request's merge commit measured 55 bytes under and 19 over: the first screen's script held the changelog's file name,
// whose hash changes with every commit. Each build here changes every later file (the changelog's too), as a new commit
// changes the changelog's, so each gets a new hash.
//
// dmalis/shepherdr#868: a build is the slow part (brotli at its strongest on every chunk: some 3 s here, 6 to 7 s on
// GitHub's runner, 20 s for the two of the first test, and once 150 s and past 180 s on a runner under load). So this
// file builds each app once, and the case that needs a grown first screen grows a copy of that build's first script
// instead of building a third time. Its limit is 300 s: the two builds' worst time seen (153 s) twice over, and 15
// times their usual one.
import { afterAll, expect, test } from 'bun:test'
import { cpSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { brotliCompressSync } from 'node:zlib'
import { build, type Plugin } from 'vite'
import { brotliOpts } from './compress.ts'
import { BUDGET, firstScreen, readMap, shares, stray } from './first-screen.ts'
import { buildId } from './shared/build.ts'

const at = (p: string) => new URL(p, import.meta.url).pathname
/** what the builds of this file may take: see the head */
const LIMIT = 300_000

/** text brotli can't shrink much */
const noise = (n: number) => {
  let x = 7
  let s = ''
  while (s.length < n) (x = Math.imul(x ^ (x >>> 13), 0x5bd1e995) >>> 0, (s += x.toString(36)))
  return s.slice(0, n)
}

/** the app built into a temp folder, every later file given a line of its own */
async function app(seed: string): Promise<string> {
  const out = mkdtempSync(join(tmpdir(), 'first-screen-build-'))
  const vary: Plugin = {
    name: 'test-vary',
    // the entry's own chunk is only a line that imports the first screen's, which the page then loads itself
    renderChunk: (code, chunk) => (chunk.isEntry || chunk.name === 'first' ? null : `${code}\nglobalThis.__seed=${JSON.stringify(seed)};`),
  }
  await build({ configFile: at('./vite.config.ts'), logLevel: 'silent', plugins: [vary], build: { outDir: out, emptyOutDir: true } })
  return out
}

/** each seed's build is made once, whichever case asks first, and removed after the last */
const built = new Map<string, Promise<string>>()
const once = (seed: string) => built.get(seed) ?? built.set(seed, app(seed)).get(seed)!
afterAll(async () => {
  for (const p of built.values()) rmSync(await p.catch(() => ''), { recursive: true, force: true })
})

/** a copy of a build whose first screen's script has grown by `grow` characters, and its brotli copy (the one the
 *  check counts) made as the build makes it */
function grown(d: string, grow: number): string {
  const out = mkdtempSync(join(tmpdir(), 'first-screen-grown-'))
  cpSync(d, out, { recursive: true })
  const first = join(out, 'assets', readdirSync(join(out, 'assets')).find((f) => f.startsWith('first-') && f.endsWith('.js'))!)
  const code = Buffer.from(`${readFileSync(first, 'utf8')}\nglobalThis.__grown=${JSON.stringify(noise(grow))};`)
  writeFileSync(first, code)
  writeFileSync(first + '.br', brotliCompressSync(code, brotliOpts(code)))
  return out
}

const later = (d: string) => readdirSync(join(d, 'assets')).filter((f) => f.endsWith('.js') && !f.startsWith('first-')).sort()
const first = (d: string) => firstScreen(d).chunks.map((c) => readFileSync(join(d, c.file + '.br')))

test('two builds whose later files have new hashes send the same first screen, byte for byte', async () => {
  const [a, b] = [await once('one'), await once('two')]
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
}, LIMIT)

// dmalis/shepherdr#850: one import of a row from settings.tsx once brought the whole window into the first screen
test("Settings' window, its rows' source line and the settings schema come after the first screen", async () => {
  const d = await once('one')
  const map = readMap(d)!
  const here = new Set(Object.keys(shares(firstScreen(d), map)))
  const later = ['web/src/settings.tsx', 'web/src/settings-source.tsx', 'web/shared/settings-schema.json', 'web/plugins/alerts/space-row.tsx', 'web/src/vision-row.tsx', 'web/plugins/inbox/device-check.tsx']
  // each is in the build (a renamed file would pass for the wrong reason), and none in the first screen
  expect(later.filter((m) => !map.modules[m]?.chunk)).toEqual([])
  expect(later.filter((m) => here.has(m))).toEqual([])
}, LIMIT)

test('a real build whose first screen grew past the budget fails the check', async () => {
  const d = grown(await once('one'), 80 * 1024)
  try {
    expect(firstScreen(d).br).toBeGreaterThan(BUDGET)
    const run = Bun.spawnSync(['bun', at('./first-screen.ts'), d], { env: { ...process.env, GITHUB_ACTIONS: '' } })
    expect(run.exitCode).toBe(1)
    expect(run.stderr.toString()).toMatch(/over the 250\.0 kB budget/)
  } finally {
    rmSync(d, { recursive: true, force: true })
  }
}, LIMIT)
