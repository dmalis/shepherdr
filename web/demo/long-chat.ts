// A long chat on the built demo (dmalis/shepherdr#190): it opens on its newest messages and draws the older ones right
// after, so each check starts at that first paint, before the rest has come in:
// - on a phone, it ends at its newest message once it is all in;
// - the reader's row stays where it was while the older rows come in above it, and when an earlier page comes;
// - a quote of a message far up jumps to it, centred, even before that message was drawn;
// - the browser's find reaches the oldest message, and a selection made at once keeps its words and copies them;
// - scrolling up through folded long replies never leaves the list blank and never jumps (upstream's "Scrolling up
//   into a folded long reply makes the chat list go blank", in its window's chat);
// - a message slid to reply, and its reply mark, show whole.
// Run by web/demo/scroll-check.ts in Chromium, and in WebKit where one runs (SCROLL_WEBKIT).
import assert from 'node:assert/strict'
import type { Browser, Page } from 'playwright-core'
import { EV } from './data.ts'
import type { Chat, Message } from '../shared/types.ts'

const N = 400
const BLOG = 'p:mac-mini:blog'
const LONG = ['A long reply:', ...Array.from({ length: 40 }, (_, i) => `- line ${i + 1} of the long reply`)].join('\n')
const row = (i: number): Message => ({
  id: `h${i}`,
  who: i % 2 ? 'you' : 'agent',
  text: i === 7 ? 'Needle in the oldest messages' : i % 40 === 25 ? LONG : `History message ${i}`,
})
const history = (from: number, to: number) => Array.from({ length: to - from }, (_, i) => row(from + i))
// the newest: your reply to a message far up
const quote: Message = { id: 'quote', who: 'you', text: 'About that one', reply: { id: 'h30', text: 'History message 30', who: 'agent' } }

/** what a check uses in the page: a row's top from the scroller's top edge, the row at that edge, a wait for the
 *  whole chat to be drawn, a wait for frames, and the chat's distance from its foot as its next frame is painted */
type Helpers = { rowAt: (row: Element) => number; topRow: () => Element; whole: () => Promise<void>; frames: (n: number) => Promise<void>; painted: (why: string) => Promise<number> }
/** run in the page at the long chat's first paint (its newest message drawn, before any step after it) */
type AtFirst = (sc: HTMLElement, h: Helpers) => unknown
type Place = { id: string; before: number; after: number }

/** installed before the page loads: it runs `check` at the first paint and keeps what it says in window.__out */
function install(ev: string, check: AtFirst, mark: string) {
  const w = window as unknown as { __out: Promise<{ drawn: number; out: unknown }> }
  w.__out = new Promise((done) => {
    const ready = () => {
      const sc = document.querySelector<HTMLElement>(`[data-scroll="${CSS.escape(ev)}"]`)
      if (!sc?.querySelector(mark)) return false
      mo.disconnect()
      const frames = (n: number) => new Promise<void>((res) => { const f = () => (n-- > 0 ? requestAnimationFrame(f) : res()); f() })
      const h: Helpers = {
        // a row stays the same element while older ones come in (React keeps it by its key): a moved row has moved
        rowAt: (row) => {
          if (!row.isConnected) throw new Error('the row at the top was drawn again')
          return row.getBoundingClientRect().top - sc.getBoundingClientRect().top
        },
        // a message or a card, the first one reaching into the scroller
        topRow: () => {
          const rows = [...sc.querySelectorAll<HTMLElement>('.msgs > *')]
          const row = rows.find((r) => r.getBoundingClientRect().height > 0 && r.getBoundingClientRect().bottom > sc.getBoundingClientRect().top + 1)
          if (!row) throw new Error(`no row at the top: ${rows.length} rows, scrollTop ${sc.scrollTop} of ${sc.scrollHeight}`)
          return row
        },
        whole: () => new Promise<void>((res) => { const f = () => (sc.querySelector('[data-msg="h0"]') ? frames(2).then(res) : requestAnimationFrame(f)); f() }),
        frames,
        // read in a ResizeObserver's first call, after the chat's own in that frame's layout and before its paint: a
        // frame's start, or a moment between frames, can show the gap of a card that has just grown (its evidence came,
        // dmalis/shepherdr#636) before the chat keeps its end in view
        painted: (why) => new Promise<number>((res, fail) => {
          const timer = setTimeout(() => {
            ro.disconnect()
            fail(new Error(`${why}: no frame was painted within 3 s, so where the chat stands was not seen`))
          }, 3000)
          const ro = new ResizeObserver(() => {
            ro.disconnect()
            clearTimeout(timer)
            res(sc.scrollHeight - sc.clientHeight - sc.scrollTop)
          })
          ro.observe(sc)
        }),
      }
      // the first frame with the chat in it: the older rows come in only after it has painted
      requestAnimationFrame(() => {
        const drawn = sc.querySelectorAll('.msgs [data-msg]').length
        Promise.resolve()
          .then(() => check(sc, h))
          .then((out) => done({ drawn, out }), (e) => done({ drawn, out: { error: `${e?.message ?? e}\n${e?.stack ?? ""}` } }))
      })
      return true
    }
    const mo = new MutationObserver(ready)
    addEventListener('DOMContentLoaded', () => ready() || mo.observe(document.body, { childList: true, subtree: true }))
  })
}

/** the Everything chat holds `rows`; an "earlier" action gets `older` put in front, once. With `under`: that chat
 *  of the demo keeps its own messages, with `rows` before them. The earlier page comes 50 ms after it is asked for,
 *  or with `late`, once that many messages are drawn (steps, not time: the same on a slow machine) */
async function serve(page: Page, rows: Message[], older: Message[] = [], under?: string, late = 0) {
  let chat: Chat = { key: EV, messages: rows, cli: 'claude', earlier: older.length > 0, top: !older.length }
  let send: ((s: string) => void) | undefined
  await page.routeWebSocket('**/api/ws', (ws) => {
    const demo = ws.connectToServer()
    send = (s) => ws.send(s)
    demo.onMessage((data) => {
      const msg = JSON.parse(String(data))
      if (under && msg.type === 'chat' && msg.chat?.key === under) return ws.send(JSON.stringify({ ...msg, chat: { ...msg.chat, messages: [...rows, ...msg.chat.messages], earlier: false, top: true } }))
      ws.send(msg.type === 'chat' && msg.chat?.key === EV ? JSON.stringify({ type: 'chat', chat }) : data)
    })
  })
  await page.route('**/api/action', async (route) => {
    const action = route.request().postDataJSON()
    if (action?.type === 'earlier' && action.chat === EV && older.length) {
      chat = { ...chat, messages: [...older, ...chat.messages], earlier: false, top: true }
      older = []
      // the page's check may wait on it
      await page.evaluate(() => { (window as unknown as { __asked: boolean }).__asked = true }).catch(() => undefined)
      const come = () => send?.(JSON.stringify({ type: 'chat', chat }))
      if (!late) setTimeout(come, 50)
      else void (async () => {
        // the Everything chat's messages drawn, or -1 (a closed page, or one too slow to answer): never Infinity, so
        // a page that never got there never gets the earlier page either, and its check fails on that
        const drawn = () => Promise.race([
          page.evaluate((ev) => document.querySelectorAll(`[data-scroll="${CSS.escape(ev)}"] .msgs [data-msg]`).length, EV),
          new Promise<number>((res) => setTimeout(() => res(-1), 1000)),
        ]).catch(() => -1)
        for (const end = Date.now() + 10_000; Date.now() < end; await new Promise((res) => setTimeout(res, 5))) {
          if ((await drawn()) >= late) return come()
        }
      })()
    }
    // the page may be closed by now (its check is done)
    await route.continue().catch(() => undefined)
  })
}

export async function longChat(browser: Browser, base: string, name: string) {
  /** `more.late`: the earlier page comes once that many messages are drawn (serve); `more.taller`: each message's
   *  bottom padding set to that many px (a fraction: rows whose heights aren't whole pixels) */
  async function open<T>(rows: Message[], check: AtFirst, older?: Message[], phone = false, under?: string, more: { late?: number; taller?: number } = {}) {
    const key = under ?? EV
    const ctx = await browser.newContext({ viewport: phone ? { width: 390, height: 844 } : { width: 1280, height: 844 }, isMobile: phone, hasTouch: phone, deviceScaleFactor: phone ? 3 : 1, serviceWorkers: 'block' })
    const page = await ctx.newPage()
    page.setDefaultTimeout(15000)
    await serve(page, rows, older, under, more.late)
    if (more.taller) {
      await page.addInitScript({ content: `addEventListener('DOMContentLoaded', () => { const s = document.createElement('style'); s.textContent = '.msgs [data-msg] { padding-bottom: ${more.taller}px }'; document.head.append(s) })` })
    }
    await page.addInitScript({ content: `(${install})(${JSON.stringify(key)}, ${check}, ${JSON.stringify(under ? '[data-msg]' : '[data-msg="quote"]')})` })
    await page.goto(base + '?place=' + encodeURIComponent(key), { waitUntil: 'commit' })
    const got = (await page.evaluate(() => (window as unknown as { __out: Promise<unknown> }).__out)) as { drawn: number; out: T }
    const error = (got.out as { error?: string } | null)?.error
    if (error) throw new Error(`${name}: the check failed in the page: ${error}`)
    return { ...got, page, close: () => ctx.close() }
  }
  const all = [...history(0, N), quote]
  // Chromium scrolls by whole CSS pixels, at every device scale: each place the chat keeps is within half a pixel of
  // where it aimed it, so two of them are less than a pixel apart. WebKit scrolls by whole pixels too, and a row may be
  // kept twice (a step, then an earlier page): a pixel each
  const near = name === 'WebKit' ? 2 : 1
  const held = (what: string, o: Place) =>
    assert.ok(Math.abs(o.after - o.before) <= near, `${name}: ${o.id} stays in place as ${what} (moved ${o.after - o.before}px)`)

  // the reader moves up into the history right after the first paint, before the first step and before their scroll
  // event (past the demo's cards at the foot, whose own evidence may still be coming in); the older rows come in
  // above without moving their row; find then reaches the oldest message
  {
    const { drawn, out, page, close } = await open<Place>(all, async (sc, h) => {
      await new Promise((res) => setTimeout(res))
      // the reader's wheel, then the scroll it makes (its scroll event comes a frame later)
      sc.dispatchEvent(new WheelEvent('wheel', { deltaY: -100, bubbles: true }))
      // h370: N - 30 (the check runs in the page, which has no N)
      sc.querySelector('[data-msg="h370"]')!.scrollIntoView({ block: 'start' })
      sc.scrollTop += 17
      const row = h.topRow(), before = h.rowAt(row)
      await h.whole()
      return { id: row.querySelector('[data-msg]')?.getAttribute('data-msg') ?? row.className, before, after: h.rowAt(row) }
    })
    assert.ok(drawn < N / 2, `${name}: the first paint draws the newest messages, not all ${N} (drew ${drawn})`)
    held('older messages come in', out)
    const found = await page.evaluate(() =>
      (window as unknown as { find: (s: string, c: boolean, b: boolean, wrap: boolean) => boolean }).find('Needle in the oldest messages', false, false, true) &&
      !!getSelection()?.anchorNode?.parentElement?.closest('[data-msg="h7"]'))
    assert.ok(found, `${name}: find in page reaches the oldest message`)
    await close()
  }

  // on a phone, untouched, a long chat ends at its newest message once it is all in (the demo's #blog, with its cards
  // and folds at the end): what gets shorter and longer again after its first layout isn't the reader moving up
  {
    const { out, close } = await open<number>(all, async (sc, h) => {
      await new Promise<void>((res) => { const f = () => (sc.querySelector('[data-msg="h0"]') ? res() : requestAnimationFrame(f)); f() })
      await h.frames(10)
      return h.painted('on a phone the long chat ends at its newest message')
    }, undefined, true, BLOG)
    assert.ok(Math.abs(out) <= 2, `${name}: on a phone the long chat ends at its newest message (${out}px above it)`)
    await close()
  }

  // an earlier page comes while the reader is at the very top (where a wheel or a fling ends): their row stays put
  {
    const { out, close } = await open<Place>(history(200, N).concat(quote), async (sc, h) => {
      await new Promise<void>((res) => { const f = () => (sc.querySelector('[data-msg="h200"]') ? res() : requestAnimationFrame(f)); f() })
      await h.frames(2)
      sc.scrollTop = 0
      await h.frames(1)
      const row = h.topRow(), before = h.rowAt(row)
      await h.whole()
      return { id: row.querySelector('[data-msg]')?.getAttribute('data-msg') ?? row.className, before, after: h.rowAt(row) }
    }, history(0, 200))
    held('an earlier page comes in', out)
    await close()
  }

  // the reader flings to the very top at the first paint, so an earlier page is asked for before the older rows are
  // in; it comes while they still come in, which keep the reader's row in place first: it isn't moved twice. It comes
  // late, many steps on, and no message's height is a whole number of pixels, so each step's whole-pixel scroll
  // misses its aim by a different fraction: what the steps kept must not add up to a jump when the page comes
  // (dmalis/shepherdr#437: they did, by 2.2px here, and at random by 1.14px with whole-pixel rows and a quick page)
  {
    const { out, close } = await open<Place & { filling: boolean; midway?: boolean }>(history(400, 5 * N).concat(quote), async (sc, h) => {
      await new Promise((res) => setTimeout(res))
      // a fling up: the top is where it ends, frame after frame, until the earlier page is asked for
      const asked = () => !!(window as unknown as { __asked?: boolean }).__asked
      let filling = false
      for (let i = 0; i < 300 && !asked(); i++) {
        filling = !sc.querySelector('[data-msg="h400"]')
        sc.dispatchEvent(new WheelEvent('wheel', { deltaY: -400, bubbles: true }))
        sc.scrollTop = 0
        await h.frames(1)
      }
      const row = h.topRow(), before = h.rowAt(row)
      // the page came before the rest was in when its newest row (h399) is drawn by a step, its oldest not yet: once
      // they are all in, the page is drawn whole at once
      let midway: boolean | undefined
      await new Promise<void>((res, no) => {
        let n = 0
        const f = () => {
          if (midway === undefined && sc.querySelector('[data-msg="h399"]')) midway = !sc.querySelector('[data-msg="h0"]')
          return sc.querySelector('[data-msg="h0"]') ? res() : ++n > 600 ? no(new Error('no earlier page came')) : requestAnimationFrame(f)
        }
        f()
      })
      await h.whole()
      return { id: row.querySelector('[data-msg]')?.getAttribute('data-msg') ?? row.className, before, after: h.rowAt(row), filling, midway }
    }, history(0, 400), false, undefined, { late: 1000, taller: 10 / 64 })
    // WebKit draws a step before the reader's scroll event says they are at the top: there the page is asked for once
    // the rows are all in
    if (name !== 'WebKit') assert.ok(out.filling, `${name}: the earlier page was asked for while the older rows still came in`)
    if (name !== 'WebKit') assert.ok(out.midway, `${name}: the earlier page came while the older rows still came in`)
    held('an earlier page comes in while the rest does', out)
    await close()
  }

  // a quote of a message far up, tapped before it is drawn: it jumps there, centred. A longer chat, so the tap can wait
  // for the foot to settle (the demo's bar of things that need a look comes in a moment after the chat) and still
  // come before the older rows are in
  {
    const { out, close } = await open<{ drawn: boolean; off: number }>([...history(0, 5 * N), quote], async (sc, h) => {
      for (let tall = 0, same = 0; same < 5; await h.frames(1)) same = sc.clientHeight === tall ? same + 1 : ((tall = sc.clientHeight), 0)
      const drawn = !!sc.querySelector('[data-msg="h30"]')
      sc.querySelector<HTMLElement>('[data-msg="quote"] .quote')!.click()
      await new Promise<void>((res) => { const f = () => (sc.querySelector('[data-msg="h30"]') ? res() : requestAnimationFrame(f)); f() })
      await h.frames(2)
      const r = sc.querySelector('[data-msg="h30"]')!.getBoundingClientRect(), v = sc.getBoundingClientRect()
      return { drawn, off: (r.top + r.bottom) / 2 - (v.top + v.bottom) / 2 }
    })
    assert.ok(!out.drawn, `${name}: the quoted message wasn't drawn yet when its quote was tapped`)
    assert.ok(Math.abs(out.off) < 2, `${name}: the quoted message is centred (off by ${out.off}px)`)
    await close()
  }

  // a selection made at the first paint keeps its words while the rest comes in; scrolling up through the folded
  // long replies never leaves the list blank, and never jumps
  {
    const { out, page, close } = await open<{ before: string; after: string }>(all, async (sc, h) => {
      const r = document.createRange()
      r.setStartBefore(sc.querySelector('[data-msg="h390"] .md')!)
      r.setEndAfter(sc.querySelector('[data-msg="h395"] .md')!)
      getSelection()!.removeAllRanges()
      getSelection()!.addRange(r)
      const before = getSelection()!.toString()
      await h.whole()
      return { before, after: getSelection()!.toString() }
    })
    assert.match(out.before, /History message 390[\s\S]*History message 395/, `${name}: the selection holds the messages it spans`)
    assert.equal(out.after, out.before, `${name}: the selection keeps its words as older messages come in`)
    // and copies them: pasted into a box, they are the messages selected. WebKit asks the person before a page pastes,
    // which a headless run can't answer: there the copy itself is checked, carrying the words selected
    if (name === 'WebKit') {
      const copied = await page.evaluate(() => new Promise<string>((done) => {
        document.addEventListener('copy', () => done(getSelection()!.toString()), { once: true })
        document.execCommand('copy')
      }))
      assert.match(copied, /History message 390[\s\S]*History message 395/, `${name}: a copy carries the messages selected`)
    } else {
      await page.keyboard.press('ControlOrMeta+c')
      await page.evaluate(() => { const t = document.createElement('textarea'); t.id = 'pasted'; document.body.append(t); t.focus() })
      await page.keyboard.press('ControlOrMeta+v')
      const pasted = await page.locator('#pasted').inputValue()
      await page.evaluate(() => document.getElementById('pasted')!.remove())
      assert.match(pasted, /History message 390[\s\S]*History message 395/, `${name}: copy and paste give the messages selected`)
    }
    const { blank, jumps } = await page.evaluate((ev) => new Promise<{ blank: number[]; jumps: number[][] }>((done) => {
      const sc = document.querySelector<HTMLElement>(`[data-scroll="${CSS.escape(ev)}"]`)!
      const blank: number[] = []
      const jumps: number[][] = []
      let want = sc.scrollTop
      const step = () => {
        const v = sc.getBoundingClientRect()
        const shown = [...sc.querySelectorAll('.msgs > *')].some((el) => { const r = el.getBoundingClientRect(); return r.height > 0 && r.bottom > v.top && r.top < v.bottom })
        if (!shown) blank.push(sc.scrollTop)
        if (Math.abs(sc.scrollTop - want) > 1) jumps.push([want, sc.scrollTop])
        if (sc.scrollTop <= 0) return done({ blank, jumps })
        want = Math.max(0, sc.scrollTop - 400)
        sc.scrollTop = want
        requestAnimationFrame(() => requestAnimationFrame(step))
      }
      step()
    }), EV)
    assert.deepEqual(blank, [], `${name}: the list is never blank scrolling up through folded replies`)
    assert.deepEqual(jumps, [], `${name}: scrolling up through folded replies never jumps`)
    const folds = await page.locator(`[data-scroll="${EV}"] .mfold.clip`).count()
    assert.ok(folds >= 5, `${name}: the long replies are folded (${folds})`)
    await close()
  }
  // a finger slides a message to reply: the message and the reply mark beside it show whole, not clipped by the list
  // (real touches over the DevTools protocol, so Chromium only)
  if (name === 'Chromium') {
    const { page, close } = await open<null>(all, async (_sc, h) => { await h.whole(); return null }, undefined, true)
    const box = await page.locator(`[data-scroll="${EV}"] [data-msg="h398"]`).evaluate((el) => {
      el.scrollIntoView({ block: 'center' })
      const r = el.getBoundingClientRect()
      return { x: r.left + 24, y: r.top + r.height / 2 }
    })
    const cdp = await page.context().newCDPSession(page)
    const touch = (type: string, x: number) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' || type === 'touchCancel' ? [] : [{ x, y: box.y }] })
    await touch('touchStart', box.x)
    for (let dx = 8; dx <= 56; dx += 8) await touch('touchMove', box.x + dx)
    await page.waitForTimeout(100)
    const seen = await page.evaluate((ev) => {
      const sc = document.querySelector<HTMLElement>(`[data-scroll="${CSS.escape(ev)}"]`)!
      const msg = sc.querySelector<HTMLElement>('[data-msg="h398"]')!
      const moving = msg.closest<HTMLElement>('.bmv')!
      const mark = moving.parentElement!.querySelector<HTMLElement>('.rpl')
      const v = sc.getBoundingClientRect()
      const whole = (el: HTMLElement) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.left >= v.left - 0.5 && r.right <= v.right + 0.5 && r.top >= v.top - 0.5 && r.bottom <= v.bottom + 0.5 }
      // nothing between them and the list clips them: no box with its overflow hidden or its paint contained
      const clips = (el: HTMLElement) => {
        const r = el.getBoundingClientRect()
        for (let p = el.parentElement; p && p !== sc; p = p.parentElement) {
          const cs = getComputedStyle(p), b = p.getBoundingClientRect()
          const clipping = cs.overflowX !== 'visible' || cs.overflowY !== 'visible' || /paint|content|strict/.test(cs.contain) || cs.clipPath !== 'none'
          if (clipping && (r.left < b.left - 0.5 || r.right > b.right + 0.5 || r.top < b.top - 0.5 || r.bottom > b.bottom + 0.5)) return p.className || p.tagName
        }
        return null
      }
      return { slid: getComputedStyle(moving).transform, msg: whole(msg), mark: !!mark && whole(mark), clipped: clips(msg) ?? (mark && clips(mark)) }
    }, EV)
    await touch('touchCancel', 0)
    assert.notEqual(seen.slid, 'none', `${name}: a finger slides the message`)
    assert.ok(seen.msg && seen.mark && !seen.clipped, `${name}: the slid message and its reply mark show whole (${JSON.stringify(seen)})`)
    await close()
  }
  console.log(`${name}: a long chat opens on its newest messages; place, quotes, find, selection, copy and folds hold${name === 'Chromium' ? ', and the reply slide' : ''}`)
}
