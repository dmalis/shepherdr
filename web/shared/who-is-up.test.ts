// Tasks grouped by who's up. The developer, on Tasks › Now (All) on the phone, seeing one "Working · 7" that mixed a
// task waiting for GitHub's checks, three waiting their turn to land, one parked on a token only they can make and one
// holding for a Shepherdr fix: "I want to have only tasks that really need me or assistants or other tasks waiting.
// Show it like this too so I do understand what each is there for." Expected values come from that ask, never read back
// from the code under test.
import { describe, expect, test } from 'bun:test'
import { attentionOf, withActions, yours } from './attention.ts'
import { needsCount, nowGroups, statusWord, taskLine } from './view.ts'
import { taskReplies } from '../plugins/chat/task-replies.ts'
import { day } from '../../core/tasks.js'
import type { Need, Place, Snapshot, Task, WaitRecord, WaitsOn } from './types.ts'

const MIN = 60_000
const T0 = 1_796_400_000_000
const NOW = T0 + 90 * MIN
const place = (id: string) => ({ id, name: id, chat: `${id}/assistant`, machine: 'mac', shepherdr: 'running' }) as unknown as Place
const inferred = (t: Task): Need => ({ id: 'attention', chat: `${t.id}/worker`, place: t.place, task: t.id, at: t.needsAt!, assistantFirst: true })
/** a reply wait its Assistant answered (shepherdr-task answer: a settled hand-up), with whose step it waits on now */
const answered = (id: string, first: number, on?: WaitsOn): WaitRecord =>
  ({ id, gen: 1, kind: 'reply', first, deadline: first + 10 * MIN, up: { at: first + MIN, what: 'x', lead: id, settled: first + MIN }, ...(on ? { on } : {}) }) as WaitRecord
const waiting = (id: string, o: Partial<Task> = {}) =>
  ({ id, name: id, place: 'shop', status: 'need', at: T0, needsAt: T0 + 5 * MIN, report: { msg: 'Parked: waits on owner' }, ...o }) as unknown as Task
const task = (id: string, o: Partial<Task> = {}) => ({ id, name: id, place: 'shop', status: 'work', at: T0, ...o }) as unknown as Task
const shown = (tasks: Task[]) => {
  const s = { host: 'mac', machines: [{ machine: 'mac', name: 'mac', here: true, status: 'on' }], places: [place('shop')], tasks,
    needs: tasks.filter((t) => t.status === 'need').map(inferred) } as unknown as Snapshot
  return withActions(s, attentionOf({ ...s, attention: undefined }, NOW))
}
const groups = (s: Snapshot) => nowGroups(s.tasks).filter((g) => g.tasks.length).map((g) => [g.name, g.tasks.map((t) => t.id)])
const row = (s: Snapshot, id: string) => s.tasks.find((t) => t.id === id)!

describe("Tasks › Now groups each task by whom it waits on, a heading each, the empty ones left out", () => {
  // the screenshot's seven, plus one its Assistant settles and one queued behind another task
  const seven = () => shown([
    task('CHECKS', { status: 'work', checksWait: { state: 'running', line: "Waiting for GitHub's checks", next: '', passed: 1, total: 3, more: false, auto: true, runs: [] } }),
    task('LAND-1', { landsAfter: true, report: { msg: 'Waits its turn to land: 2nd in line, after Fix A' } as Task['report'] }),
    task('LAND-2', { landsAfter: true }),
    task('LAND-3', { landsAfter: true }),
    waiting('TOKEN', { wait: answered('w-token', T0 + 5 * MIN, { whose: 'developer', what: 'Make a new Cloudflare token with DNS edit', at: T0 + 6 * MIN }) }),
    waiting('FIX', { report: { msg: 'Holding for Shepherdr fix' } as Task['report'], wait: answered('w-fix', T0 + 5 * MIN, { whose: 'shepherdr', what: 'the uninstall fix being installed', at: T0 + 6 * MIN }) }),
    waiting('DECIDE', { report: { msg: "Waiting for Shepherdr's decision" } as Task['report'], wait: { id: 'w-dec', gen: 1, kind: 'reply', first: NOW - 3 * MIN, deadline: NOW + 7 * MIN } as WaitRecord }),
    task('BUILD', { report: { msg: 'Writing tests' } as Task['report'] }),
    task('AFTER', { status: 'queued', afterTitle: 'Fix A' }),
    task('LATER', { status: 'todo' }),
  ])

  test('the token is Needs you; a wait its Assistant settles, one on others, then the agents at work', () => {
    expect(groups(seven())).toEqual([
      ['Needs you', ['TOKEN']],
      ['Waiting on an Assistant', ['DECIDE']],
      ['Waiting on another task or project', ['LAND-1', 'LAND-2', 'LAND-3', 'FIX', 'AFTER']],
      ['Working', ['CHECKS', 'BUILD']],
      ['Up next', ['LATER']],
    ])
  })

  test("a step only the developer can take is theirs: red, counted, its row says the step", () => {
    const s = seven()
    expect(yours(s, undefined, NOW).map((a) => a.task)).toEqual(['TOKEN'])
    expect(needsCount(s)).toBe(1)
    expect(taskLine(row(s, 'TOKEN'))).toBe('Make a new Cloudflare token with DNS edit')
    expect(statusWord(row(s, 'TOKEN')).tone).toBe('ask')
  })

  test('a Shepherdr fix, another task or project: whom it waits on, then what; quiet, never late, never counted', () => {
    const s = seven()
    expect(taskLine(row(s, 'FIX'))).toBe('Waits for a Shepherdr fix · the uninstall fix being installed')
    expect(statusWord(row(s, 'FIX'))).toEqual({ word: 'Waits for a Shepherdr fix', tone: 'mute' })
    expect(row(s, 'FIX').action?.late).toBeUndefined()
    const other = shown([waiting('DEP', { wait: answered('w-dep', T0, { whose: 'project', what: 'the API project ships /v2', at: T0 + MIN }) })])
    expect(taskLine(row(other, 'DEP'))).toBe('Waits on another project · the API project ships /v2')
    expect(groups(other)).toEqual([['Waiting on another task or project', ['DEP']]])
    expect(needsCount(other)).toBe(0)
  })

  test('each landing row keeps its place in line as its words', () => {
    expect(taskLine(row(seven(), 'LAND-1'))).toBe('Waits its turn to land: 2nd in line, after Fix A')
    expect(taskLine(row(seven(), 'AFTER'))).toBe('Starts after Fix A')
  })

  test('a base branch that is red holds the task on another change', () => {
    const s = shown([task('RED', { baseWait: { line: 'main is red' } as unknown as Task['baseWait'] })])
    expect(groups(s)).toEqual([['Waiting on another task or project', ['RED']]])
  })

  test('the words alone never move a task: "Parked: waits on owner" with no record stays its Assistant\'s', () => {
    const s = shown([waiting('WORDS', { wait: answered('w-words', T0) })])
    expect(groups(s)).toEqual([['Waiting on an Assistant', ['WORDS']]])
    expect(needsCount(s)).toBe(0)
  })
})

describe('a task the developer parked on purpose (answer --waits-on parked)', () => {
  // the audit's case: they answered "Park it for now" and its agent acked at 08:08
  const at = T0 + 8 * MIN
  const s = () => shown([waiting('PARK', { report: { msg: 'Parked: waits on owner' } as Task['report'],
    wait: answered('w-park', T0, { whose: 'parked', what: 'resumes when you say go, once the new token is made', at }) }), task('BUILD', { report: { msg: 'Writing tests' } as Task['report'] })])

  test('Parked by you, since when and what resumes it, in Paused: out of Working, Needs you and every count', () => {
    const x = s()
    expect(groups(x)).toEqual([['Working', ['BUILD']], ['Paused', ['PARK']]])
    expect(taskLine(row(x, 'PARK'))).toBe(`Parked by you since ${day(at)} · resumes when you say go, once the new token is made`)
    expect(statusWord(row(x, 'PARK'))).toEqual({ word: 'Parked by you', tone: 'mute' })
    expect(needsCount(x)).toBe(0)
    expect(yours(x, undefined, NOW)).toEqual([])
    expect(row(x, 'PARK').action?.late).toBeUndefined()
  })

  test('its chat offers no reply bubbles: nothing waits on a reply', () => {
    expect(taskReplies({ id: 'm', texts: ['Park it for now'] }, row(s(), 'PARK'))).toBeNull()
  })
})

describe('Waits wake when they clear (dmalis/shepherdr#1121): a wait on a condition Shepherdr re-checks', () => {
  // "Fix the uninstall call flood" held for a Shepherdr fix being installed, with the wait only in chat: now its
  // Assistant records it (answer --until install:<commit>) and the row shows whose step it is, since when, and what
  // Shepherdr's last check found
  const until = (deadline: number) => ({ whose: 'shepherdr' as const, what: 'Shepherdr at or after abcdef123456 installed', at: T0 + 10 * MIN,
    until: { id: 'u1', kind: 'install' as const, ref: 'abcdef1234567890', at: T0 + 10 * MIN, deadline, checked: NOW - MIN, seen: 'installed is 0123456789ab, still before abcdef123456' } })

  test('its owner, its age from when it was recorded, and its last check on the row; quiet before its deadline', () => {
    const s = shown([waiting('FIX', { wait: answered('w-fix', T0 + 5 * MIN, until(NOW + 30 * MIN)) })])
    const a = row(s, 'FIX').action!
    expect(a.on).toBe('shepherdr')
    expect(a.since).toBe(T0 + 10 * MIN)
    expect(a.what).toBe('Shepherdr at or after abcdef123456 installed · installed is 0123456789ab, still before abcdef123456')
    expect(a.late).toBeUndefined()
    expect(needsCount(s)).toBe(0)
  })

  test("answered or not, it turns late at its own deadline, still Shepherdr's, never the developer's", () => {
    const s = shown([waiting('FIX', { wait: answered('w-fix', T0 + 5 * MIN, until(NOW - MIN)) })])
    expect(row(s, 'FIX').action?.late).toBe(true)
    expect(row(s, 'FIX').action?.owner).toBe('shepherdr')
    expect(needsCount(s)).toBe(0)
  })

  test('once it cleared it is an ordinary answered wait again: quiet, its words without the check', () => {
    const on = until(NOW - MIN)
    const s = shown([waiting('FIX', { wait: answered('w-fix', T0 + 5 * MIN, { ...on, until: { ...on.until, cleared: { at: NOW - MIN, what: 'installed' } } }) })])
    expect(row(s, 'FIX').action?.late).toBeUndefined()
    expect(row(s, 'FIX').action?.what).toBe('Shepherdr at or after abcdef123456 installed')
  })
})
