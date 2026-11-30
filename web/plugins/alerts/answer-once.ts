// dmalis/shepherdr#657: a question card's answer reaches Shepherdr exactly once. As Stripe's idempotency keys and
// Slack's interactive messages: the question has one send id (answerKey, the same in every tab, place and reload);
// the service sends it at most once and refuses other words under it (service/send-once.ts), and says what went by it
// (send-state's `said`). The card asks the service, never its own memory, what became of it: sending, waiting for
// Shepherdr's turn, went in, or failed (Retry, the same id). Only a confirmed "went" lets the card take the hand-up
// back. One store for every card of the same question, so its tray row, its task's card and a side pane agree.
import { useEffect, useSyncExternalStore } from 'react'
import { act } from '@client/kernel.ts'
import { answerKey, saidKey } from '@shared/said.ts'

export { answerKey } from '@shared/said.ts'
/** the send id of the question a card shows (its hand-up): the same from every task the question holds */
export const questionKey = (u: { lead: string }) => answerKey(u.lead)

/** what became of a question's answer. none: nothing went by its id; lost: this page's send got no answer back (it may
 *  or may not have gone: Retry with the same id finds out) */
export interface AnswerState {
  state: 'none' | 'sending' | 'waiting' | 'went' | 'failed' | 'lost'
  /** the fingerprint of the words that went (or go) by it: which answer it was */
  said?: string
  /** failed or lost: why, in short words */
  error?: string
  /** lost: Shepherdr was typing it when it restarted, and nothing proves whether it went in: Retry would send nothing
   *  (dmalis/shepherdr#657), so the card offers none */
  unsure?: boolean
}

/** how often a question whose answer is on its way is asked about (ms): the service's held line moves each second */
export const POLL = 3000
export const LOST = "Shepherdr's answer didn't come back. Retry never sends it twice."
/** dmalis/shepherdr#657: it was being typed when Shepherdr restarted, and how that ended isn't known */
export const UNSURE = 'Shepherdr restarted while it went in, so it can’t tell whether it arrived. Look in Shepherdr’s chat before you answer again.'

type Ask = typeof act
let ask: Ask = act
/** tests: the page's link to the service */
export const useAsk = (a: Ask) => void (ask = a)

const states = new Map<string, AnswerState>()
/** questions this page is sending an answer for right now (not at the service yet, maybe) */
const own = new Set<string>()
const listeners = new Set<() => void>()
let version = 0
const changed = () => {
  version++
  for (const l of listeners) l()
}
/** what this device last knew of each question's answer, across reloads (a day): an answer the service no longer
 *  knows (a restart, its day-long record gone) is never offered again as if nothing went */
const KEPT = 'shepherdr.handups'
type Kept = Record<string, { state: AnswerState['state']; said?: string; at: number }>
function kept(): Kept {
  try {
    return JSON.parse(globalThis.localStorage?.getItem(KEPT) || '{}') as Kept
  } catch {
    return {}
  }
}
function keep(key: string, s: AnswerState) {
  try {
    const all = kept()
    for (const [k, v] of Object.entries(all)) if (Date.now() - v.at > 86_400_000) delete all[k]
    if (s.state === 'none') delete all[key]
    else all[key] = { state: s.state, ...(s.said ? { said: s.said } : {}), at: Date.now() }
    globalThis.localStorage?.setItem(KEPT, JSON.stringify(all))
  } catch {}
}
const set = (key: string, s: AnswerState) => {
  states.set(key, s)
  keep(key, s)
  changed()
}
export const answerOf = (key: string): AnswerState => states.get(key) ?? { state: 'none' }
/** tests: a new page */
export function forgetAnswers(device = false) {
  states.clear()
  own.clear()
  if (device)
    try {
      globalThis.localStorage?.removeItem(KEPT)
    } catch {}
  changed()
}

type Said = { state?: string; said?: string; error?: string }
/** asks the service what became of the answer by this id; a lost link changes nothing (asked again next time) */
export async function checkAnswer(key: string): Promise<AnswerState> {
  let s: Said
  try {
    s = await ask<Said>({ type: 'send-state', cid: key })
  } catch {
    return answerOf(key)
  }
  // this page's own word, else this device's from before a reload
  const k = kept()[key]
  const was = states.get(key) ?? (k ? { state: k.state, said: k.said } : answerOf(key))
  // the answer it was: the service's word, else the one this page tried (a failure keeps its choice and Retry)
  const said = typeof s?.said === 'string' ? s.said : was.said
  const next: AnswerState =
    s?.state === 'unsure'
      ? { state: 'lost', said, error: UNSURE, unsure: true }
      : s?.state === 'went' || s?.state === 'waiting' || s?.state === 'sending'
      ? { state: s.state, said }
      : s?.state === 'failed'
        ? { state: 'failed', said, error: s.error || "It didn't reach Shepherdr." }
        : // unknown to the service: this page's own send on its way (not there yet) or that got no answer back stays
          // so (Retry); one it said was on its way or waiting and then lost (a restart) is not confirmed (Retry, the
          // same id); else nothing went
          // (one it said went in stays so: asked again, the service refuses any other answer only for a day)
          (was.state === 'sending' && own.has(key)) || was.state === 'lost' || was.state === 'failed' || was.state === 'went'
          ? { ...was, ...(was.state === 'failed' && !was.error ? { error: "It didn't reach Shepherdr." } : {}), ...(was.state === 'lost' && !was.error ? { error: LOST } : {}) }
          : was.state === 'sending' || was.state === 'waiting'
            ? { state: 'lost', said, error: LOST }
            : { state: 'none' }
  set(key, next)
  return next
}

/** sends this answer by the question's id. -> what became of it (the service's refusal of other words is no failure:
 *  the answer that went is asked about and shown) */
export async function sendAnswer(key: string, send: { chat: string; text: string; replyTask: string }): Promise<AnswerState> {
  const said = saidKey(send.text)
  set(key, { state: 'sending', said })
  let r: { ok?: boolean; error?: string; waiting?: boolean; answered?: boolean; unsure?: boolean }
  own.add(key)
  try {
    r = await ask({ type: 'send', chat: send.chat, text: send.text, replyTask: send.replyTask, human: true, cid: key })
  } catch {
    // it may have gone: Retry sends the same id, which the service never sends twice
    const lost: AnswerState = { state: 'lost', said, error: LOST }
    set(key, lost)
    return lost
  } finally {
    own.delete(key)
  }
  // another answer went by this id first (another tab, an older pick): that one shows
  if (r?.answered) return checkAnswer(key)
  // typed before a restart, its end unknown: nothing was sent, nothing is confirmed
  if (r?.unsure) {
    const no: AnswerState = { state: 'lost', said, error: UNSURE, unsure: true }
    set(key, no)
    return no
  }
  if (r?.ok !== true) {
    const no: AnswerState = { state: 'failed', said, error: r?.error || 'That did not work.' }
    set(key, no)
    return no
  }
  const s: AnswerState = { state: r.waiting ? 'waiting' : 'went', said }
  set(key, s)
  return s
}

/** dmalis/shepherdr#657, vision promise 6: no Shepherdr runs in the question's space, so the answer goes straight to
 *  each task's wait as Shepherdr would give it (herdr-task answer: one per wait, kept for its worker; one answered
 *  already is so), and only then is the hand-up taken back: a stop in between leaves the question up, never answered
 *  unseen. -> null, or why not */
export async function answerTasks(waits: { task: string; wait: string }[], lead: string, text: string, settle = true): Promise<string | null> {
  const no = (e: unknown) => ({ ok: false, error: e instanceof Error ? e.message : '' })
  for (const w of waits) {
    const r = await ask<{ ok?: boolean; error?: string }>({ type: 'task-answer', chat: `${w.task}/worker`, wait: w.wait, text }).catch(no)
    if (r?.ok === false && !/answered already/i.test(r.error ?? '')) return r.error || 'It didn’t reach the task.'
  }
  // (one Shepherdr took back already has nothing to take back)
  if (settle) for (const w of waits) {
    const r = await ask<{ ok?: boolean; error?: string }>({ type: 'task-handup-settled', chat: `${w.task}/worker`, wait: lead }).catch(no)
    if (r?.ok === false) return r.error || 'It reached the task, but its card wasn’t taken back.'
  }
  return null
}

/** which of these answers went (or goes) by the question's id, by its words; -1: none of them */
export const pickedOf = (s: AnswerState, texts: string[]) => (s.said ? texts.findIndex((t) => saidKey(t) === s.said) : -1)

/** a question's answer as the service knows it: asked once when its card shows, then while it is on its way */
export function useAnswer(key: string | null): AnswerState {
  useSyncExternalStore(
    (l) => {
      listeners.add(l)
      return () => void listeners.delete(l)
    },
    () => version,
    () => version,
  )
  useEffect(() => {
    if (!key) return
    void checkAnswer(key)
    const t = setInterval(() => {
      const s = answerOf(key).state
      if (s === 'sending' || s === 'waiting') void checkAnswer(key)
    }, POLL)
    return () => clearInterval(t)
  }, [key])
  return key ? answerOf(key) : { state: 'none' }
}
