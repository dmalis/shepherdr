// dmalis/shepherdr#598 in a real browser, through the message box: a send whose answer is lost after Shepherdr took
// it shows "Not yet confirmed" under its bubble, with Remove and no Send again, through the chat giving it back by its
// id, the network dropping and coming back, and a reload: one message POST in all. One whose picture fails to go up
// before it was asked is "Not delivered"; Send again, pressed from the keyboard, sends it by the id it had.
// `bun run build`, `bun web/demo/serve.ts <port>`, then `bun web/demo/send-check.ts <port>`. Exits 1 on a failure.
import { chromium } from 'playwright-core'
import { chrome } from './tap-check.ts'

const port = Number(process.argv[2] || 7799)
const base = `http://127.0.0.1:${port}/`
let failures = 0
const check = (ok: boolean, what: string) => {
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${what}`)
  if (!ok) failures++
}

const browser = await chromium.launch({ executablePath: chrome() })
const ctx = await browser.newContext({ viewport: { width: 390, height: 844 } })
const page = await ctx.newPage()

// every message POST, counted; the first one reaches the demo (it takes it, and gives it back in the chat by its id)
// and its answer is lost on the way back
const sends: { cid: string; text: string; attachments?: string[] }[] = []
await page.route(/api\/action/, async (r) => {
  const body = r.request().postDataJSON() as { type?: string; cid: string; text: string; attachments?: string[] }
  if (body?.type !== 'send') return r.continue()
  sends.push(body)
  if (sends.length === 1) {
    await r.fetch()
    return r.abort('connectionreset')
  }
  return r.continue()
})
// an upload refused, while `refuse` is on, a moment after it started
let refuse = false
await page.route(/api\/upload/, async (r) => {
  if (!refuse) return r.continue()
  await new Promise((ok) => setTimeout(ok, 1500))
  return r.fulfill({ status: 400, body: 'Upload refused' })
})

const box = () => page.locator('.cbox textarea, .cbox [contenteditable]').first()
await page.goto(`${base}?place=p:mac-mini:shop`)
await box().waitFor()
await page.waitForTimeout(600)

// 1. sent through the box; its answer is lost
await box().click()
await box().fill('Ship the checkout fix tonight')
await page.keyboard.press('Enter')
const line = page.locator('.sst[data-send="unsure"]').first()
await line.waitFor({ timeout: 10_000 })
const cid = await line.getAttribute('data-cid')
check(sends.length === 1 && sends[0]!.cid === cid, `one message POST, by the row's id (${sends.length}, ${cid})`)
const sees = async (what: string) => {
  const l = page.locator(`.sst[data-cid="${cid}"]`)
  const shown = await l.isVisible().catch(() => false)
  const words = shown ? (await l.innerText()).replace(/\s+/g, ' ') : ''
  const again = shown ? await l.getByRole('button', { name: 'Send again' }).count() : -1
  const remove = shown ? await l.getByRole('button', { name: 'Remove' }).count() : 0
  check(shown && /^Not yet confirmed · /.test(words) && again === 0 && remove === 1, `${what}: Not yet confirmed with Remove, no Send again (${words || 'not shown'})`)
}
await sees('its answer lost')
// 2. the chat gives it back by its id (as the service does, also when it only guessed the id from the words)
await page.waitForTimeout(2500)
check((await page.getByText('Ship the checkout fix tonight', { exact: true }).count()) === 2, 'the chat gave it back: its words show twice, the outbox copy and the copy in the chat')
await sees('the chat has a message with its id')
// 3. the network drops and comes back
await ctx.setOffline(true)
await page.waitForTimeout(2000)
await ctx.setOffline(false)
await page.waitForTimeout(4000)
await sees('after the network came back')
// 4. a reload, from what the device kept
await page.reload()
await box().waitFor()
await page.waitForTimeout(2500)
await sees('after a reload')
check(sends.length === 1, `still one message POST in all (${sends.length})`)

// 5. a picture that fails to go up after Send: never asked, so Not delivered; Send again by keyboard sends it by its id
await page.locator(`.sst[data-cid="${cid}"]`).getByRole('button', { name: 'Remove' }).click()
refuse = true
await page.locator('.cbox input[type="file"]:not([data-pick])').first().setInputFiles({ name: 'header.png', mimeType: 'image/png', buffer: Buffer.from('89504e470d0a1a0a', 'hex') })
await box().click()
await box().fill('Here is the new header')
await page.keyboard.press('Enter')
const failed = page.locator('.sst[data-send="failed"]').first()
await failed.waitFor({ timeout: 15_000 })
const fcid = await failed.getAttribute('data-cid')
check(sends.length === 1, `its failed upload sent nothing (${sends.length} message POSTs)`)
const fwords = (await failed.innerText()).replace(/\s+/g, ' ')
check(/^Not delivered · .*Upload refused/.test(fwords), `it says Not delivered and why (${fwords})`)
refuse = false
await failed.getByRole('button', { name: 'Send again' }).focus()
await page.keyboard.press('Enter')
for (let i = 0; i < 50 && sends.length < 2; i++) await page.waitForTimeout(200)
check(sends.length === 2 && sends[1]!.cid === fcid && sends[1]!.text === 'Here is the new header' && (sends[1]!.attachments?.length ?? 0) === 1, `Enter on Send again sent it once, by its first id, with its words and picture (${JSON.stringify(sends[1] ?? null)})`)
await page.waitForTimeout(1500)
check((await page.locator(`.sst[data-cid="${fcid}"]`).count()) === 0, 'and its line is gone')

await browser.close()
console.log(failures ? `${failures} failed` : 'all passed')
process.exit(failures ? 1 : 0)
