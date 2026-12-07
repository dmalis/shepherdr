import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import { typedAskOf } from '../../../service/typed-ask.ts'
import { allQuestions } from '@shared/open-questions.ts'
import type { Snapshot, Task } from '@shared/types.ts'
import { LANDING_HOW, LandingAnswer, landingWords, landRun } from './landing-answer.tsx'

// dmalis/shepherdr#799: a landing decision is its Assistant's (one quiet line), its deadline passing or not (#883: late
// then, a stall). With its Assistant not running it is the person's card with the same choices the Assistant had,
// answered straight on the task's wait (--land), never drafted to the stopped Assistant (VISION promise 6).
const T0 = Date.now() - 60_000
const CHOICES = ['Merge', 'Merge and file a follow-up', 'One targeted fix']
// the task list's `ask` as shepherdr-task's landing.request writes it
const raw = {
  id: 'bd11aa', q: '"Doc links": review isn\'t fully green on e96b609. Decide its landing.', choices: CHOICES, at: T0, by: 'herdr',
  first: T0, deadline: T0 + 600_000, landing: 'e96b609', landing_base: 'a1b2c3d', review: 'landing',
}
const task = (ask = typedAskOf(raw, true)) => ({
  id: 'AGEN-11', name: 'Doc links', place: 'agen', status: 'need', agent: { chat: 'AGEN-11/worker' },
  wait: { id: 'bd11aa', gen: 1, kind: 'reply', first: T0, deadline: T0 + 600_000 }, ...(ask ? { typedAsk: ask } : {}),
}) as unknown as Task
const snap = (t: Task, shepherdr = 'running') => ({
  places: [{ id: 'agen', name: 'agen', chat: 'agen/assistant', shepherdr }], tasks: [t], alerts: [],
  needs: [{ id: 'reply', chat: 'AGEN-11/worker', place: 'agen', task: 'AGEN-11', at: T0, assistantFirst: true }],
}) as unknown as Snapshot

test("the landing decision reaches the app as the task's typed ask, with its choices; Herdr's other asks don't", () => {
  expect(typedAskOf(raw, true)).toEqual({ id: 'bd11aa', q: raw.q, choices: CHOICES, first: T0, deadline: T0 + 600_000, landing: true })
  // a review used up (review_decide's ask) keeps only its hand-up card and the Assistant
  expect(typedAskOf({ ...raw, review: 'review_rounds', landing: undefined }, true)).toBeUndefined()
  expect(typedAskOf({ ...raw, review: undefined }, true)).toBeUndefined()
  // answered, or its task not open, as before
  expect(typedAskOf({ ...raw, outcome: 'merge' }, true)).toBeUndefined()
  expect(typedAskOf(raw, false)).toBeUndefined()
})

test("before its deadline it is the Assistant's: no card of the person's", () => {
  expect(allQuestions(snap(task()), T0 + 60_000)).toEqual([])
})

/** its choices, the decision card's rows (ui-rebuild.md slice 1): each one's words */
const chips = (html: string) => [...html.matchAll(/<button type="button" class="dc-opt[^"]*"[^>]*>(?:(?!<\/button>).)*?<span class="dc-l">([^<]*)</g)].map((m) => m[1])

test("with its Assistant not running it is the person's card, with the Assistant's choices, answered straight on the task's wait", () => {
  // past its deadline it is still the Assistant's (#883)
  expect(allQuestions(snap(task()), T0 + 600_000)).toEqual([])
  const down = snap(task(), 'stopped')
  const qs = allQuestions(down, T0 + 600_000)
  expect(qs).toHaveLength(1)
  expect(qs[0]).toMatchObject({ kind: 'typed', tasks: ['AGEN-11'], typed: { id: 'bd11aa', choices: CHOICES, landing: true } })
  const html = renderToStaticMarkup(<LandingAnswer snap={down} task="AGEN-11" wait={qs[0].typed!.id} choices={qs[0].typed!.choices!} />)
  expect(chips(html)).toEqual(CHOICES)
  expect(html).toContain('Your pick goes straight to Doc links.')
  expect(html).not.toContain('Assistant')
})

test("#883: a pick with its Assistant stopped answers the task's wait itself (task-land: answer --land), never a draft to the Assistant", async () => {
  const sent: unknown[] = []
  const was = globalThis.fetch
  globalThis.fetch = (async (_url: string, init: RequestInit) => {
    sent.push(JSON.parse(String(init.body)))
    return new Response(JSON.stringify({ ok: true }))
  }) as typeof fetch
  try {
    const t = { id: 'AGEN-11' }
    expect(await landRun(t, 'bd11aa', 'merge')()).toBeNull()
    expect(await landRun(t, 'bd11aa', 'fix', 'Round the refund down, not up')()).toBeNull()
  } finally { globalThis.fetch = was }
  expect(sent).toEqual([
    { type: 'task-land', chat: 'AGEN-11/worker', wait: 'bd11aa', how: 'merge' },
    { type: 'task-land', chat: 'AGEN-11/worker', wait: 'bd11aa', how: 'fix', words: 'Round the refund down, not up' },
  ])
  // the choices' answers are shepherdr-task's own (landing.ANSWERS: --land merge, follow-up, fix, hold)
  const py = readFileSync(new URL('../../../mods/tasks/bin/shepherdr_task/landing.py', import.meta.url), 'utf8')
  expect(py).toContain('ANSWERS = {"merge": "Merge", "follow_up": "Merge and file a follow-up", "fix": "One targeted fix", "hold": "Put it on hold"}')
})

test("with its Assistant running (a kept row of the person's) a pick drafts the answer in Shepherdr's box", () => {
  const html = renderToStaticMarkup(<LandingAnswer snap={snap(task())} task="AGEN-11" wait="bd11aa" choices={CHOICES} />)
  expect(chips(html)).toEqual(CHOICES)
  expect(html).toContain('send it to Shepherdr in agen')
  expect(html).not.toContain('Assistant')
  // a tap drafts the answer in Shepherdr's box, naming the task, for the person to finish and send
  expect(landingWords({ id: 'AGEN-11', name: 'Doc links' }, 'One targeted fix')).toBe('AGEN-11 Doc links, landing: One targeted fix. ')
})

test("the pinned bar's typed answer gives a landing its card, with its wait (bar-panel.tsx)", () => {
  const src = readFileSync(new URL('./bar-panel.tsx', import.meta.url), 'utf8')
  expect(src).toContain("import { LandingAnswer, landingPlace } from './landing-answer.tsx'")
  expect(src).toContain('if (q.typed?.landing && picks?.length && landingPlace(snap, q.tasks[0])) return <LandingAnswer snap={snap} task={q.tasks[0]} wait={q.typed.id} choices={picks} card={{ id: q.id, title: q.what, who: t?.name, since: q.since }} />')
})

// review round 3: the pinned bar's own routing (bar-panel.tsx Answer, with the real cards it is given), so a question that reaches
// the person some other way (a hand-up made before its Assistant stopped) can't route around the direct answer
const { Answer } = await import('./bar-panel.tsx')
const { QuestionCard } = await import('./cards.tsx')
const { HandUpCard, handUpOf } = await import('@plugins/alerts/hand-up.tsx')
const opened = (s: Snapshot) => {
  const q = allQuestions(s, T0 + 600_000)
  expect(q).toHaveLength(1)
  return renderToStaticMarkup(<Answer snap={s} q={q[0]} thread={{ chat: 'agen/assistant', place: 'agen' } as never} parts={{ QuestionCard, HandUpCard, handUpOf }} />)
}
const direct = (html: string) => [...html.matchAll(/data-land="bd11aa ([^"]*)"/g)].map((m) => m[1])

test("#883 round 3: the pinned bar opens a stopped Assistant's landing decision on its direct answer, typed or handed up", () => {
  // its typed ask, the person's because no Shepherdr runs
  const typed = opened(snap(task(), 'stopped'))
  expect(direct(typed)).toEqual(CHOICES)
  expect(typed).toContain('Your pick goes straight to Doc links.')
  // handed up (shepherdr-task alert) before its Assistant stopped: its hand-up card, answered the same way
  const t = task()
  ;(t as any).wait = { ...(t as any).wait, up: { at: T0 + 1000, what: 'Doc links: merge, follow-up or one fix?', lead: 'bd11aa', choices: ['Merge it', 'Fix first'] } }
  const up = opened(snap(t, 'stopped'))
  expect(up).toContain('data-card="handup:bd11aa"')
  expect(direct(up)).toEqual(CHOICES)
  expect(up).toContain('Your pick goes straight to Doc links.')
  expect(up).not.toContain('Fix first')
  // with its Assistant running the hand-up card is as before: its own choices, sent to Shepherdr
  const running = opened(snap(t))
  expect(direct(running)).toEqual([])
  expect(running).toContain('Fix first')
})

test("#883's follow-up: answered on its card but its question not taken back, the card keeps the saved pick and its Retry", async () => {
  // the next read after the answer was saved: its typed ask is answered (gone), its hand-up still up, the decision saved
  const t = task(null as never)
  ;(t as any).wait = { ...(t as any).wait, up: { at: T0 + 1000, what: 'Doc links: merge, follow-up or one fix?', lead: 'bd11aa', choices: ['Merge it', 'Fix first'] } }
  ;(t as any).landed = { wait: 'bd11aa', how: 'hold' }
  for (const shepherdr of ['stopped', 'running']) {
    const html = opened(snap(t, shepherdr))
    expect(html).toContain('data-card="handup:bd11aa"')
    // the pick saved, marked; never the generic answers again (a second answer, or words to Shepherdr's chat)
    expect(html).toMatch(/<button type="button" class="dc-opt on" disabled=""[^>]*aria-pressed="true"[^>]*>(?:(?!<\/button>).)*?<span class="dc-l">Put it on hold</)
    expect(html).toContain('“Put it on hold” is saved, but its question wasn’t taken back.')
    expect(html).toMatch(/>Retry<\/button>/)
    expect(html).not.toContain('Or answer in your own words')
    expect(html).not.toContain('Fix first')
    expect(direct(html)).toEqual([])
  }
  // Retry: the saved choice again, with no words (they are saved with it), so only what is left is done
  const sent: unknown[] = []
  const was = globalThis.fetch
  globalThis.fetch = (async (_url: string, init: RequestInit) => (sent.push(JSON.parse(String(init.body))), new Response('{"ok":true}'))) as typeof fetch
  try { expect(await landRun({ id: 'AGEN-11' }, 'bd11aa', 'hold', undefined, true)()).toBeNull() } finally { globalThis.fetch = was }
  expect(sent).toEqual([{ type: 'task-land', chat: 'AGEN-11/worker', wait: 'bd11aa', how: 'hold', again: true }])
})

test("#1173: the follow-up choice says what it does: a Found row on the Feedback page, filed on the person's yes", () => {
  const { changes } = LANDING_HOW['Merge and file a follow-up']!
  expect(changes).toContain('goes to the Feedback page as a follow-up, filed once you say yes there')
  expect(changes).not.toContain('is filed as a follow-up')
})
