// Your answers from an artifact's page, and your Mark up notes, until their agent has them (dmalis/shepherdr#535,
// #381). The chat's outbox pattern (web/src/outbox.ts) for what a page sends: each shows under the page while it is on
// its way, held for its agent (on a question, or stopped: shepherdr-task keeps it and sends it once the agent is back),
// and once it went; one that never lands says Not sent, with Retry and Remove, as a chat's failed send does. Kept in
// this screen's storage across reloads, as the outbox is, and shared by its tabs (each change is written by its id). A
// held one carries the mark its send gave, and the page asks after it (artifact-held) on the machine it went to, until
// it went or was dropped. Each send carries its own id (cid), so a Retry after an answer that was lost on the way
// gets the first send's result instead of sending it twice, as the chat's send does.
import { useSyncExternalStore } from 'react'
import { act, notice, registry } from '@client/kernel.ts'
import { SEND_TIMEOUT } from '@client/outbox.ts'

export interface Answer {
  /** this screen's own id for it */
  cid: string
  /** this send's id: the same on a Retry of one whose answer never came (the service sends it once); a new one once it
   *  was dropped, so it is sent again */
  sid?: string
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
  /** held: why it waits, as shepherdr-artifact said ("its agent is waiting on a question, and …") */
  said?: string
  /** held: what the page asks after it by (none from an older shepherdr-artifact: it can only say it's held) */
  mark?: string
  /** the machine it went to (none: the service's own), asked there after it even once that machine is out of reach */
  machine?: string
  /** sent: when it reached the agent, by this screen's clock */
  wentAt?: number
  /** failed: why */
  error?: string
  /** failed: it was dropped after it was held, so a Retry sends it anew */
  lost?: boolean
}

const STORE = 'shepherdr.answers'
/** a Sent line shows this long after it went, then goes, as the chat's Sent mark moves on */
export const SHOW_SENT = 2 * 60_000
/** one still sending this long after it was sent: its answer never came (a reload, a closed tab), so it may not have
 *  gone; Not sent, with a Retry that can't send it twice */
export const KEEP_SENDING = SEND_TIMEOUT + 30_000
/** a held one is asked after this often while its page is open */
export const ASK_EVERY = 20_000
/** a screen keeps no answer longer than this (one held for a stopped task's next agent may wait longer: still held,
 *  unless this page can't follow it, as from an older shepherdr-artifact) */
const KEEP_OUT = 24 * 60 * 60_000
/** held, in plain words, when shepherdr-artifact said nothing more */
export const HELD = "it goes to the agent when it's back."
export const LOST = 'It never reached the agent.'
const MAY_NOT = 'It may not have gone through.'
/** held by an older shepherdr-artifact: nothing to ask after it by */
export const UNFOLLOWED = "Its machine can't say when it goes."

/** the line an answer shows under the page: its state's word, and what follows it */
export function lineOf(a: Answer): { word: string; why?: string; tone: 'mute' | 'ok' | 'wait' | 'bad' } {
  if (a.state === 'sending') return { word: 'Sending…', tone: 'mute' }
  if (a.state === 'sent') return { word: 'Sent', why: 'its agent has it.', tone: 'ok' }
  if (a.state === 'held') return { word: 'Held', why: `${a.said?.trim() || HELD}${a.mark ? '' : ` ${UNFOLLOWED}`}`, tone: 'wait' }
  return { word: 'Not sent', why: a.error?.trim() || LOST, tone: 'bad' }
}

/** what the send's answer makes of it: { ok, held, said, mark, machine } or { ok: false, error } */
export function afterSend(a: Answer, r: { ok?: boolean; error?: string; held?: boolean; said?: string; mark?: string; machine?: string }, now: number): Answer {
  if (r.ok === false) return { ...a, state: 'failed', error: r.error || 'That did not work.' }
  const machine = typeof r.machine === 'string' && r.machine ? r.machine : undefined
  if (r.held) return { ...a, state: 'held', said: r.said || undefined, mark: r.mark || undefined, machine, error: undefined, lost: undefined }
  return { ...a, state: 'sent', wentAt: now, error: undefined, lost: undefined }
}

/** what asking after a held one found: sent (it went), lost (dropped: Not sent, with Retry), held or not known (as is) */
export function afterAsk(a: Answer, state: string | undefined, now: number): Answer {
  if (a.state !== 'held') return a
  if (state === 'sent') return { ...a, state: 'sent', wentAt: now }
  if (state === 'lost') return { ...a, state: 'failed', error: LOST, lost: true }
  return a
}

/** the list as it stands at `now`: a Sent one gone once it has shown long enough, any too old gone (a held one only
 *  when this page can't follow it), one still sending past its time Not sent */
export function tidy(list: Answer[], now: number): Answer[] {
  let changed = false
  const out: Answer[] = []
  for (const a of list) {
    if (now - a.at > KEEP_OUT && (a.state !== 'held' || !a.mark)) { changed = true; continue }
    if (a.state === 'sent' && now - (a.wentAt ?? a.at) > SHOW_SENT) { changed = true; continue }
    if (a.state === 'sending' && now - a.at > KEEP_SENDING) { changed = true; out.push({ ...a, state: 'failed', error: MAY_NOT }); continue }
    out.push(a)
  }
  return changed ? out : list
}

/** an artifact's answers to show, oldest first */
export const answersOf = (list: Answer[], artifact: string) => list.filter((a) => a.artifact === artifact)

/** the held ones that can be asked after, by artifact and the machine each went to:
 *  [{ artifact, place, machine?, marks }] */
export function toAsk(list: Answer[]): { artifact: string; place: string; machine?: string; marks: string[] }[] {
  const by = new Map<string, { artifact: string; place: string; machine?: string; marks: string[] }>()
  for (const a of list) {
    if (a.state !== 'held' || !a.mark) continue
    const k = `${a.artifact}\0${a.machine ?? ''}`
    const g = by.get(k) ?? { artifact: a.artifact, place: a.place, ...(a.machine ? { machine: a.machine } : {}), marks: [] }
    g.marks.push(a.mark)
    by.set(k, g)
  }
  return [...by.values()]
}

/** the list written back with one change, by id: `mine` replaces (or adds) the ones with those ids, `gone` removes,
 *  and every other entry stays as `stored` has it (another tab's) */
export function merged(stored: Answer[], mine: Answer[], gone: string[] = []): Answer[] {
  const ids = new Set(mine.map((a) => a.cid))
  const out = stored.filter((a) => !ids.has(a.cid) && !gone.includes(a.cid))
  const at = new Map(stored.map((a, n) => [a.cid, n]))
  // in the order they were sent: an entry already there keeps its place
  for (const a of mine) out.push(a)
  return out.sort((p, q) => (at.get(p.cid) ?? Infinity) - (at.get(q.cid) ?? Infinity) || p.at - q.at)
}

/* ---------- this screen's list, shared by its tabs ---------- */

const valid = (v: unknown): Answer[] =>
  Array.isArray(v) ? v.filter((a) => a && typeof a.cid === 'string' && typeof a.artifact === 'string') : []

/** what storage has now; null: none to read (no storage, or it refused) */
function stored(): Answer[] | null {
  try {
    if (typeof localStorage === 'undefined') return null
    return valid(JSON.parse(localStorage.getItem(STORE) ?? '[]'))
  } catch {
    return null
  }
}

let list: Answer[] = stored() ?? []
const subs = new Set<() => void>()
const tell = () => { for (const f of subs) f() }

/** writes these entries (by id) over what storage has now, so another tab's stay */
function write(mine: Answer[], gone: string[] = []) {
  const base = stored() ?? list
  const next = merged(base, mine, gone)
  list = next
  try {
    if (next.length) localStorage.setItem(STORE, JSON.stringify(next))
    else localStorage.removeItem(STORE)
  } catch { /* a full or private storage: it still shows here until a reload */ }
  tell()
  plan()
}
const one = (cid: string) => list.find((a) => a.cid === cid)
function change(cid: string, fn: (a: Answer) => Answer) {
  const a = (stored() ?? list).find((x) => x.cid === cid) ?? one(cid)
  if (a) write([fn(a)])
}

export function useAnswers(artifact: string): Answer[] {
  const all = useSyncExternalStore((f) => (subs.add(f), () => subs.delete(f)), () => list, () => list)
  return answersOf(all, artifact)
}

/** the action that sends it, with this send's id */
const actionOf = (a: Answer) => {
  const cid = a.sid ?? a.cid
  return a.kind === 'note'
    ? { type: 'artifact-note', place: a.place, artifact: a.artifact, v: a.v, note: a.text, ...(a.spot ? { spot: a.spot } : {}), cid }
    : { type: 'artifact-say', place: a.place, artifact: a.artifact, v: a.v, text: a.text, cid }
}

async function go(cid: string): Promise<Answer | undefined> {
  const a = one(cid)
  if (!a) return
  const action = actionOf(a)
  let r: { ok?: boolean; error?: string; held?: boolean; said?: string; mark?: string; machine?: string }
  try {
    r = await act(action, AbortSignal.timeout(SEND_TIMEOUT))
  } catch (e) {
    r = { ok: false, error: e instanceof Error && e.name === 'TimeoutError' ? MAY_NOT : e instanceof Error && e.message ? e.message : 'That did not work.' }
  }
  if (!(stored() ?? list).some((x) => x.cid === cid)) return
  change(cid, (x) => afterSend(x, r, Date.now()))
  const now = one(cid)!
  if (now.state === 'failed') notice(`Not sent: ${now.error}`, { tone: 'error', act: registry.failAct?.(action) })
  else if (now.state === 'held') notice(`Held: ${lineOf(now).why}`)
  else notice('Sent to the agent that made it', { tone: 'ok' })
  return now
}

let n = 0
const newId = () => `ans-${Date.now().toString(36)}-${(n++).toString(36)}-${Math.random().toString(36).slice(2, 8)}`

/** sends the person's answer or note to the agent that keeps the artifact; it shows under the page until it went.
 *  -> how it ended (failed: a note stays in its box to send again, so it isn't kept here) */
export async function sendAnswer(x: Pick<Answer, 'artifact' | 'place' | 'v' | 'kind' | 'text' | 'spot'>): Promise<Answer['state']> {
  const cid = newId()
  write([{ ...x, cid, sid: cid, at: Date.now(), state: 'sending' }])
  const done = await go(cid)
  if (done?.state === 'failed' && x.kind === 'note') write([], [cid])
  return done?.state ?? 'failed'
}

/** Retry: the same answer sent again; with the same send id unless it was dropped after it was held (the service
 *  then answers with the first send's result if that one went) */
export function retryAnswer(cid: string) {
  change(cid, (a) => ({ ...a, sid: a.lost ? newId() : a.sid ?? a.cid, state: 'sending', at: Date.now(), error: undefined, lost: undefined, mark: undefined, said: undefined }))
  void go(cid)
}

export const removeAnswer = (cid: string) => write([], [cid])

/** this screen's answers now, every artifact's */
export const allAnswers = () => list

/* ---------- asking after held ones, and tidying, only while there is something to do ---------- */

let timer: ReturnType<typeof setTimeout> | null = null
let asking = false

/** asks after the held ones now, and tidies (the page came back into view; a timer; a test) */
export async function ask() {
  timer = null
  if (typeof document !== 'undefined' && document.hidden) return plan()
  asking = true
  try {
    for (const { artifact, place, machine, marks } of toAsk(list)) {
      try {
        const r = await act<{ ok?: boolean; marks?: Record<string, string> }>({ type: 'artifact-held', place, artifact, marks, ...(machine ? { machine } : {}) })
        // not asked (its machine is out of reach): each stays as it last was
        if (r.ok === false || !r.marks) continue
        const now = Date.now()
        const mine = (stored() ?? list).filter((a) => a.state === 'held' && a.mark && marks.includes(a.mark) && a.artifact === artifact)
        const after = mine.map((a) => afterAsk(a, r.marks![a.mark!], now)).filter((a, i) => a !== mine[i])
        if (after.length) write(after)
        const went = after.filter((a) => a.state === 'sent').length
        if (went) notice(went === 1 ? 'Your held answer reached its agent' : `${went} held answers reached their agent`, { tone: 'ok' })
      } catch { /* the link is down: asked again next time */ }
    }
  } finally {
    asking = false
  }
  tidyNow()
  plan()
}

/** tidies what storage has now, writing back only what changed */
function tidyNow() {
  const base = stored() ?? list
  const next = tidy(base, Date.now())
  if (next === base) {
    if (base !== list) { list = base; tell() }
    return
  }
  const kept = new Set(next.map((a) => a.cid))
  write(next.filter((a) => !base.includes(a)), base.filter((a) => !kept.has(a.cid)).map((a) => a.cid))
}

/** the next time something is due: a held one asked after, a Sent one gone, one left sending past its time Not sent */
export function nextDue(list: Answer[], now: number): number {
  const held = list.some((a) => a.state === 'held' && a.mark)
  const due = list.flatMap((a) =>
    a.state === 'sent' ? [(a.wentAt ?? a.at) + SHOW_SENT] : a.state === 'sending' ? [a.at + KEEP_SENDING] : [])
  return Math.min(held ? ASK_EVERY : Infinity, ...due.map((t) => Math.max(1000, t - now + 50)))
}

function plan() {
  if (timer || asking || typeof window === 'undefined') return
  const wait = nextDue(list, Date.now())
  if (wait === Infinity) return
  timer = setTimeout(() => void ask(), wait)
}

if (typeof window !== 'undefined') {
  // another tab changed the list: show it here too
  window.addEventListener('storage', (e) => {
    if (e.key !== STORE && e.key !== null) return
    list = stored() ?? list
    tell()
    plan()
  })
}
if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) return
    if (timer) clearTimeout(timer)
    timer = null
    void ask()
  })
  // one left sending by a reload, past its time, is Not sent now; one not yet past it is when it is (plan)
  tidyNow()
  plan()
}
