// fork #163: the page starts without waiting in line (boot.ts), and its heavy parts come when first used (later.tsx).
// The built first screen's size check has its own tests (web/first-screen.test.ts).
import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { boot } from './boot.ts'
import { later, openLater, warmLater } from './later.tsx'
import type { ClientPlugin } from './kernel.ts'

const plugin = (name: string): ClientPlugin => ({ name, setup: () => undefined }) as ClientPlugin

test('api/me and the link go out before any plugin has loaded; plugins load side by side, install in order', async () => {
  const seen: string[] = []
  const waiting: (() => void)[] = []
  const slow = (name: string) => ({
    name,
    load: () => {
      seen.push(`load ${name}`)
      return new Promise<{ default: ClientPlugin }>((ok) => waiting.push(() => ok({ default: plugin(name) })))
    },
  })
  let installed: string[] = []
  let enabled: string[] = []
  const done = boot({
    plugins: [plugin('chat'), slow('voice'), slow('screens')],
    enabled: ['chat', 'voice', 'screens'],
    user: [],
    me: () => (seen.push('me'), Promise.resolve(new Response(JSON.stringify({ off: ['screens'] })))),
    connect: () => void seen.push('connect'),
    install: (ps, en) => ((installed = ps.map((p) => p.name)), (enabled = en)),
  })
  // nothing has come back yet, and both lazy plugins are already asked for, side by side
  expect(seen).toEqual(['me', 'connect', 'load voice', 'load screens'])
  expect(installed).toEqual([])
  waiting.reverse().forEach((go) => go())
  expect(await done).toEqual(['screens'])
  // the list's order, and a plugin switched off is neither installed nor enabled
  expect(installed).toEqual(['chat', 'voice'])
  expect(enabled).toEqual(['chat', 'voice'])
  expect((globalThis as { shepherdrOff?: string[] }).shepherdrOff).toEqual(['screens'])
})

test('a plugin that fails to load is left out, and the link being down leaves every plugin on', async () => {
  let installed: string[] = []
  const off = await boot({
    plugins: [plugin('chat'), { name: 'broken', load: () => Promise.reject(new Error('gone')) }],
    enabled: ['chat', 'broken'],
    user: [],
    me: () => Promise.reject(new Error('offline')),
    connect: () => undefined,
    install: (ps) => void (installed = ps.map((p) => p.name)),
  })
  expect(off).toEqual([])
  expect(installed).toEqual(['chat'])
})

test('the link’s snapshot, come while the plugins loaded, says which are off; a call asked for meanwhile starts once Voice is in', async () => {
  let installed: string[] = []
  let woke = 0
  const off = await boot({
    plugins: [plugin('chat'), { name: 'voice', setup: (reg: { voiceWake: (() => void) | null }) => void (reg.voiceWake = () => void woke++) } as unknown as ClientPlugin],
    enabled: ['chat', 'voice'],
    user: [],
    // api/me failed, but the first snapshot said Voice is off
    me: () => Promise.reject(new Error('offline')),
    connect: () => undefined,
    live: () => ['voice'],
    install: (ps) => void (installed = ps.map((p) => p.name)),
    woke: () => true,
  })
  expect(off).toEqual(['voice'])
  expect(installed).toEqual(['chat'])
  // with Voice on, the early call reaches it once it is installed (the real install fills the registry)
  const kernel = await import('./kernel.ts')
  kernel.registry.voiceWake = null
  await boot({
    plugins: [plugin('voice')],
    enabled: ['voice'],
    user: [],
    me: () => Promise.resolve(new Response('{}')),
    connect: () => undefined,
    live: () => [],
    install: () => void (kernel.registry.voiceWake = () => void woke++),
    woke: () => true,
  })
  expect(woke).toBe(1)
  kernel.registry.voiceWake = null
})

test('the idle warm-up fetches the app’s parts and those of plugins that are on, never a switched-off plugin’s', async () => {
  const asked: string[] = []
  later(() => (asked.push('app'), Promise.resolve(1)))
  later(() => (asked.push('voice'), Promise.resolve(1)), 'voice')
  later(() => (asked.push('screens'), Promise.resolve(1)), 'screens')
  warmLater(['screens'], 0)
  // in a run of every test file, the warm-up first fetches the real parts other files' imports registered, one at a
  // time: wait for it to get here, not a fixed time
  for (let t = Date.now(); !asked.includes('voice') && Date.now() - t < 20_000; ) await new Promise((r) => setTimeout(r, 25))
  // and a moment more, in which a switched-off plugin's part would be asked next
  await new Promise((r) => setTimeout(r, 200))
  expect(asked).toEqual(['app', 'voice'])
}, 30_000)

test('a later part is fetched once, kept, and fetched again after a failure', async () => {
  let asked = 0
  let fail = true
  const part = later(() => (asked++, fail ? Promise.reject(new Error('offline')) : Promise.resolve({ n: 1 })))
  expect(part()).toBeUndefined()
  await expect(part.load()).rejects.toThrow('offline')
  expect(part()).toBeUndefined()
  fail = false
  const [a, b] = await Promise.all([part.load(), part.load()])
  expect(a).toEqual({ n: 1 })
  expect(b).toBe(a)
  expect(part()).toBe(a)
  expect(asked).toBe(2)
})

// dmalis/shepherdr#724: a double tap on New space or Read while its code comes opens one dialog, not two
test('an open from a later part: asks while it comes join the first with the last one’s choice, once here it opens at once, a failure tries again', async () => {
  let fail = true
  let arrive: () => void = () => undefined
  const part = later(() => (fail ? Promise.reject(new Error('offline')) : new Promise<{ n: number }>((ok) => (arrive = () => ok({ n: 1 })))))
  const opened: string[] = []
  const open = openLater(part, (m, what: string) => void opened.push(`${what} ${m.n}`))
  // offline: nothing opens, the app says so, and the next tap asks again
  await open('first')
  expect(opened).toEqual([])
  fail = false
  const taps = [open('a'), open('b'), open('c')]
  expect(opened).toEqual([])
  arrive()
  await Promise.all(taps)
  expect(opened).toEqual(['c 1'])
  // here now: each tap opens at once, in the same turn
  void open('d')
  expect(opened).toEqual(['c 1', 'd 1'])
})

// the seams: start() goes through boot, and each heavy view is reached only through import()
test('pinned: the heavy views are fetched by import(), never imported where the first screen starts', () => {
  const read = (p: string) => readFileSync(new URL(p, import.meta.url), 'utf8')
  expect(read('./main.tsx')).toContain("const off = await boot({ plugins, enabled, user, me: () => fetch('api/me', { signal: AbortSignal.timeout(3000) }), connect })")
  expect(read('./App.tsx')).toContain("laterView(() => import('./settings-window.tsx').then((m) => m.SettingsWindow)")
  expect(read('./App.tsx')).not.toMatch(/from '\.\/settings\.tsx'/)
  expect(read('./picker.tsx')).toContain("later(() => import('./picker-sheet.tsx'))")
  // a failed Settings closes, so no empty scrim is left over the app
  expect(read('./App.tsx')).toContain("m.SettingsWindow), () => setUI({ settings: null }))")
  // what must run inside a tap stays in the first script: the microphone's and the call's audio
  expect(read('./dictate.tsx')).toMatch(/^import \{[^}]*\bdictate\b[^}]*\} from '\.\/dictation\.ts'/m)
  const voice = read('../plugins/voice/client.tsx')
  expect(voice).toMatch(/^import \{[^}]*\bstartCall\b[^}]*\} from '\.\/call\.ts'/m)
  expect(voice).toContain("later(() => import('./screen.ts'), 'voice')")
  expect(voice).not.toMatch(/^import \{[^}]*\} from '\.\/screen\.ts'/m)
  const screens = read('../plugins/screens/client.tsx')
  expect(screens).toContain("later(() => import('./pane.tsx'), 'screens')")
  // Take over waits for the Screen view, so Hand back is there once you drive
  expect(screens).toContain("onClick={() => void pane.load().then(() => { openScreen(k, true); void act(k, 'take'")
  // the Feedback page comes when opened; its row and Report don't take it in
  expect(read('../plugins/feedback/page.ts')).toContain("later(() => import('./rows.tsx'), 'feedback')")
  for (const f of ['../plugins/feedback/client.tsx', '../plugins/feedback/report.ts', '../plugins/feedback/words.ts'])
    expect(read(f)).not.toMatch(/^import [^;]* from '\.\/rows\.tsx'/m)
  // the kernel keeps a call asked for before the plugins were in
  expect(read('./kernel.ts')).toContain('if (!(window as { shepherdrOff?: string[] }).shepherdrOff) wokeEarly = true')
  // xterm's stylesheet comes with the terminal
  expect(read('./styles.css')).not.toContain('xterm.css')
  expect(read('../plugins/terminal/xterm.ts')).toContain("import '@xterm/xterm/css/xterm.css'")
  // no other part of the app takes Settings' rows from the window itself
  for (const f of ['../plugins/search/client.tsx', '../plugins/alerts/space.tsx', '../plugins/shortcuts/client.tsx', '../plugins/voice/settings.tsx', '../plugins/analytics/client.tsx'])
    expect(read(f)).not.toMatch(/from '@client\/settings\.tsx'/)
  // a terminal's view comes when one first opens; the plugin keeps its rows, keys and banner
  const term = read('../plugins/terminal/client.tsx')
  expect(term).toContain("laterView(() => import('./term.tsx').then((m) => m.Term), (p) => p.onEnd?.(), 'terminal')")
  expect(term).not.toMatch(/from '\.\/(term\.tsx|stream\.ts|linklayer\.ts|fit\.ts)'/)
  // words only a later part says live apart from the first screen's: Rollup brings a shared file whole
  expect(read('../plugins/feedback/report.ts')).not.toMatch(/from '\.\/words\.ts'/)
  expect(read('../plugins/inbox/words.ts')).not.toContain('export function deviceOf')
  // the voice agent's spec is built only where it is used, not when core/voice.js loads for dictation
  expect(read('../../core/voice.js')).toContain('export const SPEC = /* @__PURE__ */ specTag();')
})
