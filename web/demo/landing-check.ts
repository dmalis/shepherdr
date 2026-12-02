// Landing check (#883, VISION promise 6), in a real browser on the built demo, the way the developer answers: with
// #shop's Shepherdr stopped, SHOP-21's landing decision opened from #shop's question tray and answered there.
//   - ?case=landing (its typed ask) and ?case=landingup (handed up before Shepherdr stopped): a click on Merge sends
//     one request, task-land on SHOP-21's wait with --land merge (the handed-up one with the tasks its hand-up holds),
//     and never a message to the stopped Shepherdr's chat (`send`, `handup-answer`);
//   - One targeted fix opens a box for the fix; Escape closes only that box (the row stays open) and puts focus back
//     on the One targeted fix of this row, never on the page's other copy of that choice.
// Phone and desktop. Every answer the page sends (ANSWERS) is kept here and answered yes, never reaching the demo, so
// the page stays as it was; its other requests (analytics, the catalog) go on as usual.
//
//   bun run build && bun web/demo/landing-check.ts
import { chromium, type Browser } from 'playwright-core'
import { chrome } from './tap-check.ts'

async function startDemo() {
  const probe = Bun.serve({ hostname: '127.0.0.1', port: 0, fetch: () => new Response() })
  const port = probe.port
  probe.stop(true)
  const server = Bun.spawn(['bun', new URL('./serve.ts', import.meta.url).pathname, String(port)], { stdout: 'ignore', stderr: 'inherit' })
  const url = `http://127.0.0.1:${port}/`
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(url)).ok) return { server, url } } catch { /* still starting */ }
    await Bun.sleep(50)
  }
  server.kill()
  throw new Error('The built demo did not start')
}

/** what a pick on a card can send: the direct answer, and the ways to Shepherdr's chat or another wait */
const ANSWERS = new Set(['task-land', 'send', 'handup-answer', 'answer', 'task-decide', 'task-handup-settled'])
/** SHOP-21's landing decision (web/demo/data.ts LANDING_TYPED) */
const WAIT = 'w-shop21l'
const CASES = [
  { kase: 'landing', row: /^Thumbnails on the product list: review/, up: undefined },
  { kase: 'landingup', row: /^Thumbnails on the product list: land it/, up: ['SHOP-21'] },
]

async function check(browser: Browser, url: string, kase: (typeof CASES)[number], phone: boolean): Promise<string[]> {
  const bad: string[] = []
  const ctx = await browser.newContext(phone ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } : { viewport: { width: 1280, height: 800 } })
  const page = await ctx.newPage()
  const sent: Record<string, unknown>[] = []
  await page.route(/api\/action/, async (r) => {
    const body = r.request().postDataJSON() as Record<string, unknown>
    if (!ANSWERS.has(String(body?.type))) return r.continue()
    sent.push(body)
    return r.fulfill({ contentType: 'application/json', body: '{"ok":true}' })
  })
  await page.goto(`${url}?case=${kase.kase}&place=p%3Amac-mini%3Ashop`)
  const tray = page.locator('.qtray')
  await tray.getByText(kase.row).first().click()
  const row = tray.locator('li.on')
  await row.getByText('Your pick goes straight to Thumbnails on the product list.').waitFor({ timeout: 5000 })

  // One targeted fix: a box for the fix; Escape closes only the box, focus back on this row's own choice
  await row.getByRole('button', { name: 'One targeted fix' }).click()
  const box = row.getByRole('textbox', { name: /One targeted fix/ })
  await box.waitFor()
  await box.press('Escape')
  await page.waitForTimeout(100)
  if (await box.count()) bad.push('Escape left the box open')
  if (!(await row.count())) bad.push('Escape folded the tray row')
  const focused = await page.evaluate(() => {
    const a = document.activeElement as HTMLElement | null
    return { text: a?.textContent ?? '', inRow: !!a?.closest('.qtray li.on') }
  })
  if (focused.text !== 'One targeted fix' || !focused.inRow) bad.push(`after Escape, focus is on "${focused.text}"${focused.inRow ? '' : ' outside the row'}`)

  // Merge: one task-land on SHOP-21's wait, nothing to the stopped Shepherdr
  if (sent.length) bad.push(`sent before Merge: ${JSON.stringify(sent)}`)
  await row.getByRole('button', { name: 'Merge', exact: true }).click()
  for (let i = 0; i < 40 && !sent.length; i++) await page.waitForTimeout(50)
  const want = { type: 'task-land', chat: 'SHOP-21/worker', wait: WAIT, how: 'merge', ...(kase.up ? { up: kase.up } : {}) }
  if (JSON.stringify(sent) !== JSON.stringify([want])) bad.push(`Merge sent ${JSON.stringify(sent)}, not ${JSON.stringify([want])}`)
  if (sent.some((b) => b.type === 'send' || b.type === 'handup-answer')) bad.push('a pick went to the stopped Shepherdr')
  await ctx.close()
  return bad
}

const { server, url } = await startDemo()
const browser = await chromium.launch({ executablePath: chrome() })
let failures = 0
try {
  for (const kase of CASES) {
    for (const phone of [true, false]) {
      const name = `?case=${kase.kase}, ${phone ? 'phone 390' : 'desktop 1280'}`
      const bad = await check(browser, url, kase, phone).catch((e) => [String(e).split('\n')[0]])
      console.log(`${bad.length ? 'FAIL' : 'ok  '} ${name}${bad.length ? `: ${bad.join('; ')}` : ''}`)
      failures += bad.length
    }
  }
} finally {
  await browser.close()
  server.kill()
}
process.exit(failures ? 1 : 0)
