// #965 (#834's must-keep): Needs you lists only what is the developer's. The developer's words, on a phone screenshot of
// Needs you · 4 with none theirs: "this is what i need to see 99% of the time. Waiting on shep or other task or process.
// And not me". A wait on Shepherdr says so with since when; past its Late after, once its question was sent again (or
// can't be sent), it is stalled, with its cause (VISION promise 1). Expected values are written from the issue, never
// read back from the code under test.
import { describe, expect, test } from 'bun:test'
import { attentionOf, withActions, yours } from './attention.ts'
import { needsYou } from './needs.ts'
import { needsCount, nowGroups, statusWord, taskLine } from './view.ts'
import { day } from '../../core/tasks.js'
import type { DeliveryCheck, Need, Place, Snapshot, Task, WaitRecord } from './types.ts'

const MIN = 60_000
const T0 = 1_796_300_000_000
const NOW = T0 + 57 * MIN
const place = (id: string) => ({ id, name: id, chat: `${id}/assistant`, machine: 'mac', shepherdr: 'running' }) as unknown as Place
const snapOf = (tasks: Task[], needs: Need[]) =>
  ({ host: 'mac', machines: [{ machine: 'mac', name: 'mac', here: true, status: 'on' }], places: [place('data'), place('auth'), place('shop')], tasks, needs }) as unknown as Snapshot
const inferred = (t: Task): Need => ({ id: 'attention', chat: `${t.id}/worker`, place: t.place, task: t.id, at: t.needsAt!, assistantFirst: true })
const wait = (id: string, first: number, o: Partial<WaitRecord> = {}) => ({ id, gen: 1, kind: 'reply', first, deadline: first + 10 * MIN, ...o }) as WaitRecord
/** a worker waiting on its Assistant's landing decision since `first` (its Late after: 10 minutes) */
const deciding = (id: string, sp: string, first: number, o: Partial<Task> = {}) =>
  ({ id, name: id, place: sp, status: 'need', at: T0 - 60 * MIN, needsAt: first, report: { msg: "Waiting for Shepherdr's decision" }, wait: wait(`w-${id}`, first), ...o }) as unknown as Task
const shown = (s: Snapshot) => withActions(s, attentionOf({ ...s, attention: undefined }, NOW))
const rowOf = (s: Snapshot, id: string) => shown(s).tasks.find((t) => t.id === id)!
const check = (o: Partial<DeliveryCheck>): DeliveryCheck => ({ found: 'typed', since: NOW - 8 * MIN, ...o })

describe("Needs you lists only what is the developer's; a wait shows whom it waits on (#965)", () => {
  // the screenshot: three tasks in three spaces waiting 34 to 57 minutes for a landing decision, and one done task
  // waiting for its later steps
  const four = () => {
    const a = deciding('BD-201', 'data', NOW - 57 * MIN)
    const b = deciding('AU-15', 'auth', NOW - 41 * MIN)
    const c = deciding('SHOP-9', 'shop', NOW - 34 * MIN)
    const d = deciding('SHOP-4', 'shop', NOW - 20 * MIN, { report: { msg: 'Done; waiting for steps 2-4' } as Task['report'], wait: wait('w-SHOP-4', NOW - 20 * MIN, { deadline: NOW + 10 * MIN }) })
    return snapOf([a, b, c, d], [a, b, c, d].map(inferred))
  }

  test('the four rows come out of Needs you: nothing counts, nothing is red', () => {
    const s = four()
    expect(yours(s, undefined, NOW)).toEqual([])
    expect(needsYou(s, {}, NOW)).toEqual([])
    expect(needsCount(shown(s))).toBe(0)
    expect(nowGroups(shown(s).tasks).find((g) => g.name === 'Needs you')?.tasks ?? []).toEqual([])
  })

  test('each says it waits on Shepherdr, since when, and keeps its own words after', () => {
    const s = four()
    expect(taskLine(rowOf(s, 'BD-201'))).toBe(`Waiting on Shepherdr since ${day(NOW - 57 * MIN)}`)
    expect(taskLine(rowOf(s, 'SHOP-4'))).toBe(`Waiting on Shepherdr since ${day(NOW - 20 * MIN)} · Done; waiting for steps 2-4`)
    for (const id of ['BD-201', 'AU-15', 'SHOP-9', 'SHOP-4']) expect(statusWord(rowOf(s, id)).tone).not.toBe('ask')
    // on time, it is quiet; late (and not yet stalled), amber
    expect(statusWord(rowOf(s, 'SHOP-4'))).toEqual({ word: 'Waiting on Shepherdr', tone: 'mute' })
    expect(statusWord(rowOf(s, 'BD-201'))).toEqual({ word: `Waiting on Shepherdr since ${day(NOW - 57 * MIN)}`, tone: 'warn' })
  })
})

describe('a late wait whose question was sent again, or cannot be sent, is stalled, with its cause (#965)', () => {
  const first = NOW - 40 * MIN
  const one = (c?: DeliveryCheck, sp = 'data') => {
    const t = deciding('BD-201', sp, first, { wait: wait('w-BD-201', first, c ? { check: c } : {}) })
    return snapOf([t], [inferred(t)])
  }

  test('idle with the question in hand: sent once more, then stalled, saying so', () => {
    const s = one(check({ found: 'typed', resent: NOW - 6 * MIN }))
    const row = rowOf(s, 'BD-201')
    expect(statusWord(row)).toEqual({ word: 'Stalled', tone: 'warn' })
    expect(taskLine(row)).toBe(`Stalled · Shepherdr hasn't answered since ${day(first)} · it is idle: the question reached it and was sent again at ${day(NOW - 6 * MIN)}`)
    // still not the developer's: a stall is shown, never counted
    expect(yours(s, undefined, NOW)).toEqual([])
    expect(needsCount(shown(s))).toBe(0)
  })

  test("its question never reached it: sent again, then stalled", () => {
    expect(taskLine(rowOf(one(check({ found: 'not-typed', resent: NOW - 3 * MIN })), 'BD-201')))
      .toBe(`Stalled · Shepherdr hasn't answered since ${day(first)} · the question never reached it; sent again at ${day(NOW - 3 * MIN)}`)
  })

  test('its retry queued and not typed in yet: stalled, saying it is being sent again', () => {
    expect(taskLine(rowOf(one(check({ found: 'not-typed', retry: NOW - 4 * MIN })), 'BD-201')))
      .toBe(`Stalled · Shepherdr hasn't answered since ${day(first)} · the question never reached it; sending it again since ${day(NOW - 4 * MIN)}`)
  })

  test("behind the developer's own unsent words: stalled at once, naming the one thing that's theirs", () => {
    expect(taskLine(rowOf(one(check({ found: 'developer-typing', since: NOW - 8 * MIN })), 'BD-201')))
      .toBe(`Stalled · Shepherdr hasn't answered since ${day(first)} · unsent words in its message box since ${day(NOW - 8 * MIN)} hold its messages: send or clear them in its terminal`)
  })

  test('no Shepherdr reachable for its space: stalled at once', () => {
    expect(taskLine(rowOf(one(check({ found: 'no-assistant' })), 'BD-201')))
      .toBe(`Stalled · Shepherdr hasn't answered since ${day(first)} · no Shepherdr could be reached for its space`)
  })

  test('checked, not yet sent again (its Shepherdr at work): late, not stalled', () => {
    const row = rowOf(one(check({ found: 'typed' })), 'BD-201')
    expect(statusWord(row).word).toBe(`Waiting on Shepherdr since ${day(first)}`)
    expect(row.action?.stalled).toBeUndefined()
  })

  test('a check from before its deadline passed, or on a wait not late, never stalls it', () => {
    const early = deciding('BD-201', 'data', NOW - 5 * MIN, { wait: wait('w-BD-201', NOW - 5 * MIN, { check: check({ resent: NOW - MIN }) }) })
    expect(rowOf(snapOf([early], [inferred(early)]), 'BD-201').action?.stalled).toBeUndefined()
  })
})

// "One wait, one since": the live case read "Waiting on Shepherdr since 17:55", then 18:06 after an install while the
// same wait went on. A task's run of waits keeps when it began (its record's began); its row, header and Needs say that
describe('one wait, one since', () => {
  test('a newer question of the same run says since the run began, never since the newer one', () => {
    const began = NOW - 50 * MIN, first = NOW - 15 * MIN
    const t = deciding('BD-201', 'data', first, { wait: wait('w-BD-201', first, { gen: 4, began }) })
    const row = rowOf(snapOf([t], [inferred(t)]), 'BD-201')
    expect(taskLine(row)).toBe(`Waiting on Shepherdr since ${day(began)}`)
    expect(statusWord(row).word).toBe(`Waiting on Shepherdr since ${day(began)}`)
    expect(row.action?.since).toBe(began)
  })

  test('lateness stays the newer question’s own: a new one not yet past its Late after is not late', () => {
    const t = deciding('BD-201', 'data', NOW - 2 * MIN, { wait: wait('w-BD-201', NOW - 2 * MIN, { gen: 4, began: NOW - 50 * MIN }) })
    expect(rowOf(snapOf([t], [inferred(t)]), 'BD-201').action?.late).toBeUndefined()
  })
})
