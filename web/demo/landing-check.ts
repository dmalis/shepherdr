// Landing check (#883, VISION promise 6), in a real browser on the built demo, the way the developer answers: with
// #shop's Shepherdr stopped, SHOP-21's landing decision opened from #shop's question tray and answered there.
//   - ?case=landing (its typed ask) and ?case=landingup (handed up before Shepherdr stopped): a click on Merge sends
//     one request, task-land on SHOP-21's wait with --land merge, never a list of the tasks its hand-up holds (the
//     service takes it back by that question's own records: a list read off Needs you can leave a task out), and
//     never a message to the stopped Shepherdr's chat (`send`, `handup-answer`);
//   - One targeted fix opens a box for the fix; Escape closes only that box (the row stays open) and puts focus back
//     on the One targeted fix of this row, never on the page's other copy of that choice.
//   - #883's follow-up, ?case=landingup: Merge is saved but its question isn't taken back (a busy task list): the
//     service's next read (the demo's /demo/change: the typed ask answered, Merge saved, the hand-up still up) keeps the
//     row with Merge marked, its error and Retry, never the hand-up's generic answers ("Answer in chat"); Retry sends
//     Merge again with no words (`again`), and nothing else; once the service's read has it taken back, the row is gone.
//   - #883's follow-up, ?case=landinggroup: SHOP-15 waits at its own prompt (its wait paused under it) while its record
//     holds the same question, and its list is busy on the take-back: the row keeps Merge and Retry (shepherdr-task
//     takes the lead back last); once the read has it taken back on both, the row is gone, SHOP-15's prompt still
//     there; once that prompt is answered the row stays gone.
//   - #883's follow-up, both cases: a stale Merge after Hold was saved elsewhere is refused with what was saved (the
//     words shepherdr-task's answer gives), said on the row, never a success; with the hand-up the next read then
//     shows Hold saved.
// Phone and desktop. Every answer the page sends (ANSWERS) is kept here and answered as the service would (yes, unless
// a step says otherwise), never reaching the demo; its other requests (analytics, the catalog) go on as usual. A step
// that changes the demo's data runs on a demo of its own.
//
//   bun run build && bun web/demo/landing-check.ts
import { chromium, type Browser, type Page } from 'playwright-core'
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
  { kase: 'landing', row: /^Thumbnails on the product list: review/, up: false },
  { kase: 'landingup', row: /^Thumbnails on the product list: land it/, up: true },
]
const MERGE = { type: 'task-land', chat: 'SHOP-21/worker', wait: WAIT, how: 'merge' }
/** what the service says when the answer was saved and taking its question back wasn't (service/actions.ts task-land,
 *  with shepherdr-task's busy words) */
const BUSY = 'Answered, but its question is still up: Not saved: busy, try again. SHOP-21\'s task list is busy right now, so SHOP-21 wasn\'t taken back. Try again in a moment.'
/** shepherdr-task's refusal of a different pick on a wait answered already (landing.answered_again) */
const STALE = 'That wait on “Thumbnails on the product list” is answered already with “Put it on hold”, so “Merge” wasn’t saved. Nothing was sent again.'

type Reply = (body: Record<string, unknown>) => Record<string, unknown>
/** a page of #shop on `kase`, phone or desktop, its tray's SHOP-21 row open; every answer it sends kept in `sent` and
 *  answered by `reply` (the service's yes unless set) */
async function opened(browser: Browser, url: string, kase: (typeof CASES)[number], phone: boolean) {
  const ctx = await browser.newContext(phone ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } : { viewport: { width: 1280, height: 800 } })
  const page = await ctx.newPage()
  const sent: Record<string, unknown>[] = []
  const at = { reply: (() => ({ ok: true })) as Reply }
  await page.route(/api\/action/, async (r) => {
    const body = r.request().postDataJSON() as Record<string, unknown>
    if (!ANSWERS.has(String(body?.type))) return r.continue()
    sent.push(body)
    return r.fulfill({ contentType: 'application/json', body: JSON.stringify(at.reply(body)) })
  })
  await page.goto(`${url}?case=${kase.kase}&place=p%3Amac-mini%3Ashop`)
  const tray = page.locator('.qtray')
  await tray.getByText(kase.row).first().click()
  const row = tray.locator('li.on')
  await row.getByText('Your pick goes straight to Thumbnails on the product list.').waitFor({ timeout: 5000 })
  return { ctx, page, row, sent, at }
}

/** waits for the page to have sent n answers */
const sentN = async (page: Page, sent: unknown[], n: number) => { for (let i = 0; i < 40 && sent.length < n; i++) await page.waitForTimeout(50) }
/** the demo's next read, as the service's would be after an answer: a task's row changed (SHOP-21's unless named) */
const reread = (url: string, set: Record<string, unknown>, task = 'SHOP-21') => fetch(`${url}demo/change`, { method: 'POST', body: JSON.stringify({ tasks: task, set }) })
/** a wait on WAIT's question, its hand-up taken back or not (SHOP-21's own, or a sibling's paused under its prompt) */
const held = (id: string, settled: boolean, paused = false) => ({ id, gen: 1, kind: 'reply', first: Date.now() - 600_000, deadline: Date.now() - 60_000,
  ...(paused ? { outcome: { how: 'person', at: Date.now() - 60_000 } } : {}),
  up: { at: Date.now() - 240_000, what: 'Thumbnails on the product list: land it as is, with a follow-up, or after one fix?', lead: WAIT, ...(settled ? { settled: Date.now() } : {}) } })
/** the row is gone from the tray */
const gone = async (page: Page, kase: (typeof CASES)[number]) => {
  for (let i = 0; i < 60 && (await page.locator('.qtray').getByText(kase.row).count()); i++) await page.waitForTimeout(50)
  return !(await page.locator('.qtray').getByText(kase.row).count())
}

async function check(browser: Browser, url: string, kase: (typeof CASES)[number], phone: boolean): Promise<string[]> {
  const bad: string[] = []
  const { ctx, page, row, sent } = await opened(browser, url, kase, phone)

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
  await sentN(page, sent, 1)
  if (JSON.stringify(sent) !== JSON.stringify([MERGE])) bad.push(`Merge sent ${JSON.stringify(sent)}, not ${JSON.stringify([MERGE])}`)
  if (sent.some((b) => b.type === 'send' || b.type === 'handup-answer')) bad.push('a pick went to the stopped Shepherdr')
  await ctx.close()
  return bad
}

/** #883's follow-up: Merge saved, its question not taken back: the row keeps Merge and its Retry */
async function recover(browser: Browser, url: string, kase: (typeof CASES)[number], phone: boolean): Promise<string[]> {
  const bad: string[] = []
  const { ctx, page, row, sent, at } = await opened(browser, url, kase, phone)
  at.reply = () => ({ ok: false, error: BUSY })
  await row.getByRole('button', { name: 'Merge', exact: true }).click()
  await row.getByText(BUSY).waitFor({ timeout: 5000 })
  // the next read: its typed ask answered, Merge saved on its wait, its hand-up still up
  await reread(url, { typedAsk: null, landed: { wait: WAIT, how: 'merge' } })
  await row.getByText('“Merge” is saved, but its question wasn’t taken back.').waitFor({ timeout: 5000 })
  const marked = await row.locator('button.chip[aria-pressed="true"]').allTextContents()
  if (JSON.stringify(marked) !== '["Merge"]') bad.push(`marked ${JSON.stringify(marked)}, not Merge`)
  if (!(await row.getByText(BUSY).count())) bad.push('the error that brought it here is gone')
  for (const no of ['Answer in chat', 'Fix the comment first', 'One targeted fix'])
    if (await row.getByRole('button', { name: no, exact: true }).count()) bad.push(`it offers “${no}” again`)
  at.reply = () => ({ ok: true })
  await row.getByRole('button', { name: 'Retry', exact: true }).click()
  await sentN(page, sent, 2)
  const want = [MERGE, { ...MERGE, again: true }]
  if (JSON.stringify(sent) !== JSON.stringify(want)) bad.push(`it sent ${JSON.stringify(sent)}, not ${JSON.stringify(want)}`)
  // the read after the Retry: its question taken back
  await reread(url, { wait: held(WAIT, true) })
  if (!(await gone(page, kase))) bad.push('the row stayed after its question was taken back')
  await ctx.close()
  return bad
}

/** #883's follow-up, ?case=landinggroup: SHOP-15, at its own prompt, holds the question too. Its list is busy on the
 *  take-back (shepherdr-task takes back every other holder first and its lead last, so SHOP-21's stays up): the row keeps
 *  the saved pick and Retry; Retry takes it back; SHOP-15's prompt stays, and once answered the row doesn't come back */
async function group(browser: Browser, url: string, kase: (typeof CASES)[number], phone: boolean): Promise<string[]> {
  const bad: string[] = []
  const { ctx, page, row, sent, at } = await opened(browser, url, kase, phone)
  const prompt = page.locator('.banner', { hasText: 'Bigger checkout button on phones' })
  if (!(await prompt.count())) bad.push("SHOP-15's prompt isn't shown")
  at.reply = () => ({ ok: false, error: BUSY })
  await row.getByRole('button', { name: 'Merge', exact: true }).click()
  await row.getByText(BUSY).waitFor({ timeout: 5000 })
  // the next read: answered, Merge saved, its hand-up still up on SHOP-21 (the lead, last)
  await reread(url, { typedAsk: null, landed: { wait: WAIT, how: 'merge' } })
  await row.getByText('“Merge” is saved, but its question wasn’t taken back.').waitFor({ timeout: 5000 })
  at.reply = () => ({ ok: true })
  await row.getByRole('button', { name: 'Retry', exact: true }).click()
  await sentN(page, sent, 2)
  const want = [MERGE, { ...MERGE, again: true }]
  if (JSON.stringify(sent) !== JSON.stringify(want)) bad.push(`it sent ${JSON.stringify(sent)}, not ${JSON.stringify(want)}`)
  // the read after the Retry: taken back on SHOP-15 (still at its prompt) and on SHOP-21
  await reread(url, { wait: held('w-shop15p', true, true) }, 'SHOP-15')
  await reread(url, { wait: held(WAIT, true) })
  if (!(await gone(page, kase))) bad.push('the row stayed after its question was taken back')
  if (!(await prompt.count())) bad.push("SHOP-15's prompt went with it")
  // SHOP-15's prompt answered: it works again, its wait back with its hand-up taken back: the row stays gone
  await reread(url, { status: 'work', state: 'work', blocked: null, wait: held('w-shop15p', true) }, 'SHOP-15')
  await fetch(`${url}demo/change`, { method: 'POST', body: JSON.stringify({ needs: 'p-shop15', remove: true }) })
  for (let i = 0; i < 40 && (await prompt.count()); i++) await page.waitForTimeout(50)
  if (await prompt.count()) bad.push("SHOP-15's prompt didn't clear")
  if (!(await gone(page, kase))) bad.push('the row came back once SHOP-15 was off its prompt')
  await ctx.close()
  return bad
}

/** #883's follow-up: a stale Merge after Hold was saved: refused, with what was saved, on the row */
async function stale(browser: Browser, url: string, kase: (typeof CASES)[number], phone: boolean): Promise<string[]> {
  const bad: string[] = []
  const { ctx, page, row, sent, at } = await opened(browser, url, kase, phone)
  at.reply = () => ({ ok: false, error: STALE })
  await row.getByRole('button', { name: 'Merge', exact: true }).click()
  await row.getByText(STALE).waitFor({ timeout: 5000 })
  await sentN(page, sent, 1)
  if (JSON.stringify(sent) !== JSON.stringify([MERGE])) bad.push(`it sent ${JSON.stringify(sent)}`)
  if (await row.locator('button.chip[aria-pressed="true"]').count()) bad.push('Merge shows as picked')
  if (kase.up) {
    // the next read: Hold saved on its wait, the hand-up still up: the row shows Hold, never Merge
    await reread(url, { typedAsk: null, landed: { wait: WAIT, how: 'hold' } })
    await row.getByText('“Put it on hold” is saved, but its question wasn’t taken back.').waitFor({ timeout: 5000 })
    if (await row.getByRole('button', { name: 'Merge', exact: true }).count()) bad.push('Merge is still offered')
  }
  await ctx.close()
  return bad
}

const browser = await chromium.launch({ executablePath: chrome() })
let failures = 0
const STEPS = [
  { name: 'Merge and Escape', run: check, cases: CASES },
  { name: 'answered, not taken back: Retry', run: recover, cases: CASES.filter((k) => k.up) },
  { name: 'a sibling at its own prompt holds it too, its list busy', run: group, cases: [{ kase: 'landinggroup', row: CASES[1].row, up: true }] },
  { name: 'a stale Merge after Hold', run: stale, cases: CASES },
]
try {
  for (const step of STEPS) {
    for (const kase of step.cases) {
      for (const phone of [true, false]) {
        const name = `${step.name}, ?case=${kase.kase}, ${phone ? 'phone 390' : 'desktop 1280'}`
        // its own demo: a step that changes the data never reaches another
        const { server, url } = await startDemo()
        const bad = await step.run(browser, url, kase, phone).catch((e) => [String(e).split('\n')[0]]).finally(() => server.kill())
        console.log(`${bad.length ? 'FAIL' : 'ok  '} ${name}${bad.length ? `: ${bad.join('; ')}` : ''}`)
        failures += bad.length
      }
    }
  }
} finally {
  await browser.close()
}
process.exit(failures ? 1 : 0)
