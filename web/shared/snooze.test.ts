import { expect, test } from 'bun:test'
import { projectAttention, reviewActionId, withActions } from './attention.ts'
import { DAY, applySnoozes, nextWake, settled, snoozeFor, snoozeOf, untilWords, woken, type Snooze } from './snooze.ts'
import { nowGroups, taskLine } from './view.ts'
import type { Snapshot, Task } from './types.ts'

// dmalis/shepherdr#673: Not now puts a Needs you item off (a snooze): out of Needs you until its time, back sooner when
// something new about it needs the person, and a new hand-in is a new item.
const T0 = Date.UTC(2026, 10, 30, 12)
const ready = (o: Partial<Task> = {}) => ({ id: 'SHOP-1', name: 'Fix login', place: 'shop', status: 'ready', state: 'ready', repo: 'branch', needsAt: T0 - 60_000, created: '', age: '', ...o }) as Task
const snapOf = (tasks: Task[], snoozes?: Snooze[], more: Partial<Snapshot> = {}) => ({ places: [{ id: 'shop', name: 'shop', chat: 'p:shop' }], tasks, needs: [], snoozes, ...more }) as unknown as Snapshot
const put = (o: Partial<Snooze> = {}): Snooze => ({ key: reviewActionId(ready()), at: T0, until: T0 + DAY, task: 'SHOP-1', chat: 'SHOP-1/worker', ...o })

test('a Ready card put off leaves Needs you until its time, then comes back', () => {
  const awake = projectAttention(snapOf([ready()]), T0)
  expect(awake.actions.map((a) => a.id)).toEqual([reviewActionId(ready())])
  const off = projectAttention(snapOf([ready()], [put()]), T0 + 1000)
  expect(off.actions).toEqual([])
  expect(off.snoozed?.map((a) => [a.id, a.snooze.until])).toEqual([[reviewActionId(ready()), T0 + DAY]])
  // its row waits under Put off, not Needs you
  const tasks = withActions(snapOf([ready()], [put()]), off).tasks
  expect(tasks[0]!.snoozed).toEqual({ until: T0 + DAY })
  expect(nowGroups(tasks).filter((g) => g.tasks.length).map((g) => g.name)).toEqual(['Put off'])
  expect(taskLine(tasks[0]!)).toStartWith('Ready for review · back ')
  expect(taskLine({ ...tasks[0]!, snoozed: { until: null } })).toBe('Ready for review · put off until you wake it')
  // nothing put off: the list's groups are as they were
  expect(nowGroups([ready()]).map((g) => g.name)).toEqual(['Needs you', 'Working', 'Up next', 'Done', 'Archived'])
  // its time came
  expect(projectAttention(snapOf([ready()], [put()]), T0 + DAY).actions.map((a) => a.id)).toEqual([reviewActionId(ready())])
  // until you wake it: still off a year on
  expect(projectAttention(snapOf([ready()], [put({ until: null })]), T0 + 300 * DAY).actions).toEqual([])
})

test('something new about it wakes it early: its agent wrote, its merge failed, it was handed in again', () => {
  // its chat moved on since
  expect(projectAttention(snapOf([ready()], [put()], { last: { 'SHOP-1/worker': T0 + 5000 } } as any), T0 + 6000).actions).toHaveLength(1)
  // older news doesn't
  expect(projectAttention(snapOf([ready()], [put()], { last: { 'SHOP-1/worker': T0 - 5000 } } as any), T0 + 6000).actions).toHaveLength(0)
  // its merge failed
  expect(projectAttention(snapOf([ready({ mergeFailed: 'conflict in app.ts' })], [put()]), T0 + 6000).actions).toHaveLength(1)
  // handed in again: a new item (the snooze was for the last hand-in)
  expect(projectAttention(snapOf([ready({ needsAt: T0 + 3000 })], [put()]), T0 + 6000).actions).toHaveLength(1)
  // another open item of the same task since it was put off
  const other = { id: 'ask:x', owner: 'you', kind: 'wait', what: 'Which one?', since: T0 + 10, task: 'SHOP-1' } as any
  expect(woken(put(), [other], {}, T0 + 20)).toBe('new')
  expect(woken(put(), [{ ...other, since: T0 - 10 }], {}, T0 + 20)).toBeNull()
})

test('settled: the woken and the gone are let go; the next wake time is the soonest', () => {
  const a = put(), b = put({ key: 'review:SHOP-2:1', task: 'SHOP-2', until: T0 + 2 * DAY })
  const shown = projectAttention(snapOf([ready()], [a, b]), T0 + 100)
  // SHOP-2 isn't there any more (merged): let go once its grace is past
  expect(settled([a, b], [...shown.actions, ...(shown.snoozed ?? [])], {}, T0 + 100)).toEqual([])
  expect(settled([a, b], [...shown.actions, ...(shown.snoozed ?? [])], {}, T0 + 120_000)).toEqual([b.key])
  expect(settled([a], [], {}, T0 + DAY)).toEqual([a.key])
  expect(nextWake([a, b, put({ key: 'k', until: null })])).toBe(T0 + DAY)
  expect(nextWake([])).toBeUndefined()
  // Shepherdr's own waits are never held by a snooze
  const theirs = { id: a.key, owner: 'shepherdr', kind: 'wait', what: 'x', since: 1 } as any
  expect(applySnoozes([theirs], [a], {}, T0).shown).toHaveLength(1)
})

test("a page's snooze is checked: a known key, a time ahead and within a year, or until woken", () => {
  expect(snoozeOf({ key: 'review:SHOP-1:5', until: T0 + DAY, task: 'SHOP-1' }, T0)).toEqual({ key: 'review:SHOP-1:5', at: T0, until: T0 + DAY, task: 'SHOP-1' })
  expect(snoozeOf({ key: 'review:SHOP-1:5', until: null }, T0)?.until).toBeNull()
  expect(snoozeOf({ key: 'review:SHOP-1:5', until: T0 - 1 }, T0)).toBeNull()
  expect(snoozeOf({ key: 'review:SHOP-1:5', until: T0 + 400 * DAY }, T0)).toBeNull()
  expect(snoozeOf({ key: 'bad key with spaces', until: T0 + DAY }, T0)).toBeNull()
  expect(snoozeOf({ key: 'review:SHOP-1:5' }, T0)).toBeNull()
})

test('its length is a preset, a day when unset; its words say until when', () => {
  expect(snoozeFor(undefined)).toBe(DAY)
  expect(snoozeFor(3_600_000)).toBe(3_600_000)
  expect(snoozeFor(12345)).toBe(DAY)
  const noon = new Date(2026, 10, 30, 12, 0).getTime()
  expect(untilWords(noon + 3_600_000, noon)).toStartWith('today at ')
  expect(untilWords(noon + DAY, noon)).toStartWith('tomorrow at ')
  expect(untilWords(noon + 7 * DAY, noon)).toContain(' at ')
  expect(untilWords(null, noon)).toBe('until you wake it')
})
