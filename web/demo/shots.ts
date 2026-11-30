// Proof shots: the built demo's screens, taken from a list of named click paths, each at a phone's width and a
// desktop's, light and dark (four pictures a path). For a task's proof, instead of a screenshot script by hand.
//
//   bun run build && bun web/demo/shots.ts <list.json|list.ts> --out <dir> [--only a,b] [--jobs 3]
//       [--sizes phone,desktop] [--themes light,dark] [--motion reduced]
//   bun web/demo/shots.ts --self-check     # the helper's own check: a bad path, a blank page and a crash fail
//   bun web/demo/shots.ts --crop <picture> <x,y,width,height> --out <file.png>
//       # any picture you have (a shepherdr-browser screenshot) cut to a box in its own pixels, with no image library
//
// The list (JSON, or a .ts file whose default export is the same) is an array of paths, or { case, paths }:
//
//   { "case": "radar", "paths": [
//     { "name": "radar-shop", "url": "?place=p:mac-mini:shop&page=radar" },
//     { "name": "loop-settings", "url": "?place=p:mac-mini:shop&page=radar",
//       "steps": [{ "click": "role=button[name=\"Loop settings\"]" }, { "wait": "role=dialog" }], "crop": "role=dialog" } ] }
//
// A path: `name` (letters, digits, - and _: the files are <name>-<phone|desktop>-<light|dark>.png), `url` (the demo's
// address after its host, `?…` or `/…`; default `/`), `case` (the demo's ?case=, default the list's), `steps`, and
// optionally `crop` (a selector, or { x, y, width, height }), `full` (the whole scrolled page) and `sizes`/`themes`.
// A step is one of (selectors are Playwright's: CSS, `text=…`, `role=button[name="…"]`; the first visible match):
//   { "click": sel }  { "type": sel, "text": "…" }  { "press": "Escape" }  { "wait": sel }  { "gone": sel }
//   { "scroll": sel }  { "spaces": true }  { "goto": "?…" }  { "eval": "js" }  { "sleep": ms }
//   { "change": { "tasks": "SHOP-12", "set": { "status": "done" } } }   (a row changed elsewhere: serve.ts /demo/change)
// and may carry `"on": "phone"` or `"on": "desktop"` to run at that size only.
//
// The chores it does itself:
//   - a fresh demo server for every path and size, on a port it takes itself (or --port and up, which must be free),
//     and its own browser (a fresh profile): two runs, two jobs or two paths never share a case cookie, the demo's
//     day or a setting a path changed, so `--jobs` shots run side by side;
//   - the one-time notice (personal analytics) is marked seen before any page opens;
//   - on a phone, the spaces list opens by itself when a click's target is in it, once the target had its moment
//     (DRAWN) to be drawn by the step before (`{ "spaces": true }` opens it outright);
//   - each page waits for the app's first snapshot and any visible Loading (`"loading": true` on a path takes the
//     loading screen instead), its fonts and pictures, and for every animation to end before its picture;
//   - reduced motion off, the device's and Shepherdr's Motion setting (`--motion reduced` sets both);
//   - light and dark are the device's (the app's theme is System), so both pictures show one state; a step that
//     fixes the app's theme fails the picture it would mislabel.
// It fails loudly, naming the path, size and step: a missing element, an app that never came or still loads, a page
// with nothing on it, a picture of one colour, a crashed tab or browser, a port that is taken. A failed shot writes
// no file (an older one of that name is removed), and the run exits 1 after trying every path.
//
// Chrome: $CHROME, else agent-browser's, else google-chrome / chromium on PATH (tap-check.ts's chrome()).
import { existsSync, mkdirSync, rmSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { chromium, type Browser, type BrowserContext, type Locator, type Page } from 'playwright-core'
import { chrome } from './tap-check.ts'

export const SIZES = { phone: { width: 390, height: 844 }, desktop: { width: 1280, height: 800 } } as const
export type Size = keyof typeof SIZES
export const THEMES = ['light', 'dark'] as const
export type Theme = (typeof THEMES)[number]
export type Box = { x: number; y: number; width: number; height: number }
const ACTS = ['click', 'type', 'press', 'wait', 'gone', 'scroll', 'spaces', 'goto', 'eval', 'sleep', 'change'] as const
type Act = (typeof ACTS)[number]
export type Step = { [K in Exclude<Act, 'change'>]?: string | number | boolean } & { change?: Record<string, unknown>; text?: string; on?: Size }
export interface Shot {
  name: string
  url: string
  case?: string
  steps: Step[]
  crop?: string | Box
  full?: boolean
  /** a loading screen is what this path shows: don't wait it out */
  loading?: boolean
  sizes: Size[]
  themes: Theme[]
}

/** how long a step waits for its element, and a page for the app */
export const WAIT = 10_000
const APP = 15_000

/** the list, checked: every mistake in it named at once, before a browser starts */
export function parseList(raw: unknown, o: { sizes?: Size[]; themes?: Theme[] } = {}): Shot[] {
  const top = Array.isArray(raw) ? { paths: raw } : (raw as { case?: unknown; paths?: unknown })
  if (!top || typeof top !== 'object' || !Array.isArray(top.paths)) throw new Error('the list is an array of paths, or { "case": …, "paths": [ … ] }')
  if (top.case !== undefined && (typeof top.case !== 'string' || !/^\w+$/.test(top.case))) throw new Error(`the list's case "${top.case}" is not a word`)
  const errs: string[] = []
  const names = new Set<string>()
  const out: Shot[] = []
  for (const [i, p] of (top.paths as Record<string, unknown>[]).entries()) {
    const at = `path ${i + 1}${p && typeof p.name === 'string' ? ` (${p.name})` : ''}`
    const bad = (m: string) => void errs.push(`${at}: ${m}`)
    if (!p || typeof p !== 'object') { bad('not an object'); continue }
    for (const k of Object.keys(p)) if (!['name', 'url', 'case', 'steps', 'crop', 'full', 'loading', 'sizes', 'themes'].includes(k)) bad(`unknown key "${k}"`)
    const name = p.name
    if (typeof name !== 'string' || !/^[\w-]+$/.test(name)) bad('needs a name of letters, digits, - and _')
    else if (names.has(name)) bad('a second path with this name')
    else names.add(name)
    const url = p.url ?? '/'
    if (typeof url !== 'string' || !/^[/?]/.test(url)) bad('its url starts with / or ? (the demo\'s address after its host)')
    const kase = p.case ?? top.case
    if (kase !== undefined && (typeof kase !== 'string' || !/^\w+$/.test(kase))) bad(`its case "${kase}" is not a word`)
    const steps = p.steps ?? []
    if (!Array.isArray(steps)) bad('its steps are a list')
    else steps.forEach((s: Record<string, unknown>, n) => {
      const where = `step ${n + 1}`
      if (!s || typeof s !== 'object') return bad(`${where} is not an object`)
      const acts = Object.keys(s).filter((k) => (ACTS as readonly string[]).includes(k))
      const extra = Object.keys(s).filter((k) => !(ACTS as readonly string[]).includes(k) && k !== 'on' && !(k === 'text' && 'type' in s))
      if (acts.length !== 1) return bad(`${where} needs exactly one of ${ACTS.join(', ')}`)
      if (extra.length) return bad(`${where} has unknown key "${extra[0]}"`)
      const act = acts[0] as Act, v = s[act]
      if (s.on !== undefined && !(s.on in SIZES)) bad(`${where}: on is phone or desktop`)
      if (act === 'change') { if (!v || typeof v !== 'object' || Array.isArray(v)) bad(`${where}: change takes what POST /demo/change takes, e.g. { "tasks": "SHOP-12", "set": { "status": "done" } }`) }
      else if (act === 'sleep' ? typeof v !== 'number' || v < 0 || v > 30_000 : act === 'spaces' ? v !== true : typeof v !== 'string' || !v) bad(`${where}: ${act} ${act === 'sleep' ? 'takes milliseconds, at most 30000' : act === 'spaces' ? 'is true' : 'takes a string'}`)
      if (act === 'type' && typeof s.text !== 'string') bad(`${where}: type needs its "text"`)
      if (act === 'goto' && typeof v === 'string' && !/^[/?]/.test(v)) bad(`${where}: goto starts with / or ?`)
    })
    const crop = p.crop as unknown
    if (crop !== undefined && !(typeof crop === 'string' && crop) && !(crop && typeof crop === 'object' && ['x', 'y', 'width', 'height'].every((k) => typeof (crop as Record<string, unknown>)[k] === 'number'))) bad('crop is a selector or { x, y, width, height }')
    if (p.full !== undefined && typeof p.full !== 'boolean') bad('full is true or false')
    if (p.loading !== undefined && typeof p.loading !== 'boolean') bad('loading is true or false')
    if (crop !== undefined && p.full) bad('crop or full, not both')
    const sizes = (p.sizes ?? o.sizes ?? Object.keys(SIZES)) as Size[]
    const themes = (p.themes ?? o.themes ?? THEMES) as Theme[]
    if (!Array.isArray(sizes) || !sizes.length || sizes.some((z) => !(z in SIZES))) bad('sizes are phone and/or desktop')
    if (!Array.isArray(themes) || !themes.length || themes.some((t) => !THEMES.includes(t))) bad('themes are light and/or dark')
    out.push({ name: name as string, url: url as string, case: kase as string | undefined, steps: steps as Step[], crop: crop as Shot['crop'], full: p.full as boolean | undefined, loading: p.loading as boolean | undefined, sizes, themes })
  }
  if (!out.length && !errs.length) errs.push('the list has no paths')
  if (errs.length) throw new Error(`the list has ${errs.length === 1 ? 'a mistake' : `${errs.length} mistakes`}:\n  ${errs.join('\n  ')}`)
  return out
}

/** the address a path opens: its case added unless it names one */
export function addressOf(base: string, url: string, kase?: string) {
  const u = new URL(url, base)
  if (kase && !u.searchParams.has('case')) u.searchParams.set('case', kase)
  return u.toString()
}

/** a demo server of its own, the one-time notice already seen. No port: the server takes a free one itself and says
 *  which (no gap between a probe and its listen for another run to take it); a port that is taken fails */
export async function startDemo(port = 0) {
  const server = Bun.spawn(['bun', new URL('./serve.ts', import.meta.url).pathname, String(port)], { stdout: 'pipe', stderr: 'pipe' })
  const fail = async (why: string) => {
    server.kill()
    const lines = (await new Response(server.stderr).text().catch(() => '')).trim().split('\n')
    const err = (lines.find((l) => /EADDRINUSE|in use|error/i.test(l)) ?? lines.pop())?.trim()
    throw new Error(`the demo did not start${port ? ` on port ${port}` : ''}: ${why}${err ? ` (${err})` : ''}`)
  }
  // its own line, `demo on http://127.0.0.1:<port>/`, printed once it listens
  const reader = server.stdout.getReader()
  let said = ''
  const deadline = Date.now() + 15_000
  while (!/demo on (http:\S+\/)\n/.test(said)) {
    const r = await Promise.race([reader.read(), Bun.sleep(Math.max(0, deadline - Date.now())).then(() => null)])
    if (!r) return fail('it said nothing for 15 s')
    if (r.done) return fail(`its server stopped${port ? ': is the port taken?' : ''}`)
    said += new TextDecoder().decode(r.value)
  }
  reader.releaseLock()
  void server.stdout.pipeTo(new WritableStream()).catch(() => undefined)
  void new Response(server.stderr).text().then((t) => t.trim() && process.stderr.write(t + '\n')).catch(() => undefined)
  const url = /demo on (http:\S+\/)\n/.exec(said)![1]!
  const r = await fetch(`${url}api/action`, { method: 'POST', body: JSON.stringify({ type: 'analytics', do: 'noted' }) }).catch((e) => e as Error)
  if (r instanceof Error || !r.ok) return fail(`it did not take the one-time notice as seen (${r instanceof Error ? r.message : r.status})`)
  return { server, url }
}

/** the first visible match: what a person sees and taps */
const find = (page: Page, sel: string): Locator => page.locator(sel).locator('visible=true').first()
/** how long a step's target may take to be drawn after the step before it, before it counts as not there */
export const DRAWN = 2000
/** the target is on screen, or comes within DRAWN: the page drew what the last step opened */
const shows = (page: Page, sel: string) => find(page, sel).waitFor({ timeout: DRAWN }).then(() => true, () => false)

/** the app is there and shows something */
async function assertShown(page: Page, what: string) {
  const r = await page.evaluate(() => {
    const app = document.querySelector('.app')
    const text = (document.body?.innerText ?? '').trim()
    return { app: !!app && (app as HTMLElement).getBoundingClientRect().height > 0, text: text.length }
  })
  if (!r.app) throw new Error(`${what}: the app is not on the page (a blank or wrong page)`)
  if (!r.text) throw new Error(`${what}: the page shows no words (blank)`)
}

/** every finite animation ended, fonts and pictures in, then two frames */
async function settle(page: Page) {
  await page.evaluate(async () => {
    const cap = (p: Promise<unknown>, ms: number) => Promise.race([p, new Promise((r) => setTimeout(r, ms))])
    await cap(document.fonts.ready, 5000)
    const imgs = [...document.images].filter((i) => !i.complete && i.loading !== 'lazy')
    await cap(Promise.all(imgs.map((i) => new Promise((r) => { i.addEventListener('load', r, { once: true }); i.addEventListener('error', r, { once: true }) }))), 5000)
    for (let round = 0; round < 3; round++) {
      const running = document.getAnimations().filter((a) => a.playState === 'running' && a.effect?.getComputedTiming().iterations !== Infinity)
      if (!running.length) break
      await cap(Promise.all(running.map((a) => a.finished.catch(() => undefined))), 3000)
    }
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
  })
}

/** a picture's share of its most common colour, and how many colours it has (a blank shot is one colour) */
async function colours(judge: Page, png: Buffer) {
  return judge.evaluate(async (b64) => {
    const img = new Image()
    img.src = `data:image/png;base64,${b64}`
    await img.decode()
    const c = new OffscreenCanvas(img.width, img.height)
    const g = c.getContext('2d')!
    g.drawImage(img, 0, 0)
    const d = g.getImageData(0, 0, img.width, img.height).data
    const count = new Map<number, number>()
    for (let i = 0; i < d.length; i += 4) {
      const k = (d[i]! << 16) | (d[i + 1]! << 8) | d[i + 2]!
      count.set(k, (count.get(k) ?? 0) + 1)
    }
    const top = Math.max(...count.values())
    return { distinct: count.size, top: top / (d.length / 4) }
  }, png.toString('base64'))
}

/** one colour, or as good as: nothing drawn */
export const looksBlank = (c: { distinct: number; top: number }) => c.distinct < 3 || c.top > 0.999

/** what still loads on the page: the app before its first snapshot (.boot), or a visible Loading (aria-busy) */
export const LOADING = '.device.boot, [aria-busy="true"]'

/** the page done loading, or a loud failure naming what still loads */
async function loaded(page: Page, what: string, sel = LOADING) {
  const busy = page.locator(sel).locator('visible=true')
  try {
    await page.waitForFunction((sel) => ![...document.querySelectorAll<HTMLElement>(sel)].some((e) => e.checkVisibility()), sel, { timeout: APP })
  } catch {
    const said = ((await busy.first().innerText().catch(() => '')) || 'a loading screen').trim().split('\n')[0]
    throw new Error(`${what}: still loading after ${APP / 1000} s (“${said}”); give the path "loading": true to take a loading screen`)
  }
}

/** the app's own theme, when a step picked one (Settings › Theme): the device's light or dark no longer shows */
async function assertTheme(page: Page, theme: Theme, what: string) {
  const fixed = await page.evaluate(() => document.documentElement.dataset.theme ?? '')
  if (fixed && (fixed === 'light') !== (theme === 'light')) throw new Error(`${what}: the app's theme is set to ${fixed}, so this ${theme} picture would show ${fixed}; give the path "themes": ["${fixed === 'light' ? 'light' : 'dark'}"]`)
}

type Run = { shot: Shot; size: Size }
type Done = { name: string; files: string[]; error?: string; warnings: string[] }

async function runStep(page: Page, s: Step, size: Size) {
  if (s.click !== undefined) {
    const sel = String(s.click)
    // on a phone, what is in the spaces list needs the list open first. What the last step opened may not be drawn
    // yet (Settings from the list: the list closes, then Settings comes), so the target gets its moment before the
    // list is taken for its home: else the list's button, by then under Settings, waits out its click (#687)
    if (size === 'phone' && !(await shows(page, sel))) {
      const list = page.locator('button[aria-label="Spaces"]').locator('visible=true').first()
      if (await list.count()) {
        await list.click({ timeout: WAIT }).catch((e: Error) => {
          throw new Error(`nothing visible matches ${sel}, and the spaces list would not open to look there (${e.message.split('\n')[0]})`)
        })
        await page.locator('nav.drawer').waitFor({ timeout: WAIT }).catch(() => undefined)
      }
    }
    await find(page, sel).click({ timeout: WAIT })
  } else if (s.type !== undefined) await find(page, String(s.type)).fill(s.text ?? '', { timeout: WAIT })
  else if (s.press !== undefined) await page.keyboard.press(String(s.press))
  else if (s.wait !== undefined) await find(page, String(s.wait)).waitFor({ timeout: WAIT })
  else if (s.gone !== undefined) await page.locator(String(s.gone)).locator('visible=true').first().waitFor({ state: 'detached', timeout: WAIT })
  else if (s.scroll !== undefined) await find(page, String(s.scroll)).scrollIntoViewIfNeeded({ timeout: WAIT })
  else if (s.spaces !== undefined) {
    if (size !== 'phone') return
    await page.locator('button[aria-label="Spaces"]').locator('visible=true').first().click({ timeout: WAIT })
    await page.locator('nav.drawer').waitFor({ timeout: WAIT })
  } else if (s.goto !== undefined) {
    await page.goto(new URL(String(s.goto), page.url()).toString())
    await page.locator('.app').waitFor({ timeout: APP })
  } else if (s.eval !== undefined) await page.evaluate(String(s.eval))
  else if (s.sleep !== undefined) await page.waitForTimeout(Number(s.sleep))
  else if (s.change !== undefined) {
    // a row changed elsewhere while the page is open (serve.ts change()); a row it doesn't know fails the step
    const r = await fetch(new URL('/demo/change', page.url()), { method: 'POST', body: JSON.stringify(s.change) })
    if (!r.ok) throw new Error(`the demo did not change it: ${await r.text()}`)
  }
}

/** "x,y,width,height" in a picture's own pixels */
export function parseBox(s: string | undefined): Box {
  const n = (s ?? '').split(',').map((x) => Number(x.trim()))
  if (n.length !== 4 || n.some((x) => !Number.isInteger(x) || x < 0) || !n[2] || !n[3]) throw new Error(`the box is x,y,width,height in whole pixels, width and height above 0, not "${s ?? ''}"`)
  return { x: n[0]!, y: n[1]!, width: n[2]!, height: n[3]! }
}

/** a PNG's width and height, from its header */
export function pngSize(b: Uint8Array) {
  const v = new DataView(b.buffer, b.byteOffset, b.byteLength)
  if (b.length < 24 || v.getUint32(0) !== 0x89504e47) throw new Error('not a PNG')
  return { width: v.getUint32(16), height: v.getUint32(20) }
}

/** a picture you already have (a shepherdr-browser screenshot, a tall shot) cut to a box in its own pixels, with this
 *  helper's Chrome: no image library needed (the dev VM's python has no PIL). Writes a PNG */
export async function cropFile(input: string, box: Box, out: string, browser?: Browser) {
  if (!existsSync(input)) throw new Error(`no picture at ${input}`)
  const type = /\.jpe?g$/i.test(input) ? 'image/jpeg' : /\.webp$/i.test(input) ? 'image/webp' : 'image/png'
  const b64 = Buffer.from(await Bun.file(input).arrayBuffer()).toString('base64')
  const own = !browser
  const b = browser ?? (await chromium.launch({ executablePath: chrome() }))
  try {
    const page = await b.newPage()
    const r = await page.evaluate(async ({ b64, type, box }) => {
      const img = new Image()
      img.src = `data:${type};base64,${b64}`
      await img.decode()
      if (box.x + box.width > img.naturalWidth || box.y + box.height > img.naturalHeight) return { error: `the box ends outside the picture, which is ${img.naturalWidth}×${img.naturalHeight}` }
      const c = new OffscreenCanvas(box.width, box.height)
      c.getContext('2d')!.drawImage(img, box.x, box.y, box.width, box.height, 0, 0, box.width, box.height)
      const blob = await c.convertToBlob({ type: 'image/png' })
      const url = await new Promise<string>((done) => { const f = new FileReader(); f.onload = () => done(String(f.result)); f.readAsDataURL(blob) })
      return { png: url.slice(url.indexOf(',') + 1) }
    }, { b64, type, box })
    await page.close()
    if ('error' in r) throw new Error(r.error)
    await Bun.write(out, Buffer.from(r.png!, 'base64'))
  } finally {
    if (own) await b.close().catch(() => undefined)
  }
}

const describe = (s: Step) => Object.entries(s).filter(([k]) => k !== 'on').map(([k, v]) => `${k} ${JSON.stringify(v)}`).join(', ')

/** one path at one size: open it, take its steps, a picture per theme */
async function shoot(browser: Browser, judge: Page, base: string, run: Run, out: string, motion: 'normal' | 'reduced', crash?: Crash): Promise<Done> {
  const { shot, size } = run
  const name = `${shot.name} ${size}`
  const files = shot.themes.map((t) => join(out, `${shot.name}-${size}-${t}.png`))
  for (const f of files) rmSync(f, { force: true })
  const warnings: string[] = []
  let ctx: BrowserContext | undefined
  let crashed = ''
  const written: string[] = []
  try {
    ctx = await browser.newContext({
      viewport: SIZES[size],
      ...(size === 'phone' ? { hasTouch: true, isMobile: true, deviceScaleFactor: 2 } : { deviceScaleFactor: 1 }),
      reducedMotion: motion === 'reduced' ? 'reduce' : 'no-preference',
      colorScheme: shot.themes[0],
    })
    // Shepherdr's own Motion setting (prefs.ts): System unless the run asks for Reduced; set once, so a step that
    // changes the prefs keeps its change across a reload
    await ctx.addInitScript((m) => {
      try {
        if (sessionStorage.getItem('shots.prefs')) return
        sessionStorage.setItem('shots.prefs', '1')
        const was = JSON.parse(localStorage.getItem('shepherdr.prefs') ?? '{}')
        localStorage.setItem('shepherdr.prefs', JSON.stringify({ ...was, motion: m }))
      } catch { /* the page shows the default */ }
    }, motion === 'reduced' ? 'Reduced' : 'System')
    const page = await ctx.newPage()
    page.on('crash', () => (crashed = 'the tab crashed'))
    page.on('pageerror', (e) => warnings.push(`page error: ${e.message.split('\n')[0]}`))
    const alive = () => {
      if (crashed) throw new Error(crashed)
      if (!browser.isConnected()) throw new Error('the browser stopped mid-shot')
    }
    await page.goto(addressOf(base, shot.url, shot.case))
    await page.locator('.app').waitFor({ timeout: APP }).catch(() => { throw new Error(`${name}: the app never came at ${shot.url}`) })
    // the app's first snapshot always; the page's own Loading too, unless that is what the path shows
    await loaded(page, name, shot.loading ? '.device.boot' : LOADING)
    await settle(page)
    for (const [n, s] of shot.steps.entries()) {
      if (s.on && s.on !== size) continue
      alive()
      try { await runStep(page, s, size) } catch (e) {
        alive()
        const sel = s.click ?? s.type ?? s.wait ?? s.scroll
        const why = typeof sel === 'string' && !(await find(page, sel).count().catch(() => 1))
          ? `nothing visible matches ${sel}${(await page.locator(sel).count().catch(() => 0)) ? ' (it is on the page, hidden)' : ''}`
          : String((e as Error).message).split('\n')[0]
        throw new Error(`${name}: step ${n + 1} (${describe(s)}) failed: ${why}`)
      }
    }
    if (crash?.name === shot.name) {
      if (crash.how === 'browser') await browser.close()
      else {
        await page.goto('chrome://crash', { timeout: 3000 }).catch(() => undefined)
        for (let i = 0; i < 40 && !crashed; i++) await Bun.sleep(50)
      }
    }
    for (const [i, theme] of shot.themes.entries()) {
      alive()
      await page.emulateMedia({ colorScheme: theme })
      await loaded(page, `${name} ${theme}`, shot.loading ? '.device.boot' : LOADING)
      await settle(page)
      alive()
      await assertShown(page, `${name} ${theme}`)
      await assertTheme(page, theme, `${name} ${theme}`)
      let png: Buffer
      if (typeof shot.crop === 'string') {
        const el = find(page, shot.crop)
        if (!(await el.count())) throw new Error(`${name} ${theme}: nothing to crop to: ${shot.crop}`)
        png = await el.screenshot({ animations: 'disabled', timeout: WAIT })
      } else png = await page.screenshot({ animations: 'disabled', fullPage: !!shot.full, ...(shot.crop ? { clip: shot.crop } : {}) })
      alive()
      const c = await colours(judge, png)
      if (looksBlank(c)) throw new Error(`${name} ${theme}: the picture is blank (${c.distinct} colour${c.distinct === 1 ? '' : 's'}, ${(c.top * 100).toFixed(1)}% one colour)`)
      await Bun.write(files[i]!, png)
      written.push(files[i]!)
    }
    return { name, files: written, warnings }
  } catch (e) {
    // a half-done path leaves nothing behind: no picture that could pass for its state
    for (const f of written) rmSync(f, { force: true })
    let msg = String((e as Error).message ?? e).split('\n')[0]!
    if (crashed && !msg.includes(crashed)) msg = `${name}: ${crashed} (${msg})`
    else if (!browser.isConnected() && !msg.includes('browser stopped')) msg = `${name}: the browser stopped mid-shot (${msg})`
    else if (!msg.startsWith(shot.name)) msg = `${name}: ${msg}`
    return { name, files: [], error: msg, warnings }
  } finally {
    await ctx?.close().catch(() => undefined)
  }
}

export interface Options {
  out: string
  jobs?: number
  motion?: 'normal' | 'reduced'
  port?: number
  log?: (line: string) => void
  /** the self-check's crash: this path's tab crashes, or the whole browser stops, after its steps */
  crash?: Crash
}
type Crash = { name: string; how: 'tab' | 'browser' }

/** every path at every size, `jobs` at a time (a demo server each); every result, failed or not */
export async function takeShots(shots: Shot[], o: Options): Promise<Done[]> {
  const log = o.log ?? ((l: string) => console.log(l))
  mkdirSync(o.out, { recursive: true })
  const runs: Run[] = shots.flatMap((shot) => shot.sizes.map((size) => ({ shot, size })))
  if (!runs.length) throw new Error('no shots to take')
  const want = o.jobs ?? 3
  if (!Number.isInteger(want) || want < 1 || want > 16) throw new Error(`jobs is a whole number from 1 to 16, not ${want}`)
  const jobs = Math.min(want, runs.length)
  let browser: Browser | undefined
  let judge: Page
  // a browser that stopped comes back for the paths after it; the shot it stopped in has failed
  let relaunching: Promise<void> | null = null
  const ensure = async () => {
    if (browser?.isConnected()) return
    relaunching ??= (async () => {
      if (browser) log('! the browser stopped: starting a new one for the rest')
      browser = await chromium.launch({ executablePath: chrome() })
      judge = await browser.newPage()
    })().finally(() => (relaunching = null))
    await relaunching
  }
  const results: Done[] = []
  let next = 0
  try {
    await ensure()
    // each shot on a demo of its own, started fresh: nothing a path changed (a setting, a sent message) reaches the next
    await Promise.all(Array.from({ length: jobs }, async (_, job) => {
      while (next < runs.length) {
        const run = runs[next++]!
        await ensure()
        let r: Done
        const demo = await startDemo(o.port ? o.port + job : 0).catch((e) => e as Error)
        if (demo instanceof Error) r = { name: `${run.shot.name} ${run.size}`, files: [], error: `${run.shot.name} ${run.size}: ${demo.message}`, warnings: [] }
        else {
          try { r = await shoot(browser!, judge, demo.url, run, o.out, o.motion ?? 'normal', o.crash) } finally {
            demo.server.kill()
            await demo.server.exited
          }
        }
        results.push(r)
        log(r.error ? `✗ ${r.error}` : `✓ ${r.name}: ${r.files.map((f) => f.split('/').pop()).join(', ')}`)
        for (const w of r.warnings) log(`  ${r.name}: ${w}`)
      }
    }))
  } finally {
    await browser?.close().catch(() => undefined)
  }
  return results
}

/** the helper's own check: a good path gives its four pictures; a missing element, a page with no words, a picture
 *  of one colour, a wrong page, a crashed tab and a stopped browser each fail by name and leave no picture (an older
 *  one of that name too), and the paths after a stopped browser still get theirs */
async function selfCheck(out: string) {
  const radar = `?place=${encodeURIComponent('p:mac-mini:shop')}&page=radar`
  const one = { sizes: ['desktop'], themes: ['light'] }
  // a cover over the whole page in the canvas's own colour: words on the page, nothing in the picture
  const cover = 'const d = document.createElement("div"); d.style.cssText = "position:fixed;inset:0;z-index:2147483647;background:#808080"; document.body.append(d)'
  const fails: string[] = []
  const lines: string[] = []
  const log = (l: string) => lines.push(l)
  // an older picture of a path that now fails is removed, never left to pass for it
  mkdirSync(out, { recursive: true })
  await Bun.write(join(out, 'missing-phone-light.png'), 'old')
  const first = await takeShots(parseList({
    case: 'radar',
    paths: [
      { name: 'good', url: radar, steps: [{ wait: 'text=Loop settings' }] },
      { name: 'missing', url: '/', steps: [{ click: 'role=button[name="No such button"]' }], sizes: ['phone'] },
      { name: 'empty', url: '/', steps: [{ eval: 'document.body.style.visibility = "hidden"' }], ...one },
      { name: 'blank', url: '/', steps: [{ eval: cover }], ...one },
      { name: 'crash', url: '/', steps: [{ wait: '.app' }], ...one },
      { name: 'wrongpage', url: '/api/me', ...one },
      // a phone's plain click on what the last step opened, before it is drawn: Settings from the spaces list, then
      // its General (#687: it once took General for a row of the list, whose button was under Settings by then)
      { name: 'phonesettings', url: '/', steps: [{ click: 'role=button[name="Settings"]' }, { click: 'text=General' }, { wait: 'text=Everything' }], sizes: ['phone'], themes: ['light'] },
    ],
  }), { out, jobs: 2, log, crash: { name: 'crash', how: 'tab' } })
  // one job, so these follow each other: a setting one path changes doesn't reach the next (a demo of its own each);
  // Files answering after 4 s is waited out, or taken as it loads when the path asks; then the browser stops mid-run:
  // that shot fails, the next path still works
  const api = (body: string) => `fetch("/api/action", { method: "POST", body: JSON.stringify(${body}) }).then((r) => r.json())`
  const busy = '!!document.querySelector(\'[aria-busy="true"]\')'
  const files = `?place=${encodeURIComponent('p:mac-mini:notes')}&pane=files`
  const second = await takeShots(parseList({
    case: 'radar',
    paths: [
      { name: 'change', url: '/', steps: [{ eval: `${api('{ type: "analytics", do: "set", on: false }')}` }], ...one },
      { name: 'fresh', url: '/', steps: [{ eval: `${api('{ type: "analytics", do: "state" }')}.then((r) => { if (r.on === false) throw new Error("the last path’s setting stayed") })` }], ...one },
      { name: 'slow', url: files, case: 'slowfiles', steps: [{ eval: `if (${busy}) throw new Error("still loading")` }], ...one },
      { name: 'loading', url: files, case: 'slowfiles', loading: true, steps: [{ eval: `if (!${busy}) throw new Error("not loading")` }], ...one },
      // a row changed elsewhere while the page is open shows on it; a row the demo doesn't have fails the step
      { name: 'changed', url: `?task=SHOP-12`, steps: [{ change: { tasks: 'SHOP-12', set: { name: 'Changed while you looked' } } }, { wait: 'text=Changed while you looked' }], ...one },
      { name: 'nochange', url: '/', steps: [{ change: { tasks: 'NOPE-1', set: { status: 'done' } } }], ...one },
      { name: 'stopped', url: '/', ...one },
      { name: 'after', url: radar, ...one },
    ],
  }), { out, jobs: 1, log, crash: { name: 'stopped', how: 'browser' } })
  // a port another server has: its own server fails, never this one's answers taken for it
  const taken = Bun.serve({ hostname: '127.0.0.1', port: 0, fetch: () => Response.json({ login: 'someone else' }) })
  const third = await takeShots(parseList([{ name: 'taken', url: '/', ...one }]), { out, jobs: 1, log, port: taken.port })
  taken.stop(true)
  for (const jobs of [Number.NaN, 0]) {
    const r = await takeShots(parseList([{ name: 'x', ...one }]), { out, jobs, log }).then(() => 'took shots', (e: Error) => e.message)
    if (!/jobs is a whole number/.test(r)) fails.push(`jobs ${jobs}: ${r}`)
  }
  const results = [...first, ...second, ...third]
  const by = (n: string) => results.filter((r) => r.name.startsWith(`${n} `))
  // a picture cut to a box by the helper itself, in its own pixels; a box past its edge is refused
  const good = join(out, 'good-desktop-light.png'), cut = join(out, 'cut.png')
  if (existsSync(good)) {
    await cropFile(good, { x: 10, y: 20, width: 300, height: 120 }, cut).catch((e) => fails.push(`crop: ${(e as Error).message}`))
    const s = existsSync(cut) ? pngSize(new Uint8Array(await Bun.file(cut).arrayBuffer())) : null
    if (s?.width !== 300 || s.height !== 120) fails.push(`crop: the cut picture is ${s ? `${s.width}×${s.height}` : 'missing'}, not 300×120`)
    const past = await cropFile(good, { x: 0, y: 0, width: 5000, height: 10 }, cut).then(() => 'cut it', (e: Error) => e.message)
    if (!/outside the picture/.test(past)) fails.push(`crop past the edge: ${past}`)
  } else fails.push('crop: no good picture to cut')
  for (const [n, count] of [['good', 4], ['phonesettings', 1], ['after', 1], ['change', 1], ['fresh', 1], ['slow', 1], ['loading', 1], ['changed', 1]] as const) {
    const ok = by(n)
    if (ok.some((r) => r.error) || ok.reduce((k, r) => k + r.files.length, 0) !== count) fails.push(`${n}: did not give its ${count} picture${count === 1 ? '' : 's'}: ${JSON.stringify(ok)}`)
    for (const f of ok.flatMap((r) => r.files)) if (!existsSync(f) || Bun.file(f).size < 5000) fails.push(`${f} is missing or too small`)
  }
  const want: Record<string, RegExp> = {
    missing: /step 1 \(click .*No such button.*\) failed: nothing visible matches/,
    empty: /shows no words/,
    blank: /the picture is blank/,
    crash: /tab crashed/,
    wrongpage: /app never came/,
    stopped: /browser stopped/,
    nochange: /step 1 \(change .*\) failed: the demo did not change it: No tasks row "NOPE-1"/,
    taken: /did not start on port \d+: its server stopped/,
  }
  for (const [n, re] of Object.entries(want)) {
    const r = by(n)
    if (!r.length) fails.push(`${n}: no result`)
    for (const x of r) {
      if (!x.error) fails.push(`${n}: passed, but must fail`)
      else if (!re.test(x.error)) fails.push(`${n}: failed for another reason: ${x.error}`)
      if (x.files.length) fails.push(`${n}: left a picture`)
    }
    for (const size of Object.keys(SIZES)) for (const t of THEMES) if (existsSync(join(out, `${n}-${size}-${t}.png`))) fails.push(`${n}: ${n}-${size}-${t}.png is on disk`)
  }
  for (const l of lines) console.log(`  ${l}`)
  if (fails.length) {
    console.error(`✗ shots self-check:\n  ${fails.join('\n  ')}`)
    process.exit(1)
  }
  console.log('✓ shots self-check: a good path gave its four pictures; a phone clicked Settings › General plainly; a missing element, a page with no words, a blank picture, a wrong page, a crashed tab, a stopped browser and a taken port each failed by name and left no picture; the path after the stop still got its own; a setting one path changed did not reach the next; a slow Loading was waited out, or taken when asked; a row changed while the page was open showed, and an unknown one failed its step; a picture was cut to a box, and a box past its edge refused; a bad jobs count was refused')
}

const arg = (k: string) => (process.argv.includes(k) ? process.argv[process.argv.indexOf(k) + 1] : undefined)
const csv = <T extends string>(k: string) => arg(k)?.split(',').map((x) => x.trim()).filter(Boolean) as T[] | undefined

async function main() {
  if (process.argv.includes('--self-check')) {
    const out = join(process.env.TMPDIR || '/tmp', `shots-self-check-${process.pid}`)
    try { await selfCheck(out) } finally { rmSync(out, { recursive: true, force: true }) }
    return
  }
  if (process.argv.includes('--crop')) {
    const i = process.argv.indexOf('--crop'), input = process.argv[i + 1], box = process.argv[i + 2], out = arg('--out')
    if (!input || !box || !out) {
      console.error('usage: bun web/demo/shots.ts --crop <picture.png|.jpg> <x,y,width,height> --out <file.png>   (the box in the picture\'s own pixels)')
      process.exit(2)
    }
    await cropFile(resolve(input), parseBox(box), resolve(out))
    const s = pngSize(new Uint8Array(await Bun.file(resolve(out)).arrayBuffer()))
    console.log(`✓ ${resolve(out)} (${s.width}×${s.height})`)
    return
  }
  const file = process.argv[2]
  const out = arg('--out')
  if (!file || file.startsWith('--') || !out) {
    console.error('usage: bun web/demo/shots.ts <list.json|list.ts> --out <dir> [--only a,b] [--jobs 3] [--sizes phone,desktop] [--themes light,dark] [--motion reduced] [--port N]\n       bun web/demo/shots.ts --self-check')
    process.exit(2)
  }
  if (!existsSync(join(new URL('../dist', import.meta.url).pathname, 'index.html'))) {
    console.error('no web/dist: run `bun run build` first')
    process.exit(2)
  }
  const raw = file.endsWith('.json') ? await Bun.file(resolve(file)).json() : (await import(resolve(file))).default
  let shots = parseList(raw, { sizes: csv<Size>('--sizes'), themes: csv<Theme>('--themes') })
  const only = csv<string>('--only')
  if (only) {
    const unknown = only.filter((n) => !shots.some((s) => s.name === n))
    if (unknown.length) throw new Error(`--only names no path called ${unknown.join(', ')}`)
    shots = shots.filter((s) => only.includes(s.name))
  }
  const motion = arg('--motion')
  if (motion && motion !== 'reduced' && motion !== 'normal') throw new Error('--motion is reduced or normal')
  const started = performance.now()
  const results = await takeShots(shots, { out: resolve(out), jobs: arg('--jobs') ? Number(arg('--jobs')) : undefined, motion: motion as Options['motion'], port: arg('--port') ? Number(arg('--port')) : undefined })
  const failed = results.filter((r) => r.error)
  const pictures = results.reduce((n, r) => n + r.files.length, 0)
  console.log(`${failed.length ? '✗' : '✓'} ${pictures} picture${pictures === 1 ? '' : 's'} in ${resolve(out)} (${((performance.now() - started) / 1000).toFixed(1)} s)${failed.length ? `; ${failed.length} failed:\n  ${failed.map((r) => r.error).join('\n  ')}` : ''}`)
  if (failed.length) process.exit(1)
}

if (import.meta.main) await main().catch((e) => { console.error(`✗ ${(e as Error).message ?? e}`); process.exit(1) })
