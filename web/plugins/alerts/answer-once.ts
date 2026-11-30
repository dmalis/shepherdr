// dmalis/shepherdr#657: a question card's answer reaches Shepherdr exactly once. As Stripe's idempotency keys and
// Slack's interactive messages: the question has one send id (answerKey, the same in every tab, place and reload);
// the service sends it at most once and refuses other words under it (service/send-once.ts), and says what went by it
// (send-state's `said`). The card asks the service, never its own memory, what became of it: sending, waiting for
// Shepherdr's turn, went in, or failed (Retry, the same id). Only a confirmed "went" lets the card take the hand-up
// back. One store for every card of the same question, so its tray row, its task's card and a side pane agree.
import { useEffect, useSyncExternalStore } from 'react'
import { act } from '@client/kernel.ts'
import { saidKey } from '@shared/said.ts'

/** the question's one send id: its lead wait and when it was handed up (never which answer: a second pick is refused) */
export const answerKey = (lead: string, at: number | string) => `hu-${lead}-${at}`.slice(0, 80)

/** what became of a question's answer. none: nothing went by its id; lost: this page's send got no answer back (it may
 *  or may not have gone: Retry with the same id finds out) */
export interface AnswerState {
  state: 'none' | 'sending' | 'waiting' | 'went' | 'failed' | 'lost'
  /** the fingerprint of the words that went (or go) by it: which answer it was */
  said?: string
  /** failed or lost: why, in short words */
  error?: string
}

/** how often a question whose answer is on its way is asked about (ms): the service's held line moves each second */
export const POLL = 3000
export const LOST = "Not confirmed: Shepherdr's answer didn't come back."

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
const set = (key: string, s: AnswerState) => {
  states.set(key, s)
  changed()
}
export const answerOf = (key: string): AnswerState => states.get(key) ?? { state: 'none' }
/** tests: a new page */
export function forgetAnswers() {
  states.clear()
  own.clear()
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
  const said = typeof s?.said === 'string' ? s.said : undefined
  const was = answerOf(key)
  const next: AnswerState =
    s?.state === 'went' || s?.state === 'waiting' || s?.state === 'sending'
      ? { state: s.state, said }
      : s?.state === 'failed'
        ? { state: 'failed', said, error: s.error || "It didn't reach Shepherdr." }
        : // unknown to the service: this page's own send on its way (not there yet) or that got no answer back stays
          // so (Retry), else nothing went
          (was.state === 'sending' && own.has(key)) || was.state === 'lost' || was.state === 'failed'
          ? was
          : { state: 'none' }
  set(key, next)
  return next
}

/** sends this answer by the question's id. -> what became of it (the service's refusal of other words is no failure:
 *  the answer that went is asked about and shown) */
export async function sendAnswer(key: string, send: { chat: string; text: string; replyTask: string }): Promise<AnswerState> {
  const said = saidKey(send.text)
  set(key, { state: 'sending', said })
  let r: { ok?: boolean; error?: string; waiting?: boolean; answered?: boolean }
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
  if (r?.ok !== true) {
    const no: AnswerState = { state: 'failed', said, error: r?.error || 'That did not work.' }
    set(key, no)
    return no
  }
  const s: AnswerState = { state: r.waiting ? 'waiting' : 'went', said }
  set(key, s)
  return s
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
