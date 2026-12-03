// #1553: Keep the screen on (Settings › General), for this device only and off until you turn it on. While it's on
// and the app is on screen, the screen doesn't dim or lock (the browser's Screen Wake Lock). The browser lets go
// when the app is hidden; it's asked again when the app comes back. A browser that can't do it shows no switch.
// #737: an iPhone's home-screen app didn't keep the screen on and the switch still looked on. WebKit grants a lock
// only inside a tap, or once one was granted inside a tap in this page (WakeLock.cpp: transient activation, else
// NotAllowedError; sticky for the page since webkit.org/b/255363). A fresh launch asks at load, outside any tap, and
// was refused silently: a plausible cause, not a proven one. So a request refused for want of a tap is asked again on
// the next tap or key anywhere; a lock the browser lets go on its own (its release event) is asked for again at once;
// the microphone starting or stopping takes the lock afresh (keepAwakeAgain); and while nothing holds the screen, the
// switch says why in one line (awakeNote). Turned down: NoSleep.js's hidden looping video. Home-screen apps hold a
// real lock since iOS 18.4 (webkit.org/b/254545), where NoSleep.js itself takes the real lock, and the video is
// reported to get in the way of recording (NoSleep.js #133), which is what dictation does.
import { useSyncExternalStore } from 'react'

const KEY = 'shepherdr.awake'

interface Lock { released: boolean; release(): Promise<void>; addEventListener?(type: 'release', f: () => void): void }
type WakeLock = { request(type: 'screen'): Promise<Lock> }
const wakeLock = (): WakeLock | undefined => (typeof navigator !== 'undefined' ? (navigator as { wakeLock?: WakeLock }).wakeLock : undefined)

/** this browser can keep the screen on (it needs the page on https) */
export const canKeepAwake = () => !!wakeLock() && typeof isSecureContext !== 'undefined' && isSecureContext

/** the switch's line when nothing holds the screen: refused until a tap, refused outright, or let go again and again */
export const NOTE = {
  tap: 'Not on yet: this browser needs a tap first, anywhere in the app',
  refused: 'This device refused it (a battery saver can): tap anywhere to try again',
  loose: 'This browser keeps letting go of it: tap anywhere to try again',
}

/** LOOP: a browser that lets go again and again, each within this long of holding it, is asked only on a tap */
const SHORT_MS = 2000
const LOOP = 3

let on = false
try {
  on = typeof localStorage !== 'undefined' && localStorage.getItem(KEY) === '1'
} catch {}
let lock: Lock | null = null
let asking: Promise<Lock | null> | null = null
// the request pending now was made inside a tap
let askingTap = false
let note: string | null = null
// held for less than SHORT_MS, this many times in a row
let short = 0
const listeners = new Set<() => void>()
const tell = () => {
  for (const l of listeners) l()
}
const say = (n: string | null) => {
  if (n === note) return
  note = n
  tell()
}
const holding = () => !!lock && !lock.released
const visible = () => document.visibilityState === 'visible'

/** ask the browser for a lock; the answer replaces `lock` only when it holds. A refusal says why on the switch: one
 *  outside a tap may only want a tap; one inside a tap is the device saying no. */
function ask(inTap = false): Promise<Lock | null> {
  const wl = wakeLock()
  if (!on || !wl || !visible()) return Promise.resolve(null)
  // the switch's own tap (setAwake from its click) is a tap too
  const tap = inTap || !!(navigator as { userActivation?: { isActive: boolean } }).userActivation?.isActive
  // one request at a time, except a tap while one made outside a tap is pending: that one may be refused for want
  // of the tap, so the tap asks itself, or it would be lost
  if (asking && (askingTap || !tap)) return asking
  const at = Date.now()
  const p = (async () => {
    try {
      const l = await wl.request('screen')
      // turned off while it was asked
      if (!on) {
        void l.release().catch(() => {})
        return null
      }
      l.addEventListener?.('release', () => lost(l, at))
      const old = lock
      lock = l
      // two requests answered (a tap's beside one outside a tap): the earlier lock goes
      if (old && old !== l && !old.released) {
        forget.add(old)
        void old.release().catch(() => {})
      }
      say(null)
      return l
    } catch (e) {
      // refused: WebKit wants a tap (NotAllowedError), a battery saver or a hidden page says no. Asked again on the
      // next tap anywhere, or when the app comes back on screen. A lock still held is kept, and nothing shows.
      if (!holding()) say(!tap && (e as { name?: string })?.name === 'NotAllowedError' ? NOTE.tap : NOTE.refused)
      return null
    }
  })()
  asking = p
  askingTap = tap
  // cleared after the answer, and only if no later request took its place
  void p.finally(() => {
    if (asking === p) asking = null
  })
  return p
}

// locks let go on purpose (replaced by a fresh one): their release event asks nothing
const forget = new WeakSet<Lock>()

/** the browser let a lock go: ask again while the switch is on and the app on screen */
function lost(l: Lock, at: number) {
  if (forget.has(l) || l !== lock) return
  lock = null
  if (!on) return
  short = Date.now() - at < SHORT_MS ? short + 1 : 0
  if (short >= LOOP) {
    // it lets go as soon as it holds: stop asking on our own, a tap asks again
    say(NOTE.loose)
    return
  }
  if (visible()) void ask()
}

function hold() {
  if (holding()) return
  void ask()
}

function letGo() {
  const l = lock
  lock = null
  short = 0
  if (l && !l.released) {
    forget.add(l)
    void l.release().catch(() => {})
  }
}

export function setAwake(v: boolean) {
  on = v
  try {
    if (v) localStorage.setItem(KEY, '1')
    else localStorage.removeItem(KEY)
  } catch {
    /* a private window: until it closes */
  }
  if (v) hold()
  else {
    letGo()
    note = null
  }
  tell()
}

/** the microphone started or stopped: in case iOS stops honouring a lock it still calls held when its audio changes
 *  over, the screen's lock is taken afresh. The old one goes first: WebKit keeps one display lock under all of a
 *  page's locks (WakeLockManager.cpp), so a new lock taken beside the old one would change nothing. A page granted a
 *  lock once may ask again without a tap (webkit.org/b/255363); a refusal shows on the switch and a tap asks again. */
export function keepAwakeAgain() {
  if (!on) return
  const l = lock
  if (!l || l.released) return hold()
  lock = null
  forget.add(l)
  void l
    .release()
    .catch(() => {})
    .then(() => ask())
}

/** one plain line for the switch while it's on and nothing holds the screen, and why; null otherwise */
export const awakeNote = () => (on ? note : null)

if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', () => {
    short = 0
    hold()
  })
  // a tap or a key anywhere: WebKit grants a lock only inside one. A finger's tap counts as one only when it lifts
  // (pointerup; HTML's activation-triggering events), not as it lands. Capture, so a handler that stops it can't hide it.
  const tapped = () => {
    if (!on || holding()) return
    short = 0
    void ask(true)
  }
  document.addEventListener('pointerup', tapped, { capture: true, passive: true })
  document.addEventListener('keydown', tapped, { capture: true, passive: true })
  addEventListener('storage', (e: StorageEvent) => e.key === KEY && setAwake(e.newValue === '1'))
  hold()
}

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => void listeners.delete(l)
}
export const useAwake = () => useSyncExternalStore(subscribe, () => on, () => on)
export const useAwakeNote = () => useSyncExternalStore(subscribe, awakeNote, awakeNote)
