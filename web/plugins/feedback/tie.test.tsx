// A Feedback row tied to the work that fixes it (#370): it leaves Found and shows under Filed with the task or issue
// that fixes it and how far it is (being fixed, fixed), the issue's title linked once GitHub was read, else its number.
// A task deleted, or archived before it was done, holds nothing: the row waits under Found again. The demo's
// `?case=gate` day has three tied rows.
import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import { snapshot } from '../../demo/data.ts'
import { followed, rowsOf, sectionOf, tieOf } from '../../../service/feedback.ts'

const { FeedbackPage } = await import('./rows.tsx')
const W = await import('./words.ts')

const NOW = Date.now()
const s = snapshot('gate')
const html = renderToStaticMarkup(<FeedbackPage now={NOW} snap={s} at={s.everything} />)
const text = (h: string) => h.replace(/<[^>]+>/g, '').replace(/&quot;/g, '"').replace(/&#x27;/g, "'")
const rowOf = (line: string) => html.split('<li class="fb-row').find((x) => x.includes(line)) ?? ''
const filed = html.slice(html.indexOf('id="fb-h-filed"'))

test('a tied row shows under Filed with the work that fixes it, never under Found', () => {
  const found = html.slice(html.indexOf('id="fb-h-found"'), html.indexOf('id="fb-h-filed"'))
  for (const line of ['Screenshots in a proof page', 'The rate limit notice', 'The install step asks twice']) {
    expect(filed).toContain(line)
    expect(found).not.toContain(line)
  }
  const fixing = rowOf('Screenshots in a proof page')
  expect(text(fixing)).toContain('Being fixed by the task “Proof images open on a phone”, on “Proof screenshots are blank on phones”')
  expect(fixing).toContain('href="https://github.com/example/shepherdr/issues/402" target="_blank" rel="noreferrer"')
  expect(text(rowOf('The rate limit notice'))).toContain('Being fixed in issue #410')
  const done = rowOf('The install step asks twice')
  expect(text(done)).toContain('Fixed by the task “One yes per install”')
  expect(done).toContain('fb-st fixed')
  // no "Filed" placeholder and no post buttons: nothing was filed for it
  expect(text(fixing)).not.toMatch(/\bFiled\b/)
  expect(fixing).not.toContain(W.W.never)
})

test('the words: how far it is, and an issue closed there', () => {
  const issue = { number: 5, url: 'https://github.com/example/shepherdr/issues/5', title: 'Bubble' }
  expect(W.tieWords({ state: 'open', issue })).toMatchObject({ icon: 'clock', fixed: false, lead: 'Being fixed in ', link: { text: '“Bubble”' } })
  expect(W.tieWords({ state: 'done', issue: { ...issue, closed: 'completed' } })).toMatchObject({ icon: 'check', fixed: true, lead: 'Fixed in ' })
  expect(W.tieWords({ state: 'done', issue: { ...issue, closed: 'not_planned' } })).toMatchObject({ icon: 'x', fixed: false, lead: 'Declined there: ' })
  expect(W.tieWords({ state: 'fixing', task: { title: 'Fix it' } })).toEqual({ icon: 'clock', fixed: false, lead: 'Being fixed by the task “Fix it”' })
})

test('the service: tied rows are Filed while they hold, a gone task is Found, and only words and GitHub links pass', () => {
  const url = 'https://github.com/acme/shep/issues/370'
  const p = { id: 'k1', line: 'x', state: 'found', at: 1, fixed_by: { state: 'fixing', task: { key: 'SHOP-12', title: 'Fix it', folder: '/x' }, issue: { repo: 'acme/shep', number: 370, url } } }
  expect(sectionOf(p, NOW)).toBe('filed')
  expect(tieOf(p)).toEqual({ state: 'fixing', task: { title: 'Fix it' }, issue: { number: 370, url } })
  expect(JSON.stringify(rowsOf([p], {}, NOW).rows[0])).not.toContain('SHOP-12')
  expect(sectionOf({ ...p, fixed_by: { ...p.fixed_by, state: 'gone' } }, NOW)).toBe('found')
  expect(tieOf({ ...p, fixed_by: { state: 'open', issue: { number: 1, url: 'javascript:alert(1)' } } })).toBeUndefined()
  // GitHub's read of its issue gives the title and the close
  const read = { ...p, outcome: { url, issue: 'acme/shep#370', title: 'Rows stay', state: 'closed', reason: 'completed', checked_at: 2 } }
  expect(tieOf({ ...read, fixed_by: { ...p.fixed_by, state: 'done' } })?.issue).toEqual({ number: 370, url, title: 'Rows stay', closed: 'completed' })
  // its issue is followed: the hourly read runs while one is tied
  expect(followed(p, {})).toBe(true)
  expect(followed({ ...p, fixed_by: { state: 'fixing', task: p.fixed_by.task } }, {})).toBe(false)
  // the count of what waits leaves it out
  expect(rowsOf([p], {}, NOW).found).toBe(0)
})

test('review round 1: a tied issue says whether GitHub shows it open or was not read yet, and when it could not be read', () => {
  expect(text(rowOf('Screenshots in a proof page'))).toContain('“Proof screenshots are blank on phones” (open)')
  expect(text(rowOf('The rate limit notice'))).toContain('Being fixed in issue #410 (not read from GitHub yet)')
  const issue = { number: 5, url: 'https://github.com/example/shepherdr/issues/5', title: 'Bubble' }
  expect(W.tieWords({ state: 'open', issue: { ...issue, open: true } }).tail).toBe(' (open)')
  expect(W.tieWords({ state: 'done', issue: { ...issue, closed: 'completed' } }).tail).toBeUndefined()
  // review round 2: a task done beside its issue still open says both
  expect(W.tieWords({ state: 'done', task: { title: 'Fix it', done: true }, issue: { ...issue, open: true } })).toMatchObject({ lead: 'Fixed by the task “Fix it”, on ', tail: ' (open)' })
  // review round 3: a task done beside its issue declined there says both; an issue closed while its task isn't done
  // never says the task fixed it
  expect(W.tieWords({ state: 'done', task: { title: 'Fix it', done: true }, issue: { ...issue, closed: 'not_planned' } }))
    .toMatchObject({ icon: 'check', fixed: true, lead: 'Fixed by the task “Fix it”, on ', tail: ' (declined there)' })
  expect(W.tieWords({ state: 'done', task: { title: 'Fix it' }, issue: { ...issue, closed: 'not_planned' } }))
    .toMatchObject({ icon: 'x', lead: 'Declined there: ', tail: '; the task “Fix it” isn’t done' })
  expect(W.tieWords({ state: 'done', task: { title: 'Fix it' }, issue: { ...issue, closed: 'completed' } }))
    .toMatchObject({ icon: 'check', lead: 'Fixed in ', tail: '; the task “Fix it” isn’t done' })
  expect(W.tieWords({ state: 'done', task: { title: 'Fix it', done: true } })).toEqual({ icon: 'check', fixed: true, lead: 'Fixed by the task “Fix it”' })
  // GitHub unreachable since a read went through: the filed rows' own notice stays, once; before any: the line says so
  const fb = s.feedback!
  const page = (patch: Record<string, any>) => {
    const rows = fb.rows.map((r) => patch[r.id] ? { ...r, tie: { ...r.tie!, ...patch[r.id] } } : r)
    const snap = { ...s, feedback: { ...fb, rows } }
    return renderToStaticMarkup(<FeedbackPage now={NOW} snap={snap} at={snap.everything} />)
  }
  const h = page({ t1a2b3: { failed: true }, t2b3c4: { failed: true } })
  const rowIn = (line: string) => text(h.split('<li class="fb-row').find((x) => x.includes(line)) ?? '')
  expect(rowIn('Screenshots in a proof page').split(W.W.trackFailed).length).toBe(2)
  expect(rowIn('The rate limit notice')).toContain('Being fixed in issue #410 (GitHub couldn’t be read)')
  expect(rowIn('The rate limit notice')).not.toContain(W.W.trackFailed)
  // the service passes GitHub's open state, and a failed read before any went through (track_error, no outcome)
  const url = 'https://github.com/acme/shep/issues/370'
  const p = { fixed_by: { state: 'fixing', issue: { repo: 'acme/shep', number: 370, url } }, outcome: { url, state: 'open', title: 'Rows' } }
  expect(tieOf(p)?.issue).toEqual({ number: 370, url, title: 'Rows', open: true })
  expect(tieOf({ fixed_by: p.fixed_by, track_error: 'HTTP 403' })).toEqual({ state: 'fixing', issue: { number: 370, url }, failed: true })
})
