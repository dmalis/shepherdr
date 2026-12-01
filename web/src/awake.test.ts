import { afterAll, expect, test } from 'bun:test'

// #1553: the switch holds the screen on while the app is on screen, asks again when it comes back, lets go when off.
// #737: an iPhone's home-screen app lost it and said nothing: a lock the browser lets go is asked for again, a request
// refused for want of a tap is asked again on the next tap, and a refusal shows on the switch.
type Fake = { released: boolean; release(): Promise<void>; addEventListener(t: 'release', f: () => void): void; drop(): void }
const events = new Map<string, () => void>()
const asked: Fake[] = []
// what the next request does: hold, or be refused with this error's name
let answer: 'hold' | 'NotAllowedError' | 'AbortError' = 'hold'
const g = globalThis as any
const doc = { visibilityState: 'visible', addEventListener: (t: string, f: () => void) => events.set(t, f) }
const had = { document: g.document, localStorage: g.localStorage, isSecureContext: g.isSecureContext }
g.document = doc
const store = new Map<string, string>()
g.localStorage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => store.set(k, v), removeItem: (k: string) => store.delete(k) }
g.isSecureContext = true
let requests = 0
// WebKit's WakeLockManager: one display lock under every handle, taken when the first handle is added and let go
// when the last one goes. A new handle taken while an old one lives refreshes nothing.
let displayLocks = 0
// while set, a request waits for it before answering (one still pending when a tap comes)
let gate: Promise<void> | null = null
Object.defineProperty(navigator, 'wakeLock', { configurable: true, value: { request: async () => {
  requests++
  const mine = answer
  if (gate) await gate
  if (mine !== 'hold') throw Object.assign(new Error('refused'), { name: mine })
  if (!asked.some((l) => !l.released)) displayLocks++
  const on: (() => void)[] = []
  const l: Fake = {
    released: false,
    release: async () => l.drop(),
    addEventListener: (_t, f) => void on.push(f),
    // the browser lets go on its own (as WebKit does): released, then its release event
    drop: () => {
      if (l.released) return
      l.released = true
      for (const f of on) f()
    },
  }
  asked.push(l)
  return l
} } })

// the fakes go after this file: other tests see no page
afterAll(() => {
  for (const k of Object.keys(had) as (keyof typeof had)[]) if (had[k] === undefined) delete g[k]; else g[k] = had[k]
  delete (navigator as any).wakeLock
})

const { awakeNote, canKeepAwake, keepAwakeAgain, setAwake } = (await import('./awake.ts' + '?fresh')) as typeof import('./awake.ts') // its own copy: another test may have loaded it on another page
const tick = () => new Promise((r) => setTimeout(r, 0))
const held = () => asked.filter((l) => !l.released).length
const fresh = async () => {
  setAwake(false)
  answer = 'hold'
  await tick()
}

test('off by default; on holds a lock, off lets it go', async () => {
  expect(canKeepAwake()).toBe(true)
  await tick()
  expect(asked.length).toBe(0)
  setAwake(true)
  await tick()
  expect(asked.length).toBe(1)
  setAwake(false)
  expect(asked[0].released).toBe(true)
})

test('asked again when the app comes back on screen', async () => {
  setAwake(true)
  await tick()
  const n = asked.length
  asked.at(-1)!.released = true // the browser let go when it was hidden
  events.get('visibilitychange')?.()
  await tick()
  expect(asked.length).toBe(n + 1)
  await fresh()
})

test('a lock the browser lets go while the app stays on screen is asked for again', async () => {
  setAwake(true)
  await tick()
  const n = asked.length
  asked.at(-1)!.drop() // iOS let go with the page still on screen: no visibilitychange comes
  await tick()
  expect(asked.length).toBe(n + 1)
  expect(held()).toBe(1)
  await fresh()
})

test('a lock let go by turning the switch off is not asked for again', async () => {
  setAwake(true)
  await tick()
  const n = asked.length
  setAwake(false)
  await tick()
  expect(asked.length).toBe(n)
  expect(held()).toBe(0)
})

test('a request refused for want of a tap is asked again on the next tap, or the next key', async () => {
  answer = 'NotAllowedError'
  setAwake(true)
  await tick()
  expect(held()).toBe(0)
  answer = 'hold'
  events.get('pointerup')?.()
  await tick()
  expect(held()).toBe(1)
  setAwake(false)
  answer = 'NotAllowedError'
  setAwake(true)
  await tick()
  expect(held()).toBe(0)
  answer = 'hold'
  events.get('keydown')?.()
  await tick()
  expect(held()).toBe(1)
  await fresh()
})

test('while it waits for a tap the switch says so, and the line goes once the tap holds it', async () => {
  answer = 'NotAllowedError'
  setAwake(true)
  await tick()
  expect(awakeNote()).toBe('Not on yet: this browser needs a tap first, anywhere in the app')
  answer = 'hold'
  events.get('pointerup')?.()
  await tick()
  expect(awakeNote()).toBeNull()
  await fresh()
})

test('a tap asks nothing while a lock is held', async () => {
  setAwake(true)
  await tick()
  const n = requests
  events.get('pointerup')?.()
  await tick()
  expect(requests).toBe(n)
  await fresh()
})

test('a refusal shows on the switch in one plain line, and the line goes when it is turned off', async () => {
  answer = 'AbortError'
  setAwake(true)
  await tick()
  expect(awakeNote()).toBe('This device refused it (a battery saver can): tap anywhere to try again')
  setAwake(false)
  expect(awakeNote()).toBeNull()
  await fresh()
})

test('refused even inside a tap: the device said no, and the switch says that, not "tap"', async () => {
  answer = 'NotAllowedError'
  setAwake(true)
  await tick()
  events.get('pointerup')?.()
  await tick()
  expect(held()).toBe(0)
  expect(awakeNote()).toBe('This device refused it (a battery saver can): tap anywhere to try again')
  await fresh()
})

test('a browser that lets go as soon as it holds is not asked again and again: a tap asks again', async () => {
  setAwake(true)
  await tick()
  const n = requests
  for (let i = 0; i < 10; i++) {
    asked.at(-1)!.drop()
    await tick()
  }
  expect(requests - n).toBeLessThan(10)
  expect(held()).toBe(0)
  expect(awakeNote()).toBe('This browser keeps letting go of it: tap anywhere to try again')
  events.get('pointerup')?.()
  await tick()
  expect(held()).toBe(1)
  await fresh()
})

test('nothing shows while it holds, and nothing while it is off', async () => {
  expect(awakeNote()).toBeNull()
  setAwake(true)
  await tick()
  expect(awakeNote()).toBeNull()
  await fresh()
})

test('the microphone starting or stopping takes the display lock afresh: the old lock goes, then a new one holds', async () => {
  setAwake(true)
  await tick()
  const old = asked.at(-1)!
  const n = displayLocks
  keepAwakeAgain()
  await tick()
  await tick()
  expect(old.released).toBe(true)
  expect(held()).toBe(1)
  // a new display lock under it, not the same one handed from handle to handle
  expect(displayLocks).toBe(n + 1)
  await fresh()
})

test('the microphone asks nothing while the switch is off', async () => {
  const n = requests
  keepAwakeAgain()
  await tick()
  expect(requests).toBe(n)
})

test('a fresh lock the microphone asked for that is refused says so, and the next tap holds the screen again', async () => {
  setAwake(true)
  await tick()
  answer = 'NotAllowedError'
  keepAwakeAgain()
  await tick()
  await tick()
  expect(held()).toBe(0)
  expect(awakeNote()).toBe('Not on yet: this browser needs a tap first, anywhere in the app')
  answer = 'hold'
  events.get('pointerup')?.()
  await tick()
  expect(held()).toBe(1)
  await fresh()
})

test('a tap while a request without one is still pending asks again itself: the first tap is not lost', async () => {
  await fresh()
  let open = () => {}
  gate = new Promise((r) => (open = r))
  answer = 'NotAllowedError'
  setAwake(true) // pending, outside a tap: it will be refused
  answer = 'hold'
  events.get('pointerup')?.()
  open()
  gate = null
  await tick()
  await tick()
  expect(held()).toBe(1)
  expect(awakeNote()).toBeNull()
  await fresh()
})
