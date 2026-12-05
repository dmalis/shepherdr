import { expect, test } from 'bun:test'
import type { Place, Snapshot, Task } from './types.ts'
import { chipsOf, choices, clean, filterCount, filterOn, filterTasks, fstate, leaveSpace, NO_FILTER, scopeLabel, toggle, type TaskFilter } from './task-filter.ts'

const place = (id: string, name: string, machine: string, x: Partial<Place> = {}): Place => ({ id, name, machine, level: 0, status: 'idle', chat: id, ...x }) as Place
const task = (id: string, pl: string, status: Task['status'], x: Partial<Task> = {}): Task => ({ id, name: id, place: pl, status, state: status, on: 'mini', created: '', age: '', ...x })
const snap = {
  host: 'mini',
  everything: 'home',
  places: [place('home', 'home', 'mini', { home: true }), place('shop', 'shop', 'mini'), place('blog', 'blog', 'mini'), place('vshop', 'shop', 'vm')],
  machines: [{ id: 'm:mini', machine: 'mini', name: 'mini', status: 'idle' }, { id: 'm:vm', machine: 'vm', name: 'vm', status: 'idle' }],
  tasks: [
    task('A', 'shop', 'need', { work: { name: 'site', folder: '/w/site', repo: true }, also: ['blog'] }),
    task('B', 'shop', 'work'),
    task('C', 'blog', 'ready'),
    task('D', 'vshop', 'need', { on: 'vm', stopped: { by: 'error' }, work: { name: 'shop', folder: '/srv/shop', repo: true } }),
    task('E', 'vshop', 'scheduled', { on: 'vm', work: { name: 'shop', folder: '/srv/shop', repo: true } }),
    task('F', 'blog', 'todo'),
    task('G', 'shop', 'done'),
    task('H', 'home', 'done', { archived: 1 }),
  ],
} as unknown as Snapshot
const ids = (f: Partial<TaskFilter>, at = 'home') => filterTasks(snap, { ...NO_FILTER, ...f }, at).map((t) => t.id).join('')

// "Tasks follows the open space": a space's Tasks is that space's, Everything's is every space's, and the heading names
// which; All spaces widens a space's list on purpose, and shows as a chip
test('the default shows the open space\'s tasks, Everything every task, and the heading names the scope', () => {
  expect(ids({}, 'shop')).toBe('ABG')
  expect(ids({}, 'blog')).toBe('ACF')
  expect(ids({}, 'home')).toBe('ABCDEFGH')
  expect(filterOn(snap, NO_FILTER, 'shop')).toBe(false)
  expect(chipsOf(snap, NO_FILTER, 'shop')).toEqual([])
  expect(scopeLabel(snap, NO_FILTER, 'shop')).toBe('#shop')
  expect(scopeLabel(snap, NO_FILTER, 'home')).toBe('all spaces')
  const all = { ...NO_FILTER, allSpaces: true }
  expect(ids(all, 'shop')).toBe('ABCDEFGH')
  expect(scopeLabel(snap, all, 'shop')).toBe('all spaces')
  expect(filterOn(snap, all, 'shop')).toBe(true)
  expect(chipsOf(snap, all, 'shop').map((c) => c.label)).toEqual(['All spaces'])
  expect(chipsOf(snap, all, 'shop')[0]!.off(all)).toEqual(NO_FILTER)
  // in Everything it changes nothing and shows no chip
  expect(filterOn(snap, all, 'home')).toBe(false)
  expect(chipsOf(snap, all, 'home')).toEqual([])
})

test('going to another space leaves what was picked behind, and keeps how the list is shown', () => {
  const picked: TaskFilter = { state: ['working'], machine: ['vm'], space: ['shop'], repo: ['vm:/srv/shop'], allSpaces: true, hideDone: true, needs: ['shop'], view: 'working' }
  expect(leaveSpace(picked)).toEqual({ ...NO_FILTER, hideDone: true, view: 'working' })
  expect(leaveSpace(NO_FILTER)).toEqual(NO_FILTER)
})

test('states: Stopped apart from Needs you, Scheduled apart from Up next', () => {
  expect(snap.tasks.map(fstate)).toEqual(['needs', 'working', 'ready', 'stopped', 'scheduled', 'next', 'done', 'archived'])
  expect(fstate(task('X', 'shop', 'need', { stopped: { by: 'you' } }))).toBe('needs')
})

test('each group filters, picks within a group add up, groups narrow each other', () => {
  expect(ids({ state: ['needs'] })).toBe('A')
  expect(ids({ state: ['needs', 'stopped'] })).toBe('AD')
  expect(ids({ machine: ['vm'] })).toBe('DE')
  expect(ids({ machine: ['vm', 'mini'] })).toBe('ABCDEFGH')
  expect(ids({ space: ['shop', 'blog'] })).toBe('ABCFG')
  expect(ids({ space: ['shop'], machine: ['vm'] })).toBe('')
  expect(ids({ machine: ['mini'], state: ['done', 'ready'] })).toBe('CG')
})

test('quick choices: the open space\'s own, hide done, clear', () => {
  // a space's own: what it started and what works in its folder (SHEP-325's also)
  expect(ids({}, 'blog')).toBe('ACF')
  expect(ids({}, 'vshop')).toBe('DE')
  expect(ids({ hideDone: true })).toBe('ABCDEF')
  expect(ids({ hideDone: true }, 'shop')).toBe('AB')
  // picking Done again shows them
  expect(toggle({ ...NO_FILTER, hideDone: true }, 'state', 'done')).toEqual({ ...NO_FILTER, state: ['done'] })
  expect(toggle(toggle(NO_FILTER, 'machine', 'vm'), 'machine', 'vm')).toEqual(NO_FILTER)
})

test('chips: one per choice that is on, each one takes itself off', () => {
  const f: TaskFilter = { state: ['working'], machine: ['vm'], space: ['shop', 'home'], repo: ['vm:/srv/shop'], allSpaces: true, hideDone: true }
  const chips = chipsOf(snap, f, 'blog')
  // fork UI 13: in the sheet's order, Project, Space, Machine, State
  expect(chips.map((c) => c.label)).toEqual(['All spaces', 'Done hidden', 'shop', 'shop', 'Everything', 'vm', 'Working'])
  let g = f
  for (const c of chips) g = c.off(g)
  expect(g).toEqual(NO_FILTER)
  expect(chipsOf(snap, NO_FILTER, 'shop')).toEqual([])
})

// dmalis/shepherdr#756: what the red count counts (web/shared/attention.ts): D stopped on an error is its Assistant's
// first, quiet, never counted
test('the count follows what the list shows: what needs you in it', () => {
  expect(filterCount(snap, NO_FILTER, 'home')).toBe(2)
  expect(filterCount(snap, NO_FILTER, 'shop')).toBe(1)
  expect(filterCount(snap, { ...NO_FILTER, allSpaces: true }, 'shop')).toBe(2)
  expect(filterCount(snap, { ...NO_FILTER, repo: ['vm:/srv/shop'] }, 'home')).toBe(0)
  expect(filterCount(snap, { ...NO_FILTER, repo: ['mini:/w/site'] }, 'home')).toBe(1)
  expect(filterCount(snap, { ...NO_FILTER, machine: ['vm'] }, 'home')).toBe(0)
  expect(filterCount(snap, { ...NO_FILTER, machine: ['mini'] }, 'home')).toBe(2)
  expect(filterCount(snap, { ...NO_FILTER, state: ['working'] }, 'home')).toBe(0)
})

test('the choices come from the tasks there are; a space keeps its machine to tell two shops apart', () => {
  expect(choices(snap, 'state', NO_FILTER).map((c) => `${c.label} ${c.n}`)).toEqual(['Working 1', 'Ready for review 1', 'Up next 1', 'Scheduled 1', 'Stopped 1', 'Done 1', 'Archived 1'])
  expect(choices(snap, 'machine', NO_FILTER).map((c) => `${c.label} ${c.n}`)).toEqual(['mini 6', 'vm 2'])
  expect(choices(snap, 'space', NO_FILTER).map((c) => `${c.label} ${c.machine}`)).toEqual(['Everything mini', '#shop mini', '#blog mini', '#shop vm'])
})

test('a kept filter that is broken or from an older build counts as nothing picked', () => {
  expect(clean(undefined)).toEqual(NO_FILTER)
  expect(clean({ state: 'done' as never, machine: [1, 'vm'] as never, allSpaces: 'yes' as never })).toEqual({ ...NO_FILTER, machine: ['vm'] })
})

test('Repo is one more group (SHEP-325): picks add up, it narrows the others', () => {
  expect(ids({ repo: ['vm:/srv/shop'] })).toBe('DE')
  expect(ids({ repo: ['vm:/srv/shop', 'mini:/w/site'] })).toBe('ADE')
  expect(ids({ repo: ['vm:/srv/shop'], state: ['scheduled'] })).toBe('E')
  // fork UI 13: no machine beside a name on one machine only
  expect(choices(snap, 'repo', NO_FILTER).map((c) => `${c.label} ${c.machine ?? ''} ${c.n}`)).toEqual(['shop  2', 'site  1'])
  expect(chipsOf(snap, { ...NO_FILTER, repo: ['mini:/w/site'] }, 'shop').map((c) => [c.label, c.icon])).toEqual([['site', 'folder']])
})

// SHEP-354: a task whose space was removed comes with no space (''); the Space group showed it as a row with no name
test('no blank choices: a task with no space, machine or repo adds no empty row', () => {
  const s = { ...snap, tasks: [...snap.tasks, task('Z', '', 'done', { on: '' })] } as Snapshot
  for (const key of ['state', 'machine', 'space', 'repo'] as const) {
    const all = choices(s, key, NO_FILTER)
    expect(all.length).toBeGreaterThan(0)
    for (const c of all) {
      expect(c.id.trim()).not.toBe('')
      expect(c.label.trim()).not.toBe('')
    }
  }
  // a blank pick kept from before is no row either
  expect(choices(s, 'space', { ...NO_FILTER, space: [''] }).some((c) => !c.id)).toBe(false)
})
