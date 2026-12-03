import { expect, test } from 'bun:test'
import { newsWords } from '../../../core/chat-view.js'
import { TIER_WORDS } from '@shared/needs-words.ts'
import { lineKey } from '@shared/chat-lines.ts'
import { cardsFrom } from './hold.ts'
import { newsRow, queueLined } from './news.ts'

const LONG = 'The proof was listed under the scratchpad folder, so ready said there was no such artifact for the task. '.repeat(2)
const REPORT = "shepherdr-artifact publish registers a proof under the shell's cwd · Goal: publish a proof. Tried: ran it. Fix: use the task's folder."
const said = (event: string, text: string, title = 'Research') => {
  const w = newsWords({ ref: 'SHOP-2', event, text }, { title })
  return { task: 'SHOP-2', ref: 'SHOP-2', event, ...w }
}

test("a feedback report is one quiet row naming its task, opening to the report, never the report as words", () => {
  expect(newsRow(said('feedback', `"Research" feedback: ${REPORT}`), 'Research')).toEqual({ label: 'Feedback noted from Research', body: REPORT })
  // an older line without the title, and a task the app doesn't know: still the row, named by its key
  expect(newsRow(said('feedback', `Feedback: ${REPORT}`, ''), '')?.label).toBe('Feedback noted from SHOP-2')
})

test('started, ready and done draw nothing; every other event is one row', () => {
  for (const e of ['started', 'working-again', 'ready', 'done']) expect(newsRow(said(e, `"Research" is ${e}`), 'Research')).toBeNull()
  for (const e of ['needs-you', 'failed', 'told', 'accept-failed', 'stalled', 'something-new']) {
    const r = newsRow(said(e, `"Research" ${e}: ${LONG}`), 'Research')
    expect(r).not.toBeNull()
    expect(r!.label.length).toBeLessThan(40)
    expect(r!.body).toBe(LONG.trim())
  }
  expect(newsRow(said('accept-failed', '"Research" accept-failed: the merge hit a conflict'), 'Research')?.label).toBe('Accept failed: the merge hit a conflict')
})

test('an earlier merge queue entry to check is said once: by the task’s own line, never a news row as well', () => {
  const n = said('queue-entry', '"Research" queue-entry: an earlier merge queue entry may still be active')
  expect(newsRow(n, 'Research', false, true)).toBeNull()
  // no line says it (its task out of the snapshot, or checked): the row stays, as it always was
  expect(newsRow(n, 'Research')?.label).toBe('Queue entry: an earlier merge queue entry may still be active')
})


// dmalis/shepherdr#114: "Your need me is not mine to see until it's mine." The "you" in news is the Assistant.
// The tiers' words come from their one copy table.
const { person: Y, shepherdr: S, unknown: W } = TIER_WORDS
const kind = (event: string, text: string, needs?: string, live?: boolean) => ({ ...said(event, text), ...(needs ? { needs } : {}), ...(live ? { live } : {}) })

test("a wait Shepherdr handles makes no row: nothing there is the developer's (dmalis/shepherdr#898)", () => {
  for (const [what, text, needs] of [
    ['waiting', '"Research" is waiting: Checks after the rebase are failing', 'attention'],
    ['waiting', '"Research" is waiting: Done? Shall I open the pull request?', 'reply'],
    ['failed', '"Research" failed: Agent stopped', 'stopped'],
    ['waiting', `"Research" is waiting: ${LONG}`, 'reply'],
    ['waiting', '"Research" is waiting', 'reply'],
  ] as const) expect(newsRow(kind(what, text, needs), 'Research')).toBeNull()
})

test("only the person's wait says Needs you: a prompt on its agent's own screen", () => {
  expect(newsRow(kind('needs-you', '"Research" needs the person: Asks permission', 'asks'), 'Research')).toEqual({ label: `${Y} · Asks permission`, body: '' })
  expect(newsRow(kind('needs-you', '"Research" needs the person: Asks to trust this folder', 'asks'), 'Research')?.label).toBe(`${Y} · Asks to trust this folder`)
})

test("an old line, with no kind, has no known owner: Waiting, never Needs you", () => {
  // the line the person saw, replayed through the real reader (core/chat-view.js newsWords)
  expect(newsRow(said('needs-you', '"Typing on a phone" needs you: Checks after the rebase are failing', 'Typing on a phone'), 'Typing on a phone'))
    .toEqual({ label: `${W} · Checks after the rebase are failing`, body: '' })
  expect(newsRow(said('needs-you', 'SHOP-2 needs you: Needs a go (Research)'), 'Research')?.label).toBe(`${W} · Needs a go`)
  expect(newsRow(said('failed', '"Research" failed: Agent stopped'), 'Research')?.label).toBe(`${W} · Agent stopped`)
  // the old stock reason said "your" to whoever read it
  expect(newsRow(said('needs-you', '"Research" needs you: Waits for your reply'), 'Research')?.label).toBe(`${W} · Waits for a reply`)
  // a line from before events rode along
  expect(newsRow({ task: 'SHOP-2', ref: 'SHOP-2', mark: 'needs', what: '', text: 'Stripe or Adyen?' }, 'Pay')).toEqual({ label: `${W} · Stripe or Adyen?`, body: '' })
  for (const e of ['waiting', 'needs-you', 'failed']) expect(newsRow(kind(e, `"Research" ${e}: x`), 'Research')?.label).not.toContain(Y)
})

test("the newest row of a task that still waits says whose it is now, both ways", () => {
  // the person's now (a card of theirs, or Shepherdr handed it up: needs-you.ts waitsOnPerson)
  expect(newsRow(kind('waiting', '"Research" is waiting: Done?', 'reply', true), 'Research', true)?.label).toBe(`${Y} · Done?`)
  expect(newsRow(kind('needs-you', '"Research" needs you: Asks permission', undefined, true), 'Research', true)?.label).toBe(`${Y} · Asks permission`)
  // not the person's now: a prompt answered since is Shepherdr's and makes no row, an old line reads as Waiting
  expect(newsRow(kind('waiting', '"Research" is waiting: Done?', 'reply', true), 'Research', false)).toBeNull()
  expect(newsRow(kind('needs-you', '"Research" needs the person: Asks permission', 'asks', true), 'Research', false)).toBeNull()
  expect(newsRow(kind('needs-you', '"Research" needs you: Asks permission', undefined, true), 'Research', false)?.label).toBe(`${W} · Asks permission`)
  // history (not its newest, or it moved on) keeps the tier its line said: Shepherdr's, so no row
  expect(newsRow(kind('waiting', '"Research" is waiting: Done?', 'reply'), 'Research', true)).toBeNull()
})

// dmalis/shepherdr#898 follow-up: the logged warning is held back only for a line that is really drawn. While a long
// chat fills in, the cards from before its first drawn row wait (hold.ts cardsFrom): their task's warning shows then.
test('the logged merge queue warning is held back only while its task’s line is among the cards drawn', () => {
  const line = { key: lineKey('queue', 'SHOP-2'), at: 100 }
  const other = { key: lineKey('decision', 'SHOP-2'), at: 100 }
  const task = { id: 'SHOP-2', queueUnsure: true }
  expect(queueLined(task, [line])).toBe(true)
  // its line is not drawn: the card cut off by where the chat starts, another kind of line, or no line at all
  expect(queueLined(task, cardsFrom([line], 200))).toBe(false)
  expect(queueLined(task, [other])).toBe(false)
  expect(queueLined({ id: 'SHOP-2' }, [line])).toBe(false)
  expect(queueLined(undefined, [line])).toBe(false)
  // a line with no time stands at the chat's end: it is never cut off
  expect(queueLined(task, cardsFrom([{ key: line.key }], 200))).toBe(true)
})
