// The filing gate on the Feedback page (#235): a row under Found says which way the gate went (being fixed now by a
// task, already open, fixed before, maybe the same as one) with the issue's title linked, then why and what the
// person can do; a new problem says nothing. The demo's `?case=gate` day is the snapshot.
import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { FeedbackRow } from '@shared/types.ts'
import { feedbackGate, snapshot } from '../../demo/data.ts'
import { gateOf } from '../../../service/feedback.ts'

const { FeedbackPage } = await import('./rows.tsx')
const W = await import('./words.ts')

const NOW = Date.now()
const s = snapshot('gate')
const html = renderToStaticMarkup(<FeedbackPage now={NOW} snap={s} at={s.everything} />)
const text = (h: string) => h.replace(/<[^>]+>/g, '').replace(/&quot;/g, '"').replace(/&#x27;/g, "'")
const rowOf = (line: string) => html.split('<li class="fb-row').find((x) => x.includes(line)) ?? ''

test('being fixed now: the task by its title, and the issue it lists linked', () => {
  const row = rowOf('ready refuses a commit')
  expect(text(row)).toContain('Being fixed now by the task “Reviewed HEAD counts for ready”, on “ready refuses a reviewed HEAD”')
  expect(row).toContain('href="https://github.com/example/shepherdr/issues/388" target="_blank" rel="noreferrer"')
  expect(text(row)).toContain(`Why: the task lists #388. ${W.W.gateHeld} ${W.W.gateOverride}`)
})

test('already open, fixed before and maybe: each says so with its issue; File it… is the override only with a draft', () => {
  expect(text(rowOf('git fetch fails'))).toContain('Already open as “git fetch fails in task worktree: host key verification failed”')
  expect(text(rowOf('git fetch fails'))).not.toContain(W.W.gateOverride)
  expect(text(rowOf('Proof publishing hangs'))).toContain('Fixed before in “Proof publication hangs without returning an artifact”')
  const maybe = text(rowOf('wait-for on a reviewer'))
  expect(maybe).toContain('Maybe the same as “wait-for returned at turn 0 while the reviewer was still working”')
  expect(maybe).toContain(W.W.gateAsks)
})

test('a new problem, or a row with no verdict, shows no gate line', () => {
  expect(W.gateWords({ go: 'post', why: 'nothing like it' })).toBeNull()
  expect(text(rowOf('The reply bubble'))).not.toContain('Being fixed')
})

test('the service passes only the words and GitHub links of a verdict, never a task key', () => {
  const g = gateOf({ gate: { go: 'attach', why: 'it names #5', task: { key: 'SHOP-9', title: 'Fix the bubble' },
    issue: { number: 5, title: 'Bubble', url: 'https://github.com/example/shepherdr/issues/5' }, at: 1 } }) as NonNullable<FeedbackRow['gate']>
  expect(g).toEqual({ go: 'attach', why: 'it names #5', task: { title: 'Fix the bubble' }, issue: { number: 5, title: 'Bubble', url: 'https://github.com/example/shepherdr/issues/5' } })
  expect(gateOf({ gate: { go: 'comment', why: 'x', issue: { number: 5, title: 'Bubble', url: 'javascript:alert(1)' } } })?.issue).toBeUndefined()
  expect(gateOf({ gate: { go: 'nope' } })).toBeUndefined()
  // a maybe's first candidate is the one shown
  expect(gateOf({ gate: { go: 'maybe', why: 'm', candidates: [{ issue: { number: 7, title: 'Seven', url: 'https://github.com/example/shepherdr/issues/7' } }] } })?.issue?.number).toBe(7)
  expect(feedbackGate.rows.filter((r) => r.gate).length).toBe(4)
})
