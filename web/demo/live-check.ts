// The app's one live region, in a real browser (docs/design.md, Touch, gestures and keys; UI 18): what changes on its
// own reaches a screen reader once. `bun run build`, `bun web/demo/serve.ts <port>`, then
// `bun web/demo/live-check.ts <port>`: it counts every line added to a live region while a send fails, a toast shows,
// the link to the demo goes and comes back, and the Tasks filter changes, and fails unless each is said exactly once
// and the page has only the one live region. fork #596: the line at the top while the link is gone (since when, no
// button, kept until a link gives its snapshot, which the route holds back a moment), last known statuses, a loss
// before the app is on screen, api/me refused alone, and a machine down (?case=down). Exits 1 on a failure.
import { chromium, type Page } from 'playwright-core'
import { chrome } from './tap-check.ts'

const port = Number(process.argv[2] || 7799)
const base = `http://127.0.0.1:${port}/`
let failures = 0
const check = (ok: boolean, what: string) => {
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${what}`)
  if (!ok) failures++
}
/** fork #596: the top line shows (or goes) within `ms`. A miss is a failure, and the check goes on after a longer wait,
 *  so a build without it (main, where the line came 3 s late) reaches every later step and says what else it misses */
async function lineIs(p: Page, shown: boolean, ms: number, what: string) {
  const state = shown ? 'visible' : 'detached'
  const ok = await p.waitForSelector('.tline', { state, timeout: ms }).then(() => true, () => false)
  check(ok, what)
  if (!ok) await p.waitForSelector('.tline', { state, timeout: 10_000 }).catch(() => {})
}

/** every line added to any live region (aria-live, role=status, role=alert, role=log) from now on */
async function listen(page: Page) {
  await page.evaluate(() => {
    const w = window as unknown as { heard: string[] }
    w.heard = []
    const live = (el: Element | null) => el?.closest('[aria-live]:not([aria-live="off"]),[role="status"],[role="alert"],[role="log"]')
    new MutationObserver((ms) => {
      for (const m of ms) {
        // a text changed in place inside a live region (an implicit one too, role=status) is spoken as well
        if (m.type === 'characterData' && live(m.target.parentElement) && m.target.textContent?.trim()) w.heard.push(m.target.textContent.trim())
        for (const n of m.addedNodes) {
          const el = n.nodeType === 1 ? (n as Element) : n.parentElement
          if (live(el) && n.textContent?.trim()) w.heard.push(n.textContent.trim())
        }
      }
    }).observe(document.body, { childList: true, subtree: true, characterData: true })
  })
}
const heard = (page: Page) => page.evaluate(() => (window as unknown as { heard: string[] }).heard)
const times = (list: string[], re: RegExp) => list.filter((t) => re.test(t)).length

const browser = await chromium.launch({ executablePath: chrome() })
const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } })
const page = await ctx.newPage()
// the link to the demo: kept until `drop` closes it, then refused while `down`. fork #596: while `hold`, a new link
// opens and passes everything but its snapshot, which waits until `release()` (changed by `edit`, as if the service's
// data moved on meanwhile)
let down = false
let hold = false
const held: { send(m: string): void; m: string }[] = []
const release = (edit = (m: string) => m) => ((hold = false), held.splice(0).forEach((h) => h.send(edit(h.m))))
// while `holdChat` names a chat, its own frames (its chat, its patches) wait too, until `releaseChat()`: the page is live,
// that chat still last known
let holdChat: string | null = null
const heldChat: { send(m: string): void; m: string }[] = []
const releaseChat = () => ((holdChat = null), heldChat.splice(0).forEach((h) => h.send(h.m)))
const keyOf = (m: string) => {
  if (!m.startsWith('{"type":"chat')) return null
  const x = JSON.parse(m) as { type: string; key?: string; chat?: { key?: string } }
  return x.type === 'chat' ? x.chat?.key : x.type === 'chatp' ? x.key : null
}
const socks: { close(): void }[] = []
await page.routeWebSocket(/api\/ws/, (ws) => {
  if (down) return void ws.close()
  const server = ws.connectToServer()
  server.onMessage((m) => {
    const whole = typeof m === 'string' && m.startsWith('{"type":"snapshot"')
    if (hold && whole) held.push({ send: (x) => ws.send(x), m })
    else if (holdChat && typeof m === 'string' && keyOf(m) === holdChat) heldChat.push({ send: (x) => ws.send(x), m })
    else ws.send(m)
  })
  socks.push({ close: () => (ws.close(), server.close()) })
})
// a send the service refuses (until `sendsGo`), and an action that fails (its toast)
let sendsGo = false
const sent: { chat?: string; text?: string; hold?: boolean }[] = []
await page.route(/api\/action/, async (r) => {
  const body = r.request().postDataJSON() as { type?: string; chat?: string; text?: string; hold?: boolean }
  if (body?.type === 'send') sent.push(body)
  if (body?.type === 'send' && !sendsGo) return r.fulfill({ status: 400, body: 'That chat is closed.' })
  return r.continue()
})
await page.route(/api\/inbox\/read/, (r) => r.abort())
await page.goto(`${base}?place=p:mac-mini:shop`)
await page.waitForSelector('.cbox textarea, .cbox [contenteditable]')
await page.waitForTimeout(800)

check((await page.locator('[aria-live]:not([aria-live="off"])').count()) === 1, 'one live region on the page')
check((await page.locator('.toasts[aria-live], .toasts [role="alert"]').count()) === 0, 'the toasts are not a live region of their own')
await listen(page)

// a failed send: said once, and not again as the page goes on
const box = page.locator('.cbox textarea, .cbox [contenteditable]').first()
await box.click()
await box.fill('Is the checkout button done?')
await page.keyboard.press('Enter')
await page.waitForTimeout(2500)
let h = await heard(page)
check(times(h, /^Your message is not yet confirmed/) === 1, `a failed send is said once (${JSON.stringify(h)})`)
check(await page.getByText('Not yet confirmed').first().isVisible(), 'its bubble shows Not yet confirmed (dmalis/shepherdr#598: a refused send may have gone in)')

// a `!` command that isn't sent: said once too (its row is not a live region of its own)
await box.click()
await box.fill('!ls')
await page.keyboard.press('Enter')
await page.waitForTimeout(2500)
h = await heard(page)
check(times(h, /^Your message is not yet confirmed/) === 2 && !h.some((t) => /^Not yet confirmed/.test(t)), `a command not sent is said once (${JSON.stringify(h)})`)

// a toast: said once (the bell's Mark all read, refused)
await page.getByRole('button', { name: /^Alerts/ }).first().click()
await page.getByRole('button', { name: 'Mark all read' }).click()
await page.waitForTimeout(800)
h = await heard(page)
check(times(h, /^Couldn't mark them read/) === 1, `a toast is said once (${JSON.stringify(h.slice(-2))})`)
await page.keyboard.press('Escape')

// fork #596: the link goes: at once the line says since when, with no button, and what shows is last known
down = true
socks.forEach((s) => s.close())
await lineIs(page, true, 3000, 'cut off: the line shows at once')
const line = (await page.locator('.tline').innerText()).replace(/\s+/g, ' ')
check(/^Can't reach Shepherdr since \S.*$/.test(line), `the line says since when Shepherdr can't be reached (${line})`)
check((await page.locator('.tline button').count()) === 0, 'the line has no button: it tries again by itself')
check(/ · Showing last known$/.test(line), `at desktop width it ends "· Showing last known": everything under it is last known (${line})`)
// on a phone it shortens to "· Last known", never dropped, on one line
for (const width of [390, 360, 320]) {
  await page.setViewportSize({ width, height: 800 })
  await page.waitForTimeout(100)
  const small = (await page.locator('.tline:not(.tl-in)').innerText()).replace(/\s+/g, ' ').trim()
  const rows = await page.locator('.tline:not(.tl-in)').evaluate((el) => Math.round((el.getBoundingClientRect().height - 8) / 18))
  const over = await page.locator('.tline:not(.tl-in)').evaluate((el) => el.scrollWidth > el.clientWidth)
  const lead = width < 375 ? /^Disconnected since / : /^Can't reach Shepherdr since /
  check(lead.test(small) && / · Last known$/.test(small) && rows === 1 && !over, `${width}px: the line ends "· Last known" on one line (${small}; ${rows} rows)`)
  // the Spaces drawer covers the page's line: its counts keep the word over them, in the drawer, seen (nothing on top)
  await page.getByRole('button', { name: 'Spaces', exact: true }).click()
  const inDrawer = page.locator('nav.drawer > .tline.tl-in')
  await inDrawer.waitFor({ timeout: 3000 }).catch(() => {})
  await page.waitForTimeout(600)
  const said = (await inDrawer.innerText().catch(() => '')).replace(/\s+/g, ' ').trim()
  const seen = await inDrawer.evaluate((el) => {
    const r = el.getBoundingClientRect()
    const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
    return { rows: Math.round((r.height - 8) / 18), over: el.scrollWidth > el.clientWidth, onTop: !!top && el.contains(top) }
  }).catch(() => ({ rows: 0, over: true, onTop: false }))
  const counts = await page.locator('nav.drawer .cnt').count()
  check(/^Disconnected since \S.* · Last known$/.test(said) && seen.rows >= 1 && seen.rows <= (width < 375 ? 2 : 1) && !seen.over && seen.onTop && counts > 0, `${width}px, Spaces open: its counts sit under its own "Last known" line, seen (${said}; ${JSON.stringify(seen)}; ${counts} counts)`)
  await page.keyboard.press('Escape')
  await page.locator('nav.drawer').waitFor({ state: 'detached', timeout: 3000 }).catch(() => page.locator('.scrim').first().click({ position: { x: width - 10, y: 400 } }))
}
await page.setViewportSize({ width: 1280, height: 800 })
await page.waitForTimeout(100)
// a few failed tries later, still the same line, and said only once
await page.waitForTimeout(3000)
check((await page.locator('.tline').innerText()).replace(/\s+/g, ' ') === line, 'the line stays the same through its tries')
// the link opens again, but its snapshot waits: open is not live
hold = true
down = false
await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
await page.waitForTimeout(2500)
check(socks.length >= 2 && (await page.locator('.tline').count()) === 1, 'a link open with no snapshot yet keeps the line')
// its snapshot: the line goes, at once
release()
await lineIs(page, false, 3000, 'its snapshot: the line goes at once')
await page.waitForTimeout(500)
h = await heard(page)
check(times(h, /^Can't reach Shepherdr\./) === 1, `going offline is said once (${JSON.stringify(h.slice(-3))})`)
check(times(h, /^Shepherdr is back\./) === 1, 'coming back is said once')
check(times(h, /^Your message is not yet confirmed/) === 2, 'the failed sends are not said again')

// what shows while it can't be reached reads as last known, with motion on: the Tasks list's marks and lines, the red
// count gone quiet, nothing turning; and it stays so while a new link is open but its snapshot hasn't come
await page.emulateMedia({ reducedMotion: 'no-preference' })
await page.goto(`${base}?place=p:mac-mini:~&pane=tasks`)
await page.waitForSelector('.row.tk')
check((await page.locator('.i.turn').count()) > 0, 'live, with motion on, a working ring turns (so its stopping below counts)')
// a schedule's History dialog, left open through it all (Scheduled › Look for stuck work › View history)
await page.getByRole('tab', { name: 'Scheduled' }).click()
await page.getByRole('button', { name: 'More for Look for stuck work' }).click()
await page.getByRole('menuitem', { name: 'View history' }).click()
await page.waitForSelector('dialog h2, [role=dialog] h2')
const dlg = page.locator('dialog, [role=dialog]').last()
check((await dlg.getByText('Earlier runs', { exact: true }).count()) === 1, 'a schedule\'s history is open, live')
down = true
socks.forEach((s) => s.close())
await lineIs(page, true, 3000, 'cut off: the line shows at once')
check((await dlg.getByText('Last known · earlier runs').count()) === 1, 'the open history says its runs are last known')
await page.keyboard.press('Escape')
await page.getByRole('tab', { name: 'Now' }).click()
await page.waitForSelector('.row.tk')
/** the Tasks list reads as last known: what it says to the eye and to a screen reader, and nothing moves */
async function lastKnownTasks(when: string) {
  check((await page.locator('.tring.past').count()) > 0 && (await page.locator('.tring:not(.past)').count()) === 0, `${when}: every task mark is last known`)
  const labels = await page.locator('.tring').evaluateAll((els) => els.map((e) => e.getAttribute('aria-label') ?? ''))
  check(labels.length > 0 && labels.every((l) => l.startsWith('Last known: ')), `${when}: every mark is said as Last known`)
  check((await page.locator('.row.tk .l2', { hasText: /^Last known · / }).count()) > 0, `${when}: task rows say Last known`)
  check((await page.locator('.cnt.needs').count()) === 0, `${when}: no red count`)
  check((await page.locator('.vrow .past-sr', { hasText: 'last known' }).count()) === 1, `${when}: the Needs you count is said as last known`)
  const grp = (await page.locator('button.grp', { hasText: 'Needs you' }).first().innerText().catch(() => '')).replace(/\s+/g, ' ').trim()
  check(/^Needs you · \d+ · Last known$/.test(grp), `${when}: the Needs you group says Last known in words (${grp})`)
  check((await page.locator('.i.turn, .wdots, .tl').count()) === 0, `${when}: nothing turns or bounces, no time left`)
}
await lastKnownTasks('cut off')
// a new link opens; its snapshot is held: still last known, all of it
hold = true
down = false
await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
for (let i = 0; i < 40 && !held.length; i++) await page.waitForTimeout(100)
check(held.length > 0, 'the new link\'s snapshot is held')
await lastKnownTasks('open, its snapshot held')
// the snapshot comes, with data that moved on meanwhile: shown at once, live
release((m) => m.replaceAll('Faster product search', 'Faster product search, renamed'))
await lineIs(page, false, 3000, 'its snapshot: the line goes at once')
check((await page.locator('.tring.past').count()) === 0 && (await page.locator('.cnt.needs').count()) > 0, 'back: the marks and the red count are live again')
check((await page.getByText('Faster product search, renamed').count()) > 0, 'back: what changed meanwhile shows')
check((await page.locator('.i.turn').count()) > 0, 'back: a working ring turns again')

// a History dialog open through a loss follows its schedule by id once the link is back: renamed, then gone
/** cut the link, open a new one with its snapshot held, then let it through changed by `edit` */
async function cutAndBack(edit: (m: string) => string) {
  down = true
  socks.forEach((s) => s.close())
  await lineIs(page, true, 3000, 'cut off again: the line shows at once')
  hold = true
  down = false
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  for (let i = 0; i < 40 && !held.length; i++) await page.waitForTimeout(100)
  release(edit)
  await lineIs(page, false, 3000, 'its snapshot again: the line goes at once')
}
await page.getByRole('tab', { name: 'Scheduled' }).click()
await page.getByRole('button', { name: 'More for Look for stuck work' }).click()
await page.getByRole('menuitem', { name: 'View history' }).click()
const hist = page.locator('dialog, [role=dialog]').last()
await hist.locator('h2').waitFor()
const runsLive = await hist.locator('.row').count()
await cutAndBack((m) => m.replaceAll('Look for stuck work', 'Look for stuck work, renamed'))
check((await hist.locator('h2').innerText()) === 'Look for stuck work, renamed' && (await hist.getByText('Earlier runs', { exact: true }).count()) === 1 && (await hist.locator('.row').count()) === runsLive, 'the open history follows its schedule: renamed, live, its runs')
await cutAndBack((m) => m.replaceAll('"SHOP-S3"', '"SHOP-S3-gone"'))
check((await hist.getByText('This schedule is gone, so it has no runs to show.').count()) === 1, 'the open history says its schedule is gone')
await page.keyboard.press('Escape')

// a chat whose own frame hasn't come yet, the page live again: its question is history, and the box still sends
await page.goto(`${base}?place=p:mac-mini:shop`)
const composer = page.locator('.cbox textarea').first()
await composer.waitFor()
await page.waitForSelector('[data-ask]')
holdChat = 'p:mac-mini:shop'
await cutAndBack((m) => m)
check((await page.locator('.tline').count()) === 0 && (await page.locator('.card.past').count()) > 0 && (await page.locator('[data-ask]').count()) === 0, 'live again, its chat not yet: its question is history, nothing to answer')
check(heldChat.length > 0, 'its chat\'s own frame is held')
sendsGo = true
const before = sent.length
await composer.fill('Still there?')
await composer.press('Enter')
for (let i = 0; i < 30 && sent.length === before; i++) await page.waitForTimeout(100)
const out = sent.slice(before)
check(out.length === 1 && out[0]!.chat === 'p:mac-mini:shop' && out[0]!.text === 'Still there?', `a message sent from the box goes as ever (${JSON.stringify(out)})`)
await page.waitForTimeout(500)
check((await page.getByText('Still there?', { exact: true }).count()) === 1, 'its bubble shows in the chat')
releaseChat()
await page.waitForSelector('[data-ask]', { timeout: 3000 }).catch(() => {})
check((await page.locator('.card.past').count()) === 0 && (await page.locator('[data-ask]').count()) > 0, 'its own chat comes: the question can be answered again')

// a working chat whose own frame hasn't come yet: Ctrl+Enter still waits for its turn to end (hold), as its cached
// working sign says, and the frame then comes as ever
await page.goto(`${base}?place=p:mac-mini:blog`)
const working = page.locator('.cbox textarea').first()
await working.waitFor()
await page.waitForSelector('.wdots, .wsign, [data-working]', { timeout: 3000 }).catch(() => {})
holdChat = 'p:mac-mini:blog'
await cutAndBack((m) => m)
check((await page.locator('.tline').count()) === 0 && heldChat.length > 0, 'live again, the working chat\'s own frame held')
const sentBefore = sent.length
await working.fill('After this, check the RSS feed too')
await working.press('Control+Enter')
for (let i = 0; i < 30 && sent.length === sentBefore; i++) await page.waitForTimeout(100)
const queued = sent.slice(sentBefore)
check(queued.length === 1 && queued[0]!.chat === 'p:mac-mini:blog' && queued[0]!.hold === true, `Ctrl+Enter in a working chat still last known sends it to wait for the turn (${JSON.stringify(queued)})`)
releaseChat()
sendsGo = false

// a task in a folder with no Git (research): its row and its open page say Last known
await page.goto(`${base}?task=NOTES-4`)
const head = page.locator('.hst').first()
await head.waitFor()
const liveHead = await head.innerText()
await cutAndBack((m) => m)
down = true
socks.forEach((s) => s.close())
await lineIs(page, true, 3000, 'cut off: the line shows at once')
const pastHead = await head.innerText()
check(pastHead.startsWith('Last known · ') && !/min left|about \d+ min/.test(pastHead), `a folder task's open page says Last known (${liveHead} → ${pastHead})`)
down = false
await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
await lineIs(page, false, 10_000, 'back: the line goes')
check((await head.innerText()) === liveHead, 'back: its page says what it does, live')

// the Tasks filter's new count
await page.goto(`${base}?place=p:mac-mini:~&pane=tasks`)
await page.waitForTimeout(1200)
await listen(page)
await page.getByRole('button', { name: /^Filter/ }).first().click()
await page.getByRole('checkbox').first().click()
await page.waitForTimeout(600)
h = await heard(page)
check(h.length === 1 && /tasks? shown$|^No tasks match$/.test(h[0]!), `a filter's new count is said once (${JSON.stringify(h)})`)

// a first load whose /api/me never answers and whose link is refused: never a blank page, and one link at a time
const cold = await ctx.newPage()
let opened = 0
let open = 0
let most = 0
await cold.route(/api\/me/, () => {})
await cold.routeWebSocket(/api\/ws/, (ws) => {
  opened++
  most = Math.max(most, ++open)
  ws.onClose(() => open--)
  ws.close()
})
// fork #596: what is said before the app is on screen is heard once it is (the live region comes with the app)
await cold.addInitScript(() => {
  const w = window as unknown as { heard: string[] }
  w.heard = []
  new MutationObserver((ms) => {
    for (const m of ms)
      for (const n of m.addedNodes) {
        const el = n.nodeType === 1 ? (n as Element) : n.parentElement
        if (el?.closest('[aria-live]:not([aria-live="off"])') && n.textContent?.trim()) w.heard.push(n.textContent.trim())
      }
  }).observe(document, { childList: true, subtree: true })
})
await cold.goto(`${base}?place=p:mac-mini:shop`)
await cold.waitForTimeout(1500)
cold.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))).catch(() => {})
await cold.getByText("Can't reach Shepherdr").first().waitFor({ timeout: 15_000 }).then(() => check(true, 'a first load that hangs says it can\'t reach Shepherdr'), () => check(false, 'a first load that hangs says it can\'t reach Shepherdr'))
await cold.waitForTimeout(1000)
const coldLine = (await cold.locator('.tline').innerText().catch(() => '')).replace(/\s+/g, ' ')
check(/^Can't reach Shepherdr since /.test(coldLine) && (await cold.getByText('Loading…').count()) === 1, `a first load: the line over Loading… (${coldLine})`)
check(times(await heard(cold), /^Can't reach Shepherdr\./) === 1, 'a loss before the app is on screen is said once it is')
// fork #163: the link opens with the page, not after api/me gives up (3 s), so the backoff's first tries (at once, half
// a second, a second) come before it says so; the pace after them is the same
check(opened <= 8, `its tries to link stay few (${opened})`)
check(most === 1, `one link at a time (${most} at once)`)

// fork #596: api/me refused while the link is well: no line
const meDown = await ctx.newPage()
await meDown.route(/api\/me/, (r) => r.fulfill({ status: 503, body: 'no' }))
await meDown.goto(`${base}?place=p:mac-mini:shop`)
await meDown.waitForSelector('.cbox textarea, .cbox [contenteditable]')
await meDown.waitForTimeout(1500)
check((await meDown.locator('.tline').count()) === 0, 'an api/me refusal alone shows no line')

// a machine the service can't reach is its own warning, never the page's line (?case=down)
const machineDown = await ctx.newPage()
await machineDown.goto(`${base}?case=down`)
await machineDown.waitForTimeout(1500)
check((await machineDown.locator('.tline').count()) === 0 && (await machineDown.getByText(/Can't reach (?!Shepherdr)/).count()) > 0, 'a machine down shows its own warning, with no page line')
// its page loses Shepherdr too, then gets it back: the line comes and goes, the machine's own warning stays throughout
const downSocks: { close(): void }[] = []
let downCut = false
await machineDown.routeWebSocket(/api\/ws/, (ws) => {
  if (downCut) return void ws.close()
  const server = ws.connectToServer()
  downSocks.push({ close: () => (ws.close(), server.close()) })
})
await machineDown.reload()
await machineDown.waitForTimeout(1500)
downCut = true
downSocks.forEach((s) => s.close())
await lineIs(machineDown, true, 3000, 'a machine down, then the page cut off: the line shows at once')
check((await machineDown.getByText(/Can't reach vm/).count()) > 0, 'cut off: the page line and the machine\'s warning, both')
downCut = false
await machineDown.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
await lineIs(machineDown, false, 10_000, 'a machine down, the page back: the line goes')
check((await machineDown.getByText(/Can't reach vm/).count()) > 0, 'back: the page line goes, the machine\'s warning stays')

await browser.close()
console.log(failures ? `${failures} failed` : 'all passed')
process.exit(failures ? 1 : 0)
