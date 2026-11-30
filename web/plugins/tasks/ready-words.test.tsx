import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot, Task } from '@shared/types.ts'
import { doneWords } from '@shared/view.ts'
import { snapshot } from '../../demo/data.ts'
import { LATER, readyWords, REVIEW_AGAIN } from '@shared/ready-words.ts'
import { snoozedLine } from '@client/snooze-line.tsx'
import { reviewActionId } from '@shared/attention.ts'
import { mockModule } from '@client/mock-module.ts'

// dmalis/shepherdr#29: a card that waits for the person starts with the decision in plain words and says why it waits;
// each button names what it does. A task that changed nothing reads "Close, nothing changes", never a merge.

await mockModule(import.meta, '@plugins/chat/markdown.tsx', () => ({ Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t, withLinks: (t: string) => [t] }))
const snap: Snapshot = snapshot()
await mockModule(import.meta, '@client/kernel.ts', () => ({ useSnap: () => snap }))
const { ReviewCard } = await import('./client.tsx')

const ready = { id: 'SHOP-9', name: 'Check the coupon bug', place: snap.places[0]!.id, status: 'ready', state: 'ready', created: '', age: '' } as Task
const text = (t: Partial<Task>, ctx: 'chat' | 'thread' = 'thread') => renderToStaticMarkup(<ReviewCard t={{ ...ready, ...t }} ctx={ctx} />).replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/\s+/g, ' ')

test('nothing to merge: the decision is to close it, and the button says nothing changes', () => {
  const why = 'Waits for you to close it: it has nothing to merge, and in this repo tasks finish only when you say so.'
  for (const ctx of ['thread', 'chat'] as const) {
    const s = text({ repo: 'branch', base: 'main', nothingToMerge: true, summary: 'Already fixed upstream.', waitsWhy: why }, ctx)
    expect(s).toContain("This task changed nothing, so there's nothing to merge. Close it?")
    expect(s).toContain(why)
    expect(s).toContain('Close, nothing changes')
    expect(s).toContain(LATER)
    expect(s).not.toContain('merge Not')
    expect(s).not.toContain('Merge into')
    // the decision comes before what its agent said
    expect(s.indexOf('Close it?')).toBeLessThan(s.indexOf('Already fixed upstream.'))
  }
})

test('on a branch: the button merges into its base, by name', () => {
  const s = text({ repo: 'branch', base: 'main', pr: { number: 3, url: 'https://example.com/pr/3' }, summary: 'Faster search.' })
  expect(s).toContain('Merge its changes into main?')
  expect(s).toContain('Merge into main')
  expect(s).not.toContain('Mark as done and merge')
})

test('in the folder itself, or no repo: mark it as done', () => {
  expect(readyWords({ ...ready, repo: 'folder' }).go).toBe('Mark as done')
  expect(readyWords({ ...ready }).ask).toBe('It is finished. Mark it as done?')
})

test('closed by its Merge setting: one quiet line with what it found', () => {
  const s = text({ status: 'done', state: 'done', repo: 'branch', nothingToMerge: true, closedAlone: true, summary: 'Already fixed upstream.' })
  // its kind first, then its state: "Task · Check the coupon bug · Done · nothing to merge" (the · are drawn by kind.css)
  expect(s).toContain('Task Check the coupon bug Done nothing to merge')
  expect(s).toContain('Already fixed upstream.')
  expect(s).not.toContain('Close, nothing changes')
  expect(doneWords({ ...ready, repo: 'branch', nothingToMerge: true })).toBe('Done · nothing to merge')
  // Fix: phone card buttons fit: "Done" stays with the name; the rest wraps with what it found, never cut short
  const html = renderToStaticMarkup(<ReviewCard t={{ ...ready, status: 'done', state: 'done', repo: 'branch', nothingToMerge: true, closedAlone: true, summary: 'Already fixed upstream.' }} ctx="chat" />)
  expect(html).toContain('<span class="ks">Done</span></span><span class="kw">nothing to merge · Already fixed upstream.')
  expect(html).not.toContain('class="kx"')
})

test('new files left uncommitted: the card says closing deletes them', () => {
  const s = text({ repo: 'branch', nothingToMerge: true, leftFiles: ['research.md'], waitsWhy: "Waits for you to close it: closing deletes the new files it left and didn't commit (research.md)." })
  expect(s).toContain("left new files it didn't commit. Close it and delete them?")
  expect(s).toContain('Close, delete its files')
  expect(s).not.toContain('Close, nothing changes')
})

// fork UI 15 (dmalis/shepherdr#184): the why line is a sentence naming the card's own action, never a setting's name
// and value; on a phone or in a narrow card its buttons share the card's width, the primary last (review-card.css).
test('the why line says what waits on you, right under the question', () => {
  const why = 'Waits for you to merge it: in this repo, tasks merge only when you say so.'
  const s = text({ repo: 'branch', base: 'main', summary: 'Faster search.', waitsWhy: why })
  expect(s.indexOf('Merge its changes into main?')).toBeLessThan(s.indexOf(why))
  expect(s.indexOf(why)).toBeLessThan(s.indexOf('Faster search.'))
  // the demo's cards speak the new way: no line a setting's name and value
  // (a hand-in its review didn't clear says herdr-task's own line instead, dmalis/shepherdr#673)
  for (const t of snap.tasks.filter((x) => x.waitsWhy && !x.reviewAgain)) {
    expect(t.waitsWhy).toStartWith('Waits for you to ')
    expect(t.waitsWhy).not.toContain(' is When I mark it as done')
  }
})

test('its buttons: Not now first, the primary last, in a card that can share its width', () => {
  const html = renderToStaticMarkup(<ReviewCard t={{ ...ready, repo: 'branch', base: 'main', summary: 'x' }} ctx="thread" />)
  expect(html).toContain('class="card rvcard"')
  const acts = html.slice(html.indexOf('class="acts"'))
  expect(acts.indexOf(LATER)).toBeLessThan(acts.indexOf('Merge into main'))
  const css = readFileSync(new URL('./review-card.css', import.meta.url), 'utf8')
  expect(css).toContain('.card.rvcard{container:rvcard/inline-size}')
  expect(css).toContain('.app.phone .card.rvcard>.acts>.btn{flex:1 1 0;min-width:fit-content')
  expect(css).toContain('@container rvcard (max-width:420px)')
  expect(readFileSync(new URL('./client.tsx', import.meta.url), 'utf8')).toContain("import './review-card.css'")
})

// dmalis/shepherdr#673: a hand-in its review didn't clear says so in herdr-task's words (ready_card.py), and offers Review
// again between Not now and the merge, which stays as it was. Not now puts the card off; put off, it says until when.
test('unreviewed or a must-fix still open: its line, then Review again before the merge', () => {
  const cases = [
    ['unreviewed', 'Not reviewed: its reviewer stopped with an error on 3f9c2a1. An earlier review flagged a risk: the token refresh races the logout.'],
    ['must_fix', 'Reviewed twice, 1 must-fix still open: the login still says broken on retry.'],
  ] as const
  for (const [again, why] of cases) {
    const s = text({ repo: 'branch', base: 'main', summary: 'Faster login.', waitsWhy: why, reviewAgain: again })
    expect(s).toContain(why)
    expect(s.indexOf('Merge its changes into main?')).toBeLessThan(s.indexOf(why))
    const html = renderToStaticMarkup(<ReviewCard t={{ ...ready, repo: 'branch', base: 'main', summary: 'x', waitsWhy: why, reviewAgain: again }} ctx="thread" />)
    const acts = html.slice(html.indexOf('class="acts"'))
    expect(acts.indexOf(LATER)).toBeLessThan(acts.indexOf(REVIEW_AGAIN))
    expect(acts.indexOf(REVIEW_AGAIN)).toBeLessThan(acts.indexOf('Merge into main'))
    // the merge keeps its place and its look
    expect(acts).toMatch(/class="btn pri"[^>]*>Merge into main/)
  }
  // a card its review cleared, or one with nothing to merge, has no Review again
  expect(text({ repo: 'branch', base: 'main', summary: 'x' })).not.toContain(REVIEW_AGAIN)
  expect(readyWords({ ...ready, repo: 'branch', nothingToMerge: true, reviewAgain: 'unreviewed' }).again).toBeUndefined()
  expect(readyWords({ ...ready, repo: 'branch', reviewAgain: 'must_fix' }).again).toBe(REVIEW_AGAIN)
  expect(LATER).toBe('Not now')
})

test('put off with Not now: the card says until when, with Wake now and Another time, and no Not now', async () => {
  const t = { ...ready, repo: 'branch', base: 'main', summary: 'x', needsAt: 5 } as Task
  const key = reviewActionId(t)
  const was = snap.attention
  snap.attention = { at: 0, actions: [], snoozed: [{ id: key, owner: 'you', kind: 'review', what: 'x', since: 5, task: t.id, snooze: { key, at: 10, until: null, task: t.id } } as any] }
  try {
    const html = renderToStaticMarkup(<ReviewCard t={t} ctx="thread" />)
    // its line's code comes after the first screen (later.tsx): rendered here from its own module
    const { SnoozedLine } = await import('@client/snooze-line.tsx')
    const line = renderToStaticMarkup(<SnoozedLine item={{ key }} s={{ key, at: 10, until: null }} />)
    const s = (html + line).replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')
    expect(readFileSync(new URL('../../src/snooze.tsx', import.meta.url), 'utf8')).toContain("later(() => import('./snooze-line.tsx'))")
    expect(s).toContain('Put off until you wake it.')
    expect(s).toContain('Wake now')
    expect(s).toContain('Another time')
    expect(html.slice(html.indexOf('class="acts"'))).not.toContain(`>${LATER}<`)
    expect(s).toContain('Merge into main')
  } finally {
    snap.attention = was
  }
  expect(snoozedLine('tomorrow at 14:05')).toBe('Back under Needs you tomorrow at 14:05, or sooner if something new comes up.')
})
