// fork #596: when what shows turns last known and when it is live again, against the kernel's own link handlers. Bun
// has no browser, so a fake one stands in: a WebSocket the test opens, closes and talks through, a page that can be
// hidden or woken, and a clock the test moves (the kernel's timers run on it). Each test gets its own kernel.
import { afterAll, beforeEach, expect, setSystemTime, test } from 'bun:test'
import type { Chat, Snapshot } from '@shared/types.ts'
import { chats as demoChats, snapshot } from '../demo/data.ts'
// the link's numbers and the kernel's last-known reads by name, so the same file runs on main too (before-check):
// there the new names are missing and the assertions fail, not the import
import * as link from './link.ts'
const { HEARTBEAT, OPEN_WITHIN, PONG_LATE, PONG_WITHIN, retryIn } = link
const BASE_WITHIN = (link as { BASE_WITHIN?: number }).BASE_WITHIN ?? 8000
import { resetSaid, saidLines } from './live.ts'
import { LINK_BACK, LINK_LOST, LINK_UPDATING } from './states.ts'
import { openCard } from '@plugins/chat/asking-box.tsx'
// past.ts is new: on main nothing is ever kept as history
const { isPast } = await import('./past.ts').catch(() => ({ isPast: (_: unknown) => false }))

/* ---------- the fake clock ---------- */

const T0 = new Date(2026, 10, 28, 14, 2).getTime()
let now = T0
let seq = 0
let timers: { id: number; at: number; fn: () => void; every?: number }[] = []
const later = (fn: () => void, ms = 0, every?: number) => (timers.push({ id: ++seq, at: now + ms, fn, every }), seq)
const cancel = (id?: number | null) => void (timers = timers.filter((t) => t.id !== id))
function tick(ms: number) {
  const end = now + ms
  for (;;) {
    const due = timers.filter((t) => t.at <= end).sort((a, b) => a.at - b.at || a.id - b.id)[0]
    if (!due) break
    now = due.at
    setSystemTime(new Date(now))
    if (due.every) due.at += due.every
    else cancel(due.id)
    due.fn()
  }
  now = end
  setSystemTime(new Date(now))
}

/* ---------- the fake browser ---------- */

class FakeSocket {
  static CONNECTING = 0
  static OPEN = 1
  static CLOSED = 3
  static all: FakeSocket[] = []
  readyState = 0
  sent: { type: string; [k: string]: unknown }[] = []
  onopen: (() => void) | null = null
  onmessage: ((e: { data: unknown }) => void) | null = null
  onclose: (() => void) | null = null
  constructor(readonly url: string | URL) {
    FakeSocket.all.push(this)
  }
  send(x: string) {
    this.sent.push(JSON.parse(x))
  }
  close() {
    if (this.readyState === 3) return
    this.readyState = 3
    this.onclose?.()
  }
  open() {
    this.readyState = 1
    this.onopen?.()
  }
  say(m: object) {
    this.onmessage?.({ data: JSON.stringify(m) })
  }
  /** the service went away: the socket closes from its side */
  gone() {
    this.close()
  }
}
const last = () => FakeSocket.all[FakeSocket.all.length - 1]!

let docOn: Record<string, (() => void)[]> = {}
let winOn: Record<string, ((e?: unknown) => void)[]> = {}
const doc = {
  visibilityState: 'visible' as 'visible' | 'hidden',
  addEventListener: (e: string, f: () => void) => void (docOn[e] ??= []).push(f),
  querySelector: () => null,
  querySelectorAll: () => [],
  getElementById: () => null,
  head: { innerHTML: '' },
  documentElement: { dataset: {}, style: { setProperty() {} }, setAttribute() {}, removeAttribute() {} },
}
const fireDoc = (e: string) => (docOn[e] ?? []).forEach((f) => f())

const g = globalThis as Record<string, unknown>
const was = Object.fromEntries(['window', 'document', 'location', 'history', 'WebSocket', 'addEventListener', 'setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'].map((k) => [k, g[k]]))
Object.assign(g, {
  window: globalThis,
  document: doc,
  location: { href: 'https://box.example.ts.net/shepherdr/', pathname: '/shepherdr/', search: '', reload() {} },
  history: { scrollRestoration: 'auto', pushState() {}, replaceState() {} },
  WebSocket: FakeSocket,
  addEventListener: (e: string, f: (e?: unknown) => void) => void (winOn[e] ??= []).push(f),
  setTimeout: later,
  clearTimeout: cancel,
  setInterval: (fn: () => void, ms: number) => later(fn, ms, ms),
  clearInterval: cancel,
})
afterAll(() => {
  for (const [k, v] of Object.entries(was)) if (v === undefined) delete g[k]
  else g[k] = v
  setSystemTime()
  resetSaid()
})

type Kernel = typeof import('./kernel.ts')
let k: Kernel
let n = 0
beforeEach(async () => {
  now = T0
  setSystemTime(new Date(now))
  timers = []
  docOn = {}
  winOn = {}
  doc.visibilityState = 'visible'
  FakeSocket.all = []
  resetSaid()
  k = (await import(`./kernel.ts?last-known=${++n}`)) as Kernel
})

/* ---------- what the service sends ---------- */

const kx = () => k as unknown as { lastKnown?: (s: unknown) => boolean; chatLastKnown?: (s: unknown, key: string) => boolean }
const lastKnown = () => kx().lastKnown?.(k.getState()) ?? false
const chatLastKnown = (key: string) => kx().chatLastKnown?.(k.getState(), key) ?? false
const snap = (): Snapshot => snapshot('normal')
const said = () => saidLines().map((l) => l.text)
const KEY = Object.keys(demoChats)[0]!
const chatOf = (over: Partial<Chat> = {}): Chat => ({ ...demoChats[KEY]!, ...over })

/** a link that opened and gave its whole snapshot: live */
function live() {
  k.connect()
  const s = last()
  s.open()
  s.say({ type: 'snapshot', snapshot: snap() })
  return s
}

/** the live link went: the service restarted (the socket closes), and the next try is made */
function loseIt(s: FakeSocket) {
  s.gone()
  tick(retryIn(0))
  return last()
}

/* ---------- the tests ---------- */

test('a cold start that cannot reach Shepherdr: the line says since the first failure, through every try', () => {
  k.connect()
  last().gone()
  expect(k.getState().ui.offline).toBe(T0)
  expect(lastKnown()).toBe(true)
  // it is said once, as the first failure is seen (the live region keeps it until it is mounted: live.ts)
  expect(said()).toEqual([LINK_LOST])
  // every next try fails too, later and later: the time stays the first failure's, and nothing more is said
  for (let i = 0; i < 4; i++) {
    tick(retryIn(i + 1))
    last().gone()
  }
  expect(FakeSocket.all.length).toBe(5)
  expect(k.getState().ui.offline).toBe(T0)
  expect(said()).toEqual([LINK_LOST])
})

test('a socket that opens is not live yet: only its own whole snapshot ends the outage, with the new data in one redraw', () => {
  const a = live()
  expect(k.getState().ui.offline).toBe(null)
  tick(10_000)
  const b = loseIt(a)
  const since = k.getState().ui.offline
  expect(since).toBe(T0 + 10_000)
  // open, a wake, the build, counts, an update: what shows stays last known
  b.open()
  fireDoc('visibilitychange')
  b.say({ type: 'build', id: '' })
  b.say({ type: 'needs', n: 3 })
  b.say({ type: 'update', update: { state: 'idle' } })
  b.say({ type: 'pong' })
  expect(k.getState().ui.offline).toBe(since)
  // the snapshot: the line goes and the new data shows in the same redraw
  const seen: [Snapshot | null, number | null][] = []
  const off = k.subscribe(() => seen.push([k.getState().snap, k.getState().ui.offline]))
  const fresh = { ...snap(), host: 'new-host' }
  b.say({ type: 'snapshot', snapshot: fresh })
  off()
  expect(seen).toEqual([[fresh, null]])
  expect(said()).toEqual([LINK_LOST, LINK_BACK])
})

test('a try that never opens is given up and marks what shows last known at once', () => {
  const a = live()
  // the phone kills the socket asleep: it still looks open; the next ping goes unanswered
  tick(HEARTBEAT)
  expect(a.sent.at(-1)).toEqual({ type: 'ping' })
  tick(PONG_LATE)
  // marked as the ping goes unanswered, not later
  expect(k.getState().ui.offline).toBe(T0 + HEARTBEAT + PONG_LATE)
  expect(chatLastKnown(KEY)).toBe(true)
  const since = k.getState().ui.offline
  // the next socket hangs: given up after OPEN_WITHIN, still since the first failure
  tick(retryIn(0))
  const hung = last()
  tick(OPEN_WITHIN)
  expect(hung.readyState).toBe(3)
  expect(k.getState().ui.offline).toBe(since)
})

test('an open link that never gives its snapshot is dropped and tried again, waiting longer each time', () => {
  k.connect()
  const opened: number[] = []
  for (let i = 0; i < 4; i++) {
    const s = last()
    opened.push(now)
    s.open()
    tick(BASE_WITHIN)
    expect(s.readyState).toBe(3)
    // the next one starts after a wait that grows (opens don't start it over)
    tick(retryIn(i + 1))
  }
  const waits = opened.slice(1).map((t, i) => t - opened[i]! - BASE_WITHIN)
  expect(waits).toEqual([retryIn(1), retryIn(2), retryIn(3)])
  expect(k.getState().ui.offline).toBe(T0 + BASE_WITHIN)
  // the snapshot once one gives it starts the waits over
  last().open()
  last().say({ type: 'snapshot', snapshot: snap() })
  last().gone()
  expect(timers.some((t) => t.at === now + retryIn(0))).toBe(true)
})

test('a patch needs this link\'s own snapshot: before it, the page asks for everything again', () => {
  const a = live()
  const kept = k.getState().snap
  const b = loseIt(a)
  b.open()
  b.say({ type: 'patch', patch: { tasks: [] } })
  expect(b.sent).toContainEqual({ type: 'resync' })
  expect(k.getState().snap).toBe(kept)
  expect(k.getState().ui.offline).not.toBe(null)
  // a chat's patch can't build on a chat from before either
  b.say({ type: 'chatp', key: KEY, keep: 1, add: [], chat: { key: KEY } })
  expect(b.sent.filter((m) => m.type === 'resync').length).toBe(2)
})

test('each cached chat stays last known until this link gives both its snapshot and that chat, in either order', () => {
  const a = live()
  a.say({ type: 'chat', chat: chatOf() })
  const other = 'p:other'
  a.say({ type: 'chat', chat: chatOf({ key: other }) })
  expect(chatLastKnown(KEY)).toBe(false)
  // the link goes: every chat shown is last known
  const b = loseIt(a)
  expect(chatLastKnown(KEY)).toBe(true)
  expect(chatLastKnown(other)).toBe(true)
  b.open()
  // the chat first: it waits for the snapshot, never shown alone over the one kept
  const kept = k.getState().chats[KEY]
  b.say({ type: 'chat', chat: chatOf({ messages: [] }) })
  expect(k.getState().chats[KEY]).toBe(kept)
  b.say({ type: 'snapshot', snapshot: snap() })
  expect(k.getState().chats[KEY]!.messages).toEqual([])
  expect(chatLastKnown(KEY)).toBe(false)
  // the snapshot first: the other one stays last known until its own chat comes
  expect(chatLastKnown(other)).toBe(true)
  b.say({ type: 'chat', chat: chatOf({ key: other }) })
  expect(chatLastKnown(other)).toBe(false)
  // a chat never shown is not last known
  expect(chatLastKnown('p:never')).toBe(false)
})

test('an early chat never erases a question kept from before; the snapshot brings the current one', () => {
  const asking = chatOf({ messages: [...demoChats[KEY]!.messages, { id: 'q1', who: 'agent', text: '', question: { id: 'q1', title: 'Deploy now?', kind: 'Question', choices: [{ label: 'Yes' }, { label: 'No' }] } } as never] })
  const a = live()
  a.say({ type: 'chat', chat: asking })
  const b = loseIt(a)
  b.open()
  b.say({ type: 'chat', chat: chatOf() })
  expect(k.getState().chats[KEY]).toEqual(asking)
  expect(chatLastKnown(KEY)).toBe(true)
  b.say({ type: 'snapshot', snapshot: snap() })
  expect(k.getState().chats[KEY]!.messages.some((m) => m.id === 'q1')).toBe(false)
})

test('an unstarted Assistant keeps the history it showed, with what goes on now, through a chat and its patch', () => {
  const a = live()
  const history = chatOf({ working: true, doing: 'Reading' })
  a.say({ type: 'chat', chat: history })
  const b = loseIt(a)
  b.open()
  b.say({ type: 'snapshot', snapshot: snap() })
  // the service restarted: its Assistant not started yet, nothing in its log
  b.say({ type: 'chat', chat: chatOf({ fresh: true, messages: [], working: false, doing: undefined }) })
  const now1 = k.getState().chats[KEY]!
  expect(now1.messages).toEqual(history.messages)
  expect(now1.working).toBe(false)
  expect(now1.doing).toBe(undefined)
  expect(chatLastKnown(KEY)).toBe(false)
  // its patch builds on what the service sent (empty), and keeps the history shown too
  b.say({ type: 'chatp', key: KEY, keep: 0, add: [], chat: { ...chatOf({ fresh: true, working: false }), messages: undefined } })
  expect(k.getState().chats[KEY]!.messages).toEqual(history.messages)
  // once it starts, what it says is the chat
  b.say({ type: 'chat', chat: chatOf({ messages: [] }) })
  expect(k.getState().chats[KEY]!.messages).toEqual([])
  // a placeholder with nothing kept is shown as it is
  b.say({ type: 'chat', chat: chatOf({ key: 'p:new', fresh: true, messages: [] }) })
  expect(k.getState().chats['p:new']!.messages).toEqual([])
})

test('a second loss before every chat came back: each chat waits for its own again, the one confirmed too', () => {
  const a = live()
  const other = 'p:other'
  a.say({ type: 'chat', chat: chatOf() })
  a.say({ type: 'chat', chat: chatOf({ key: other }) })
  const b = loseIt(a)
  b.open()
  b.say({ type: 'snapshot', snapshot: snap() })
  b.say({ type: 'chat', chat: chatOf() })
  expect(chatLastKnown(KEY)).toBe(false)
  expect(chatLastKnown(other)).toBe(true)
  // lost again before the other came: both are last known, and the line is back
  const c = loseIt(b)
  expect(lastKnown()).toBe(true)
  expect(chatLastKnown(KEY)).toBe(true)
  expect(chatLastKnown(other)).toBe(true)
  c.open()
  c.say({ type: 'snapshot', snapshot: snap() })
  expect(lastKnown()).toBe(false)
  // the snapshot alone confirms neither; each its own chat does
  expect(chatLastKnown(KEY)).toBe(true)
  expect(chatLastKnown(other)).toBe(true)
  c.say({ type: 'chat', chat: chatOf({ key: other }) })
  expect(chatLastKnown(other)).toBe(false)
  expect(chatLastKnown(KEY)).toBe(true)
})

test('a link given up still calling back while its replacement waits for a snapshot changes nothing', () => {
  const a = live()
  const oldOpen = a.onopen!
  const oldMessage = a.onmessage!
  const b = loseIt(a)
  b.open()
  const timersNow = timers.map((t) => t.id).join()
  // the old link's late open and its late snapshot: the outage stays, and no timer of the new one is touched
  oldOpen()
  oldMessage({ data: JSON.stringify({ type: 'snapshot', snapshot: snap() }) })
  expect(lastKnown()).toBe(true)
  expect(timers.map((t) => t.id).join()).toBe(timersNow)
  expect(said()).toEqual([LINK_LOST])
  // the current link's own snapshot ends it
  b.say({ type: 'snapshot', snapshot: snap() })
  expect(lastKnown()).toBe(false)
})

test('questions an unstarted Assistant kept from before are history, through its chat and its patch, never waiting', () => {
  const ask = { id: 'q9', title: 'Deploy now?', kind: 'Question', to: KEY, choices: [{ label: 'Yes' }, { label: 'No' }] }
  const secret = { id: 's9', name: 'API_KEY', levels: [{ id: 'all', label: 'Everywhere' }] }
  const history = chatOf({ messages: [...demoChats[KEY]!.messages, { id: 'q9', who: 'agent', text: '', question: ask } as never, { id: 's9', who: 'agent', text: '', secret } as never] })
  const a = live()
  a.say({ type: 'chat', chat: history })
  expect(openCard(k.getState().chats[KEY])?.id).toBe('q9')
  const b = loseIt(a)
  b.open()
  b.say({ type: 'snapshot', snapshot: snap() })
  b.say({ type: 'chat', chat: chatOf({ fresh: true, messages: [], working: false }) })
  // live again, the history kept: its question and its secret request are history, nothing waits on them
  expect(chatLastKnown(KEY)).toBe(false)
  const kept = k.getState().chats[KEY]!
  const q = kept.messages.find((m) => m.id === 'q9')!.question!
  expect(isPast(q)).toBe(true)
  expect(isPast(kept.messages.find((m) => m.id === 's9')!.secret)).toBe(true)
  expect(openCard(kept)).toBe(undefined)
  // its patch keeps them history too
  b.say({ type: 'chatp', key: KEY, keep: 0, add: [], chat: { ...chatOf({ fresh: true, working: false }), messages: undefined } })
  expect(openCard(k.getState().chats[KEY])).toBe(undefined)
  // once its agent starts and asks, that question waits as ever
  b.say({ type: 'chat', chat: chatOf({ messages: [{ id: 'q10', who: 'agent', text: '', question: { ...ask, id: 'q10' } } as never] }) })
  expect(openCard(k.getState().chats[KEY])?.id).toBe('q10')
})

test('a tab off screen asks to be sent only counts after its own snapshot, so a restarted service sends one', () => {
  const a = live()
  doc.visibilityState = 'hidden'
  fireDoc('visibilitychange')
  expect(a.sent.filter((m) => m.type === 'watch').at(-1)).toMatchObject({ visible: false })
  const b = loseIt(a)
  b.open()
  // nothing from what it kept: the new service would send it no snapshot then
  expect(b.sent.filter((m) => m.type === 'watch')).toEqual([])
  fireDoc('visibilitychange')
  expect(b.sent.filter((m) => m.type === 'watch')).toEqual([])
  b.say({ type: 'snapshot', snapshot: snap() })
  expect(b.sent.filter((m) => m.type === 'watch')).toEqual([expect.objectContaining({ visible: false })])
  expect(k.getState().ui.offline).toBe(null)
})

test('a wake on a dead link marks it at once; one superseded leaves the link now and its timers alone', () => {
  const a = live()
  const oldClose = a.onclose!
  fireDoc('visibilitychange')
  expect(a.sent.at(-1)).toEqual({ type: 'ping' })
  tick(PONG_WITHIN)
  expect(k.getState().ui.offline).toBe(T0 + PONG_WITHIN)
  tick(retryIn(0))
  const b = last()
  b.open()
  b.say({ type: 'snapshot', snapshot: snap() })
  // the old socket's close, late: nothing changes
  const sockets = FakeSocket.all.length
  oldClose()
  tick(10_000)
  expect(FakeSocket.all.length).toBe(sockets)
  expect(k.getState().ui.offline).toBe(null)
  expect(b.readyState).toBe(1)
})

test('send wakes and "link back" still come as the socket opens, before the snapshot', () => {
  const a = live()
  let backs = 0
  k.onLinkBack(() => backs++)
  const b = loseIt(a)
  tick(1000)
  b.open()
  expect(backs).toBe(1)
  expect(k.linkBackAt()).toBe(now)
  expect(k.getState().ui.offline).not.toBe(null)
})

test('an update says so as the link goes, and Shepherdr is back once it gives its snapshot', () => {
  const a = live()
  a.say({ type: 'update', update: { state: 'restarting' } })
  const b = loseIt(a)
  expect(said()).toEqual([LINK_UPDATING])
  b.open()
  b.say({ type: 'snapshot', snapshot: snap() })
  expect(said()).toEqual([LINK_UPDATING, LINK_BACK])
  // never said back without a loss said first
  b.say({ type: 'snapshot', snapshot: snap() })
  expect(said().length).toBe(2)
})

/* ---------- layer 12: resume from the page's revision (docs/specs/layers/12-the-page.md) ---------- */

test('layer 12: a link back after a drop names its revision, and the steps since make it live again with the new data', async () => {
  const { Feed, feedText } = await import('@shared/patch.ts')
  const f = new Feed({ epoch: 'e1' })
  f.publish(snap())
  k.connect()
  const a = last()
  a.open()
  a.onmessage?.({ data: feedText(f.subscribe(null)!) })
  expect(k.getState().ui.offline).toBe(null)
  const had = f.rev!
  const b = loseIt(a)
  expect(new URL(String(b.url)).searchParams.get('rev')).toBe(had)
  const since = k.getState().ui.offline
  expect(since).not.toBe(null)
  const fresh = { ...snap(), host: 'new-host' }
  f.publish(fresh)
  b.open()
  expect(k.getState().ui.offline).toBe(since)
  const seen: [Snapshot | null, number | null][] = []
  const off = k.subscribe(() => seen.push([k.getState().snap, k.getState().ui.offline]))
  b.onmessage?.({ data: feedText(f.subscribe(had)!) })
  off()
  expect(seen).toEqual([[fresh, null]])
  expect(b.sent.some((m) => m.type === 'resync')).toBe(false)
  expect(said()).toEqual([LINK_LOST, LINK_BACK])
})

test('layer 12: a link back whose revision is current hears "nothing changed" and is live again', async () => {
  const { Feed, feedText } = await import('@shared/patch.ts')
  const f = new Feed({ epoch: 'e1' })
  f.publish(snap())
  k.connect()
  const a = last()
  a.open()
  a.onmessage?.({ data: feedText(f.subscribe(null)!) })
  const b = loseIt(a)
  b.open()
  b.onmessage?.({ data: feedText(f.subscribe(f.rev)!) })
  expect(k.getState().ui.offline).toBe(null)
  expect(k.getState().snap).toEqual(snap())
})

test('layer 12: a step that builds on another revision (a lost one) is not applied: what shows stays, and it asks again', async () => {
  const { Feed, feedText } = await import('@shared/patch.ts')
  const f = new Feed({ epoch: 'e1' })
  f.publish(snap())
  k.connect()
  const a = last()
  a.open()
  a.onmessage?.({ data: feedText(f.subscribe(null)!) })
  const r0 = f.rev!
  f.publish({ ...snap(), host: 'one' })
  const r1 = f.rev!
  f.publish({ ...snap(), host: 'two' })
  // step 1 was lost: step 2 alone
  const only2 = f.subscribe(r1)!
  a.onmessage?.({ data: feedText(only2) })
  expect(a.sent.at(-1)).toEqual({ type: 'resync' })
  expect(k.getState().snap).toEqual(snap())
  // asked again, the whole snapshot builds it
  a.onmessage?.({ data: feedText(f.subscribe(null)!) })
  expect(k.getState().snap!.host).toBe('two')
  expect(r0).not.toBe(r1)
})

test('layer 12, switched off: a snapshot with no revision, and the next link names none', () => {
  const a = live()
  const b = loseIt(a)
  expect(new URL(String(b.url)).searchParams.get('rev')).toBe(null)
})
