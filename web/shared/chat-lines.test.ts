// dmalis/shepherdr#898: a chat shows a task only when something changed that matters to the developer, in one line that
// says what changed and what, if anything, they must do. Hand-ins, checks, a merge going and Shepherdr's own waits
// make no line. Made-up data; the expected words are the developer's, written out here.
import { expect, test } from 'bun:test'
import { decisionsOf, taskLines } from './chat-lines.ts'

const NOW = 1_800_000_000_000
const min = 60_000
const SHOP = 'p:box:shop'
const place = (id: string, x: any = {}) => ({ id, name: id.split(':').pop(), machine: 'box', level: 0, status: 'idle', chat: id, shepherdr: 'running', ...x })
const task = (id: string, x: any = {}): any => ({ id, name: `Task ${id}`, place: SHOP, status: 'work', state: 'work', on: 'box', created: '', age: '', at: NOW - 60 * min, ...x })
const snapOf = (tasks: any[]): any => ({ name: '', host: 'box', user: '', demo: false, everything: 'p:box:root',
  machines: [{ id: 'm:box', machine: 'box', name: 'box', status: 'idle', here: true }],
  places: [place('p:box:root', { home: true }), place(SHOP)], tasks, needs: [], automations: {}, artifacts: [], asks: {}, settings: [] })
/** the line as the developer reads it: what changed, then what to do */
const said = (t: any, theirs = false) => taskLines(t, theirs).map((l) => [l.what, l.todo ?? ''].filter(Boolean).join(' · '))

test('a hand-in that waits on the developer is one line with the decision, and only theirs', () => {
  const ready = task('SHOP-1', { status: 'ready', state: 'ready', needsAt: NOW - 5 * min, repo: 'branch', worktree: true, branch: 'task/x', base: 'main', summary: 'Results in 80 ms.', proof: 'a-1' })
  expect([...decisionsOf(snapOf([ready]), NOW)]).toEqual(['SHOP-1'])
  expect(said(ready, true)).toEqual(['Waits for you · Merge its changes into main?'])
  // no proof, summary, files or buttons on the line
  const [l] = taskLines(ready, true)
  expect(l).toEqual({ key: 'decision:SHOP-1', kind: 'decision', task: 'SHOP-1', at: NOW - 5 * min, what: 'Waits for you', todo: 'Merge its changes into main?' })
})

test('a hand-in its merge setting lands, or one being merged, makes no line: nothing there is the developer’s', () => {
  const merging = task('SHOP-2', { status: 'merging', state: 'work', needsAt: NOW - 5 * min, repo: 'branch', base: 'main' })
  expect(decisionsOf(snapOf([merging]), NOW).size).toBe(0)
  expect(said(merging)).toEqual([])
  // waiting on its checks, failed back to its agent, or held for its base branch: status, no line
  expect(said(task('SHOP-3', { checksWait: { state: 'running' } }))).toEqual([])
  expect(said(task('SHOP-4', { checksWait: { state: 'failed' } }))).toEqual([])
  expect(said(task('SHOP-5', { baseWait: { line: 'Waits: main is red' } }))).toEqual([])
})

test('On hold for the developer’s Accept: the hold is the decision', () => {
  const held = task('SHOP-6', { needsAt: NOW - 9 * min, settings: { onHold: 'On hold: review isn’t fully green', onHoldWhy: 'Review isn’t fully green.\nTwo findings left.', onHoldAt: NOW - 8 * min } })
  expect(decisionsOf(snapOf([held]), NOW).has('SHOP-6')).toBe(true)
  expect(said(held, true)).toEqual(['Waits for you · On hold: review isn’t fully green'])
  expect(taskLines(held, true)[0]!.at).toBe(NOW - 8 * min)
})

test('a merge that failed says so first', () => {
  const t = task('SHOP-7', { status: 'ready', state: 'ready', needsAt: NOW - min, repo: 'branch', branch: 'task/y', base: 'main', mergeFailed: 'It conflicts with main.' })
  expect(said(t, true)).toEqual(['Merge failed · Merge its changes into main?'])
})

test('merged: one line, with what came after, and a follow-up to start', () => {
  const merged = task('SHOP-8', { status: 'done', state: 'done', doneAt: NOW - 3 * min, merged: true, repo: 'branch', afterMerge: { count: 1, commits: ['One more fix'], onMain: false } })
  expect(said(merged)).toEqual(['Done and merged · 1 change after the merge'])
  expect(taskLines(merged, false)[0]).toMatchObject({ kind: 'done', at: NOW - 3 * min, act: 'follow-up' })
  // what its hand-in left unproven, by its heads (the record has the whole line)
  const unproven = task('SHOP-19', { status: 'done', state: 'done', doneAt: NOW, merged: true, repo: 'branch', unproven: ['Not reviewed: review was off', 'No proof: none was asked for', 'Check not run: e2e (skipped)', 'Check not run: mac (skipped)'] })
  expect(said(unproven)).toEqual(['Done and merged · Not reviewed · No proof · Check not run'])
  // merged while main was red, on the developer's own Accept
  const red = task('SHOP-9', { status: 'done', state: 'done', doneAt: NOW - 3 * min, merged: true, redMerge: { state: 'red', base: 'main' } })
  expect(said(red)).toEqual(['Done and merged · Merged while main was red, on your Accept'])
  // a schedule's run with nothing to do, or none with a time it ended: no line
  expect(said(task('SHOP-10', { status: 'done', state: 'done', doneAt: NOW, quiet: 'nothing' }))).toEqual([])
  expect(said(task('SHOP-11', { status: 'done', state: 'done', merged: true }))).toEqual([])
  // an earlier merge queue entry can outlive the merge: it stays until the developer says they checked
  const after = task('SHOP-18', { status: 'done', state: 'done', doneAt: NOW - 3 * min, merged: true, queueUnsure: true })
  expect(said(after)).toEqual(['Done and merged', 'Merge queue · An earlier entry may still be active: look on GitHub, then say you checked.'])
  expect(taskLines(after, false)[1]!.act).toBe('checked')
  // archived on its own after the merge: the warning still stands until checked
  expect(said({ ...after, archived: NOW })).toEqual(['Merge queue · An earlier entry may still be active: look on GitHub, then say you checked.'])
})

test('stopped: why, and the restart that is the developer’s', () => {
  const mine = task('SHOP-12', { status: 'need', state: 'need', needsAt: NOW - 2 * min, stopped: { by: 'error', why: 'its session ended' } })
  expect(said(mine)).toEqual(['Stopped · Its session ended. Restart it to carry on.'])
  expect(taskLines(mine, false)[0]!.act).toBe('restart')
  // one its space's Shepherdr handles first is not the developer's: no line, and no Restart offered them
  const shepherdrs = { ...mine, action: { owner: 'shepherdr' } }
  expect(said(shepherdrs)).toEqual([])
  // stopped by the developer: nothing new to say
  expect(said(task('SHOP-13', { status: 'need', state: 'need', stopped: { by: 'you' } }))).toEqual([])
})

test('a reviewer waiting for the developer’s word, and an earlier merge queue entry to check', () => {
  const held = task('SHOP-14', { reviewerHeld: [{ who: 'Codex', why: 'refused', agent: 'codex' }] })
  expect(said(held)).toEqual(['Reviewer waits · Try Codex again, or answer its agent to go on without it.'])
  expect(taskLines(held, false)[0]!.act).toBe('retry')
  // two held: the line never picks one to start again; the record's card names each
  const two = task('SHOP-17', { reviewerHeld: [{ who: 'Codex', why: 'refused', agent: 'codex' }, { who: 'Claude', why: 'refused', agent: 'claude' }] })
  expect(said(two)).toEqual(['2 reviewers wait · Choose in its record, or answer its agent to go on without them.'])
  expect(taskLines(two, false)[0]!.act).toBeUndefined()
  const queue = task('SHOP-15', { queueUnsure: true })
  expect(said(queue)).toEqual(['Merge queue · An earlier entry may still be active: look on GitHub, then say you checked.'])
})

test('working, up next and archived tasks make no line', () => {
  expect(said(task('SHOP-16'))).toEqual([])
  expect(said(task('SHOP-17', { status: 'next', state: 'next' }))).toEqual([])
  expect(said(task('SHOP-18', { status: 'ready', state: 'ready', archived: true }), true)).toEqual([])
})
