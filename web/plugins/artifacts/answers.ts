// Your answers from an artifact's page, and your Mark up notes, until their agent has them (dmalis/shepherdr#535,
// #381). The chat's outbox pattern (web/src/outbox.ts) for what a page sends: each shows under the page while it is on
// its way, held for its agent (on a question, or stopped: herdr-task keeps it and sends it once the agent is back),
// and once it went; one that never lands says Not sent, with Retry and Remove, as a chat's failed send does. Kept in
// this screen's storage across reloads, as the outbox is. A held one carries the mark its send gave, and the page asks
// after it (artifact-held) until it went or was dropped.
import { useSyncExternalStore } from 'react'
import { act, notice, registry } from '@client/kernel.ts'
import { SEND_TIMEOUT } from '@client/outbox.ts'

export interface Answer {
  /** this screen's own id for it */
  cid: string
  artifact: string
  place: string
  v: number
  /** say: the page's own answer (its postMessage); note: Mark up's */
  kind: 'say' | 'note'
  text: string
  spot?: { x: number; y: number }
  /** when Send (or Retry) was tapped */
  at: number
  /** the outbox's states (sending, sent, failed), and held: its agent can't take it yet, so it waits for it */
  state: 'sending' | 'sent' | 'held' | 'failed'
  /** held: why it waits, as herdr-artifact said ("its agent is waiting on a question, and …") */
  said?: string
  /** held: what the page asks after it by (none from an older herdr-artifact: it can only say it's held) */
  mark?: string
  /** sent: when it reached the agent, by this screen's clock */
  wentAt?: number
  /** failed: why */
  error?: string
}

const STORE = 'shepherdr.answers'
/** a Sent line shows this long after it went, then goes, as the chat's Sent mark moves on */
export const SHOW_SENT = 2 * 60_000
/** one still sending a reload ago, past the time a send waits for its answer: it may not have gone */
const KEEP_SENDING = SEND_TIMEOUT + 30_000
/** a held one is asked after this often while its page is open */
export const ASK_EVERY = 20_000
/** a screen keeps no answer longer than this (one held for a stopped task's next agent may wait longer: still held) */
const KEEP_OUT = 24 * 60 * 60_000
/** held, in plain words, when herdr-artifact said nothing more */
export const HELD = "it goes to the agent when it's back."
export const LOST = 'It never reached the agent.'
const MAY_NOT = 'It may not have gone through.'

/** the line an answer shows under the page: its state's word, and what follows it */
export function lineOf(a: Answer): { word: string; why?: string; tone: 'mute' | 'ok' | 'wait' | 'bad' } {
  if (a.state === 'sending') return { word: 'Sending…', tone: 'mute' }
  if (a.state === 'sent') return { word: 'Sent', why: 'its agent has it.', tone: 'ok' }
  if (a.state === 'held') return { word: 'Held', why: a.said?.trim() || HELD, tone: 'wait' }
  return { word: 'Not sent', why: a.error?.trim() || LOST, tone: 'bad' }
}

/** what the send's answer makes of it: { ok, held, said, mark } or { ok: false, error } */
export function afterSend(a: Answer, r: { ok?: boolean; error?: string; held?: boolean; said?: string; mark?: string }, now: number): Answer {
  if (r.ok === false) return { ...a, state: 'failed', error: r.error || 'That did not work.' }
  if (r.held) return { ...a, state: 'held', said: r.said || undefined, mark: r.mark || undefined, error: undefined }
  return { ...a, state: 'sent', wentAt: now, error: undefined }
}

/** what asking after a held one found: sent (it went), lost (dropped: Not sent, with Retry), held or not known (as is) */
export function afterAsk(a: Answer, state: string | undefined, now: number): Answer {
  if (a.state !== 'held') return a
  if (state === 'sent') return { ...a, state: 'sent', wentAt: now }
  if (state === 'lost') return { ...a, state: 'failed', error: LOST }
  return a
}

/** the list as it stands at `now`: a Sent one gone once it has shown long enough, any too old gone, one left sending
 *  by a reload (its answer never came) failed */
export function tidy(list: Answer[], now: number): Answer[] {
  let changed = false
  const out: Answer[] = []
  for (const a of list) {
    if (now - a.at > KEEP_OUT && a.state !== 'held') { changed = true; continue }
    if (a.state === 'sent' && now - (a.wentAt ?? a.at) > SHOW_SENT) { changed = true; continue }
    if (a.state === 'sending' && now - a.at > KEEP_SENDING) { changed = true; out.push({ ...a, state: 'failed', error: MAY_NOT }); continue }
    out.push(a)
  }
  return changed ? out : list
}

/** an artifact's answers to show, oldest first */
export const answersOf = (list: Answer[], artifact: string) => list.filter((a) => a.artifact === artifact)

/** the held ones that can be asked after, by artifact: { artifact: { place, marks } } */
export function toAsk(list: Answer[]): Map<string, { place: string; marks: string[] }> {
  const by = new Map<string, { place: string; marks: string[] }>()
  for (const a of list) {
    if (a.state !== 'held' || !a.mark) continue
    const g = by.get(a.artifact) ?? { place: a.place, marks: [] }
    g.marks.push(a.mark)
    by.set(a.artifact, g)
  }
  return by
}

/* ---------- this screen's list ---------- */

function load(): Answer[] {
  try {
    const v = JSON.parse(localStorage.getItem(STORE) ?? '[]')
    return Array.isArray(v) ? tidy(v.filter((a) => a && typeof a.cid === 'string' && typeof a.artifact === 'string'), Date.now()) : []
  } catch {
    return []
  }
}

let list: Answer[] = typeof localStorage === 'undefined' ? [] : load()
const subs = new Set<() => void>()

function put(next: Answer[]) {
  if (next === list) return
  list = next
  try {
    if (list.length) localStorage.setItem(STORE, JSON.stringify(list))
    else localStorage.removeItem(STORE)
  } catch { /* a full or private storage: it still shows here until a reload */ }
  for (const f of subs) f()
  plan()
}
const change = (cid: string, fn: (a: Answer) => Answer) => put(list.map((a) => (a.cid === cid ? fn(a) : a)))

export function useAnswers(artifact: string): Answer[] {
  const all = useSyncExternalStore((f) => (subs.add(f), () => subs.delete(f)), () => list, () => list)
  return answersOf(all, artifact)
}

/** the action that sends it */
const actionOf = (a: Answer) =>
  a.kind === 'note'
    ? { type: 'artifact-note', place: a.place, artifact: a.artifact, v: a.v, note: a.text, ...(a.spot ? { spot: a.spot } : {}) }
    : { type: 'artifact-say', place: a.place, artifact: a.artifact, v: a.v, text: a.text }

async function go(cid: string): Promise<Answer | undefined> {
  const a = list.find((x) => x.cid === cid)
  if (!a) return
  const action = actionOf(a)
  let r: { ok?: boolean; error?: string; held?: boolean; said?: string; mark?: string }
  try {
    r = await act(action, AbortSignal.timeout(SEND_TIMEOUT))
  } catch (e) {
    r = { ok: false, error: e instanceof Error && e.name === 'TimeoutError' ? MAY_NOT : e instanceof Error && e.message ? e.message : 'That did not work.' }
  }
  if (!list.some((x) => x.cid === cid)) return
  change(cid, (x) => afterSend(x, r, Date.now()))
  const now = list.find((x) => x.cid === cid)!
  if (now.state === 'failed') notice(`Not sent: ${now.error}`, { tone: 'error', act: registry.failAct?.(action) })
  else if (now.state === 'held') notice(`Held: ${lineOf(now).why}`)
  else notice('Sent to the agent that made it', { tone: 'ok' })
  return now
}

let n = 0
/** sends the person's answer or note to the agent that keeps the artifact; it shows under the page until it went.
 *  -> how it ended (failed: a note stays in its box to send again, so it isn't kept here) */
export async function sendAnswer(x: Pick<Answer, 'artifact' | 'place' | 'v' | 'kind' | 'text' | 'spot'>): Promise<Answer['state']> {
  const cid = `ans-${Date.now().toString(36)}-${(n++).toString(36)}`
  put([...list, { ...x, cid, at: Date.now(), state: 'sending' }])
  const done = await go(cid)
  if (done?.state === 'failed' && x.kind === 'note') put(list.filter((a) => a.cid !== cid))
  return done?.state ?? 'failed'
}

/** Retry: the same answer sent again */
export function retryAnswer(cid: string) {
  change(cid, (a) => ({ ...a, state: 'sending', at: Date.now(), error: undefined, mark: undefined, said: undefined }))
  void go(cid)
}

export const removeAnswer = (cid: string) => put(list.filter((a) => a.cid !== cid))

/** this screen's answers now, every artifact's */
export const allAnswers = () => list

/* ---------- asking after held ones, and tidying, only while there is something to do ---------- */

let timer: ReturnType<typeof setTimeout> | null = null
let asking = false

/** asks after the held ones now (the page came back into view; a test) */
export async function ask() {
  timer = null
  if (typeof document !== 'undefined' && document.hidden) return plan()
  asking = true
  try {
    for (const [artifact, { place, marks }] of toAsk(list)) {
      try {
        const r = await act<{ ok?: boolean; marks?: Record<string, string> }>({ type: 'artifact-held', place, artifact, marks })
        if (r.ok === false || !r.marks) continue
        const now = Date.now()
        const went = list.filter((a) => a.artifact === artifact && a.mark && r.marks![a.mark] === 'sent' && a.state === 'held')
        put(list.map((a) => (a.artifact === artifact && a.mark ? afterAsk(a, r.marks![a.mark], now) : a)))
        if (went.length) notice(went.length === 1 ? 'Your held answer reached its agent' : `${went.length} held answers reached their agent`, { tone: 'ok' })
      } catch { /* the link is down: asked again next time */ }
    }
  } finally {
    asking = false
  }
  put(tidy(list, Date.now()))
  plan()
}

function plan() {
  if (timer || asking || typeof window === 'undefined') return
  const now = Date.now()
  const held = list.some((a) => a.state === 'held' && a.mark)
  const sent = list.filter((a) => a.state === 'sent').map((a) => (a.wentAt ?? a.at) + SHOW_SENT - now)
  const wait = Math.min(held ? ASK_EVERY : Infinity, ...sent.map((t) => Math.max(1000, t + 50)))
  if (wait === Infinity) return
  timer = setTimeout(() => void ask(), wait)
}

if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', () => {
    if (document.hidden || !list.some((a) => a.state === 'held' && a.mark)) return
    if (timer) clearTimeout(timer)
    timer = null
    void ask()
  })
  plan()
}
