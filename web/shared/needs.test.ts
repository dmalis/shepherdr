// Needs, step 1 (web/shared/needs.ts, needs-compare.ts): the rule, the record read from today's state, and the
// comparison with today's counts. Each expected value is written here from the spec's table and the person's words,
// never read back from the code under test.
import { describe, expect, test } from 'bun:test'
import RULE from './needs-rule.json'
import { asked } from '../../test/e2e/snapshot.ts'
import { HOLDS, SOURCES, acceptOf, needsOf, needsYou, rule, tasksNeedingYou, whoseCall, type Hold, type RuleFacts, type Source } from './needs.ts'
import { FIXES, compareWithToday } from './needs-compare.ts'
import { maySettle } from './may-settle.ts'
import { Position } from './protocol-gen.ts'
import { plainAskOf } from './plain-ask.ts'
import { attentionOf, taskAlerts, withActions } from './attention.ts'
import { needsCount, nowGroups, statusWord, taskLine } from './view.ts'
import { openQuestions } from './open-questions.ts'
import { day } from '../../core/tasks.js'
import { snapshot as demoDay } from '../demo/data.ts'
import type { Need, Place, Snapshot, Task, WaitRecord } from './types.ts'

const T0 = 1_000_000_000
const NOW = T0 + 60_000
const ASSISTANT = 'shop/assistant'
const place = (o: Record<string, unknown> = {}) => ({ id: 'shop', name: 'shop', chat: ASSISTANT, machine: 'mac', shepherdr: 'running', ...o }) as unknown as Place
const task = (id: string, o: Partial<Task> = {}) => ({ id, name: id, place: 'shop', status: 'work', at: T0, ...o }) as Task
const snapOf = (o: Partial<Snapshot> & { places?: unknown[] } = {}) =>
  ({ host: 'mac', machines: [{ machine: 'mac', name: 'mac', here: true, status: 'on' }], places: [place()], tasks: [], needs: [], ...o }) as unknown as Snapshot
/** an inferred wait the space's Assistant handles first, as the service makes it (service/compat.ts) */
const inferred = (t: string): Need => ({ id: 'attention', chat: `${t}/worker`, place: 'shop', task: t, at: T0, assistantFirst: true })
const wait = (id: string, o: Partial<WaitRecord> = {}) => ({ id, gen: 1, first: T0, deadline: T0 + 3_600_000, ...o }) as WaitRecord
const levels = (s: Snapshot) => needsOf(s, {}, NOW).map((n) => [n.id, n.source, n.level, n.owner])

describe('the rule: one table, settings to owner and level', () => {
  const cases: [string, RuleFacts, 1 | 2 | 3 | 4 | null][] = [
    // row 1, the person's four: their own prompt, a merge held for their Accept, a setting only they may make, their hands
    ["an agent's own trust, permission or sign-in prompt", { source: 'prompt' }, 1],
    ["a space's Assistant stopped or waiting on its screen: no Assistant runs there", { source: 'chat', up: 'no-shepherdr' }, 2],
    ['a step for their hands', { source: 'hands' }, 1],
    ['a settings change only they may approve', { source: 'override' }, 1],
    ...(['vision', 'ask-first', 'merge-accept', 'proof', 'on-hold', 'review-refused', 'review-skipped', 'review-without'] as Hold[])
      .map((hold): [string, RuleFacts, 1] => [`a ${hold} hold`, { source: 'hold', hold }, 1]),
    // row 2: handed up, no Assistant, or nobody says whose (a deadline passing is none: #883)
    ['a wait the Assistant handles', { source: 'wait' }, 4],
    ['a wait the Assistant handed up', { source: 'hand-up', up: 'asked' }, 2],
    ['a wait with no Assistant running', { source: 'wait', up: 'no-shepherdr' }, 2],
    ['a wait no source says whose', { source: 'wait', up: 'unclaimed' }, 2],
    ["the Assistant's own question card", { source: 'ask', up: 'asked' }, 2],
    // row 3: a decision the settings leave to the person; a guidance ask is not one
    ['a decision under Who decides = you', { source: 'triage', decision: true, decides: 'person' }, 3],
    ['a decision under Who decides = Assistant', { source: 'triage', decision: true, decides: 'assistant' }, 4],
    ['a guidance ask under Who decides = you', { source: 'wait', decision: false, decides: 'person' }, 4],
    // #603: Who decides (Approvals) never saved is its default, Auto: the Assistant's (web/shared/decides.ts)
    ['a decision with Who decides never saved', { source: 'triage', decision: true }, 4],
    // quiet holds never reach the person by themselves
    ['a red main', { source: 'hold', hold: 'main-red' }, 4],
    ['a moved base', { source: 'hold', hold: 'base-moved' }, 4],
    ['the launch gate', { source: 'hold', hold: 'launch' }, 4],
    ['a red main the Assistant handed up', { source: 'hold', hold: 'main-red', up: 'asked' }, 2],
    ['a held reviewer while its task works', { source: 'review' }, 4],
    // Ban risk follows its switch
    ['ban risk at Ask me', { source: 'hold', hold: 'ban-risk', banRisk: 'ask' }, 1],
    // #603: never saved is its default, My Assistant decides (web/shared/landing.ts)
    ['ban risk with the switch never saved', { source: 'hold', hold: 'ban-risk' }, 4],
    ['ban risk at My Assistant decides', { source: 'hold', hold: 'ban-risk', banRisk: 'decides' }, 4],
    ['ban risk the Assistant handed up', { source: 'hold', hold: 'ban-risk', banRisk: 'decides', up: 'asked' }, 2],
    ['ban risk Off', { source: 'hold', hold: 'ban-risk', banRisk: 'off' }, null],
    // When review isn't fully green follows its switch; the three other review holds follow none
    ['review not green at Ask me', { source: 'hold', hold: 'review-not-green', reviewNotGreen: 'ask' }, 1],
    ['review not green, Decides, Who decides = you', { source: 'hold', hold: 'review-not-green', reviewNotGreen: 'decides', decides: 'person' }, 3],
    ['review not green, Decides, Who decides = Assistant', { source: 'hold', hold: 'review-not-green', reviewNotGreen: 'decides', decides: 'assistant' }, 4],
    ['review not green at Merge anyway', { source: 'hold', hold: 'review-not-green', reviewNotGreen: 'merge' }, null],
    // never saved: the switch's default is Shepherdr decides (web/shared/landing.ts), so the Assistant's
    ['review not green never saved, Who decides = Assistant', { source: 'hold', hold: 'review-not-green', decides: 'assistant' }, 4],
    ['review not green never saved, Who decides = you', { source: 'hold', hold: 'review-not-green', decides: 'person' }, 3],
    ['review not green never saved, Who decides never saved', { source: 'hold', hold: 'review-not-green' }, 4],   // #603: Auto
    ['a refused reviewer at Merge anyway', { source: 'hold', hold: 'review-refused', reviewNotGreen: 'merge' }, 1],
    ['a skipped reviewer at Merge anyway', { source: 'hold', hold: 'review-skipped', reviewNotGreen: 'merge' }, 1],
    ['a hand-in without review at Merge anyway', { source: 'hold', hold: 'review-without', reviewNotGreen: 'merge' }, 1],
  ]
  for (const [what, facts, row] of cases)
    test(`${what}: ${row === null ? 'no need' : `row ${row}`}`, () => {
      const r = rule(facts)
      if (row === null) return expect(r).toBeNull()
      expect(r).toEqual({ row, level: row === 4 ? 1 : 2, owner: row === 4 ? 'assistant' : 'person' })
    })

  test("row 1 is the person's four and nothing else: every other source and hold, alone, is quiet", () => {
    const four = new Set<string>(['prompt', 'hands', 'override'])
    const theirs = new Set<string>(['vision', 'ask-first', 'merge-accept', 'proof', 'on-hold', 'review-refused', 'review-skipped', 'review-without'])
    for (const source of SOURCES.filter((s) => s !== 'hold' && !four.has(s))) expect(rule({ source })!.level).toBe(1)
    for (const hold of HOLDS.filter((h) => !theirs.has(h) && h !== 'ban-risk' && h !== 'review-not-green')) expect(rule({ source: 'hold', hold })!.level).toBe(1)
  })

  test('the table file and the closed lists name the same sources and holds, so a new one fails here', () => {
    expect(RULE.sources).toEqual([...SOURCES])
    expect(RULE.holds).toEqual([...HOLDS])
    for (const s of RULE.rows['1'].sources) expect(SOURCES).toContain(s as Source)
    for (const h of RULE.rows['1'].holds) expect(HOLDS).toContain(h as Hold)
  })
})

describe("needsOf: today's state, one record each", () => {
  test('a prompt, a Ready task and a settings request are the person\'s; a quiet wait is the Assistant\'s', () => {
    const s = snapOf({
      tasks: [task('A', { status: 'need' }), task('B', { status: 'ready', needsAt: T0 + 1 }), task('C', { status: 'need', settings: { overrideAsks: [{ id: 'r1', field: 'review', value: 'on', by: 'worker', at: T0 + 2 }] } as Task['settings'] })],
      needs: [{ id: 'q1', chat: 'A/worker', place: 'shop', task: 'A', at: T0, question: { id: 'q1', title: 'Which DB?', kind: 'Question', to: 'A/worker', choices: [] } } as unknown as Need, inferred('C')],
    })
    expect(levels(s)).toEqual([
      ['need:A/worker:q1', 'prompt', 2, 'person'],
      ['wait:C:1000000000', 'wait', 1, 'assistant'],
      ['hold:merge-accept:B:1000000001', 'hold', 2, 'person'],
      ['override:C:r1', 'override', 2, 'person'],
    ])
    expect(needsOf(s, {}, NOW).find((n) => n.task === 'B')!.hold).toBe('merge-accept')
  })

  test('On hold and a vision hold keep their own reasons', () => {
    const s = snapOf({ tasks: [task('A', { settings: { onHold: 'Held for your Accept', onHoldAt: T0 } as Task['settings'] }), task('B', { status: 'ready', needsAt: T0, visionHeld: { head: 'h', base: 'b' } })] })
    expect(needsOf(s, {}, NOW).map((n) => [n.task, n.hold, n.level])).toEqual([['A', 'on-hold', 2], ['B', 'vision', 2]])
  })

  test("today's wait cases hold: a statement is never late, a late wait stays quiet (#883), a taken-back hand-up is quiet, a landing record is quiet a moment", () => {
    const past = T0 + 3_600_001
    const one = (t: Task, now = NOW) => needsOf(snapOf({ tasks: [t], needs: [inferred(t.id)] }), {}, now)[0]!
    expect(one(task('A', { status: 'need', wait: wait('w', { statement: true }) }), past)).toMatchObject({ level: 1 })
    expect(one(task('A', { status: 'need', wait: wait('w', { statement: true }) }), past).late).toBeUndefined()
    expect(one(task('A', { status: 'need', wait: wait('w') }), past)).toMatchObject({ level: 1, owner: 'assistant', late: true })
    expect(one(task('A', { status: 'need', wait: wait('w', { up: { at: T0, what: 'Which DB?', lead: 'w', settled: T0 + 5 } }) })).level).toBe(1)
    expect(one(task('A', { status: 'need', wait: wait('w', { up: { at: T0, what: 'Which DB?', lead: 'w' } }) }))).toMatchObject({ source: 'hand-up', level: 2, up: 'asked' })
    expect(one(task('A', { status: 'need', waitPending: NOW - 1000 })).level).toBe(1)
    // with no Assistant running in its space, the same wait is the person's at once
    const none = snapOf({ places: [place({ shepherdr: 'stopped' })], tasks: [task('A', { status: 'need', wait: wait('w') })], needs: [inferred('A')] })
    expect(needsOf(none, {}, NOW)[0]).toMatchObject({ level: 2, up: 'no-shepherdr' })
  })

  test('the sources that go around today\'s rule are quiet needs of their task: a red main, a held reviewer', () => {
    const s = snapOf({ tasks: [task('A', { status: 'ready', accepting: true, baseWait: { line: 'main is red', base: 'main', state: 'red', since: T0 } }), task('B', { reviewerHeld: [{ who: 'codex', why: 'Waits on its trust screen' }] })] })
    expect(needsOf(s, {}, NOW).map((n) => [n.task, n.source, n.hold ?? null, n.level, n.why])).toEqual([
      ['A', 'hold', 'main-red', 1, 'main is red'],
      ['B', 'review', null, 1, 'Waits on its trust screen'],
    ])
    expect(needsYou(s, {}, NOW)).toEqual([])
    expect(compareWithToday(s, {}, NOW).differences).toEqual([])
  })

  test('a task and a space scope read only their own', () => {
    const s = snapOf({ places: [place(), place({ id: 'docs', chat: 'docs/assistant' })], tasks: [task('A', { status: 'ready' }), task('B', { status: 'ready', place: 'docs' })] })
    expect(needsOf(s, { place: 'docs' }, NOW).map((n) => n.task)).toEqual(['B'])
    expect(needsOf(s, { task: 'A' }, NOW).map((n) => n.task)).toEqual(['A'])
  })
})

describe("Needs you holds only what is the developer's (#883)", () => {
  // the developer's words: "needs me means needs me personally as a human. And if something is waiting on Shepherdr
  // decision, then it doesn't need me per se … only when you can't handle it, then it needs me."
  const MIN = 60_000
  const LATE = T0 + 2 * 3_600_000
  // a worker waiting on its Assistant's landing decision, its Late after (5 minutes) long passed
  const deciding = (o: Partial<Task> = {}) => task('A', { status: 'need', needsAt: T0, report: { msg: "Waiting for Shepherdr's decision" } as Task['report'], wait: wait('w1', { deadline: T0 + 5 * MIN }), ...o })
  const day = (s: Snapshot) => withActions(s, attentionOf({ ...s, attention: undefined }, LATE))
  const row = (s: Snapshot) => day(s).tasks.find((t) => t.id === 'A')!

  test("a late Assistant decision isn't counted: it shows as a stall under its task, since when and its cause", () => {
    const s = snapOf({ tasks: [deciding()], needs: [inferred('A')] })
    expect(needsYou(s, {}, LATE)).toEqual([])
    expect(needsOf(s, {}, LATE).map((n) => [n.id, n.source, n.level, n.owner, n.late])).toEqual([['wait:w1', 'wait', 1, 'assistant', true]])
    // the sidebar's count, the Tasks button's and the badge's: nothing
    expect(needsCount(day(s), 'shop')).toBe(0)
    expect(needsCount(day(s))).toBe(0)
    // its row is not under Needs you, and says whom it waits for and since when
    expect(nowGroups(day(s).tasks).find((g) => g.name === 'Needs you')!.tasks).toEqual([])
    expect(taskLine(row(s))).toMatch(/^Waiting on Shepherdr since \S.*\d:\d\d$/)
    expect(statusWord(row(s))).toMatchObject({ tone: 'warn' })
    expect(statusWord(row(s)).word).toMatch(/^Waiting on Shepherdr since /)
    // a cause of its own words stays on the row after it
    const checks = snapOf({ tasks: [deciding({ report: { msg: 'Checks failed on lint' } as Task['report'] })], needs: [inferred('A')] })
    expect(taskLine(row(checks))).toMatch(/^Waiting on Shepherdr since .+ · Checks failed on lint$/)
    // before its Late after it is the Assistant's too, and not late
    expect(needsOf(s, {}, T0 + MIN)[0]).toMatchObject({ level: 1, owner: 'assistant' })
    expect(needsOf(s, {}, T0 + MIN)[0]!.late).toBeUndefined()
  })

  test('a wait the Assistant handed up (shepherdr-task alert) is a need, counted, late or not', () => {
    const up = { at: T0 + MIN, what: 'Merge Doc links?', lead: 'w1' }
    const s = snapOf({ tasks: [deciding({ wait: wait('w1', { deadline: T0 + 5 * MIN, up }) })], needs: [inferred('A')] })
    expect(needsYou(s, {}, LATE).map((n) => [n.id, n.source, n.up, n.why])).toEqual([['wait:w1', 'hand-up', 'asked', 'Merge Doc links?']])
    expect(needsCount(day(s), 'shop')).toBe(1)
    expect(nowGroups(day(s).tasks).find((g) => g.name === 'Needs you')!.tasks.map((t) => t.id)).toEqual(['A'])
    // an agent's own alert about its task reaches the person too
    const alerted = snapOf({ tasks: [task('B', { status: 'work' })], alerts: [{ id: 'al1', task: 'B', title: 'B · Needs a sign-in code', what: 'Needs a sign-in code', at: LATE - MIN, notify: true }] as Snapshot['alerts'] })
    expect(needsYou(alerted, {}, LATE).map((n) => [n.source, n.task])).toEqual([['alert', 'B']])
    expect(needsCount(withActions(alerted, attentionOf(alerted, LATE)), 'shop')).toBe(1)
  })

  test("a trust prompt is the developer's at once, counted", () => {
    const trust = { id: 't1', chat: 'A/worker', place: 'shop', task: 'A', at: T0, question: { id: 't1', title: 'Trust this folder?', kind: 'Question', to: 'A/worker', choices: [], trust: { cli: 'claude', waits: 'its start', allows: 'reading files' } } } as unknown as Need
    const s = snapOf({ tasks: [task('A', { status: 'need' })], needs: [trust] })
    expect(needsYou(s, {}, LATE).map((n) => [n.id, n.source, n.row])).toEqual([['need:A/worker:t1', 'prompt', 1]])
    expect(needsCount(day(s), 'shop')).toBe(1)
  })

  test('with its Assistant not running, the late wait is a need that says so', () => {
    const s = snapOf({ places: [place({ shepherdr: 'stopped' })], tasks: [deciding()], needs: [inferred('A')] })
    const [n] = needsYou(s, {}, LATE)
    expect([n!.id, n!.up, n!.level]).toEqual(['wait:w1', 'no-shepherdr', 2])
    expect(n!.why).toBe("Shepherdr isn't running · Waiting for Shepherdr's decision")
    expect(needsCount(day(s), 'shop')).toBe(1)
    expect(taskLine(row(s))).toBe("Shepherdr isn't running · Waiting for Shepherdr's decision")
    // never "late": it is the developer's now, not a stall
    expect(n!.late).toBeUndefined()
  })

  test('a row never says one thing while counted as another: it names what the developer must do, or the late cause', () => {
    // handed up: its row is the hand-up's question, never the worker's "Waiting for Shepherdr's decision"
    const up = { at: T0 + MIN, what: 'Merge, or one targeted fix?', lead: 'w1' }
    const handed = snapOf({ tasks: [deciding({ wait: wait('w1', { deadline: T0 + 5 * MIN, up }) })], needs: [inferred('A')] })
    expect(needsCount(day(handed), 'shop')).toBe(1)
    expect(taskLine(row(handed))).toBe('Merge, or one targeted fix?')
    // late, its recorded question (a landing decision's typed ask) is its cause on the row
    const q = "Review isn't fully green on 4c1d2e8. Decide its landing."
    const typedAsk = { id: 'w1', q, choices: ['Merge', 'One targeted fix'], first: T0, deadline: T0 + 5 * MIN, landing: true } as Task['typedAsk']
    const late = snapOf({ tasks: [deciding({ typedAsk })], needs: [inferred('A')] })
    expect(taskLine(row(late))).toMatch(new RegExp(`^Waiting on Shepherdr since .+ · ${q.replace(/\./g, '\\.')}$`))
    // and with its Assistant stopped, the need names it after saying so
    const down = snapOf({ places: [place({ shepherdr: 'stopped' })], tasks: [deciding({ typedAsk })], needs: [inferred('A')] })
    expect(needsYou(down, {}, LATE)[0]!.why).toBe(`Shepherdr isn't running · ${q}`)
  })

  test("a typed ask its stopped Assistant can't answer is one need: the tray, the count and Needs you agree", () => {
    // its worker went back to work after asking: no wait holds the task, its ask is still open
    const typedAsk = { id: 'w9', q: 'Keep the old image sizes?', choices: ['Keep them', 'Use thumbnails'], first: T0, deadline: T0 + 5 * MIN } as Task['typedAsk']
    const s = snapOf({ places: [place({ shepherdr: 'stopped' })], tasks: [task('A', { status: 'work', typedAsk })] })
    expect(openQuestions(s, { place: 'shop' }, LATE).map((q) => q.id)).toEqual(['typed:w9'])
    expect(needsYou(s, {}, LATE).map((n) => [n.id, n.up, n.why])).toEqual([['wait:w9', 'no-shepherdr', "Shepherdr isn't running · Keep the old image sizes?"]])
    expect(needsCount(day(s), 'shop')).toBe(1)
    // with its Assistant running it is the Assistant's: in no tray of the developer's, counted nowhere
    const running = snapOf({ tasks: [task('A', { status: 'work', typedAsk })] })
    expect(openQuestions(running, { place: 'shop' }, LATE)).toEqual([])
    expect(needsCount(day(running), 'shop')).toBe(0)
  })

  test("the rule has no deadline row: Late after hands nothing to the developer", () => {
    expect((RULE.rows['2'] as { up: string[] }).up).toEqual(['asked', 'no-shepherdr', 'unclaimed'])
  })
})

describe('the two bugs the developer hit on 2026-12-01', () => {
  // the Assistant's real closing words: they ask nothing
  const words = 'Next is the protocol: how messages travel, when something goes up to you, how you see it was received.'
  const idle = (o: Partial<Snapshot> = {}) => snapOf({ places: [place({ asks: plainAskOf({ who: 'agent', text: words }, 7) })], last: { [ASSISTANT]: 7 }, ...o })

  test("an Assistant's ordinary words raise no need and no red dot (Feedback d712b176f6)", () => {
    const s = idle()
    // today: its words read as an ask, a red dot
    expect(needsCount(s, 'shop')).toBe(1)
    // Needs: nothing
    expect(needsOf(s, {}, NOW)).toEqual([])
    expect(compareWithToday(s, {}, NOW).differences).toEqual([{ kind: 'count', key: 'chat:shop', today: 1, needs: 0, fix: 'words-raise-nothing' }])
  })

  test("the same snapshot with the Assistant's question card gives exactly one need of the person's, source ask", () => {
    const s = idle({ personAsks: [{ id: 'q1', q: 'Merge the zoom patch now?', place: 'shop', at: T0 }] })
    expect(needsYou(s, {}, NOW).map((n) => [n.id, n.source, n.level, n.owner])).toEqual([['ask:q1', 'ask', 2, 'person']])
    expect(compareWithToday(s, {}, NOW).differences).toEqual([])
  })

  test('a task a need of yours holds is under Needs you, even while a quiet wait leads it (Feedback 9376c683d3)', () => {
    const asked = { overrideAsks: [{ id: 'r1', field: 'review_rounds', value: 4, by: 'Assistant', at: T0 + 5 }] } as Task['settings']
    const s = snapOf({ tasks: [task('A', { status: 'need', settings: asked })], needs: [inferred('A')] })
    // today: its quiet wait leads its row, so the task sits under Working, not Needs you
    const c = compareWithToday(s, {}, NOW)
    expect(c.today.tasks).toEqual([])
    // Needs: its settings request is the person's, and holds the task
    expect(needsYou(s, { task: 'A' }, NOW).map((n) => [n.id, n.source])).toEqual([['override:A:r1', 'override']])
    expect([...tasksNeedingYou(s, {}, NOW)]).toEqual(['A'])
    expect(c.differences).toEqual([{ kind: 'task', key: 'A', today: 0, needs: 1, fix: 'task-row-follows-its-need' }])
    // the red count is the same either way: one
    expect([c.today.count, c.needs.count]).toEqual([1, 1])
  })

  test('the same holds for a task the person paused with a request still open', () => {
    const asked = { overrideAsks: [{ id: 'r1', field: 'merge', value: 'auto', by: 'Assistant', at: T0 }] } as Task['settings']
    const s = snapOf({ tasks: [task('A', { status: 'need', stopped: { by: 'you' } as Task['stopped'], settings: asked })] })
    expect(compareWithToday(s, {}, NOW).differences).toEqual([{ kind: 'task', key: 'A', today: 0, needs: 1, fix: 'task-row-follows-its-need' }])
  })
})

test('one hand-up over two tasks is one need, counted once (deep-modules.md decision 9)', () => {
  const up = { at: T0, what: 'Which database for both?', lead: 'w1' }
  const s = snapOf({ tasks: [task('A', { status: 'need', wait: wait('w1', { up }) }), task('B', { status: 'need', wait: wait('w2', { up }) })], needs: [inferred('A'), inferred('B')] })
  expect(needsYou(s, {}, NOW).map((n) => [n.id, n.tasks])).toEqual([['wait:w1', ['A', 'B']]])
  const c = compareWithToday(s, {}, NOW)
  expect([c.today.count, c.needs.count]).toEqual([2, 1])
  expect(c.differences).toEqual([{ kind: 'count', key: 'wait:w1', today: 2, needs: 1, fix: 'one-cause-counts-once' }])
})

describe("the demo's days: Needs' counts differ from today's only by named fixes", () => {
  const MODES = ['normal', 'empty', 'down', 'more', 'long', 'one', 'five', 'post', 'ship', 'machines', 'handup', 'triage', 'drafts', 'cards', 'asks', 'stalls', 'gate', 'law', 'pins', 'pinstop', 'saves', 'personask', 'handupsent', 'mainred', 'landing'] as const
  for (const mode of MODES)
    test(mode, () => {
      const s = demoDay(mode)
      const now = Date.now()
      for (const p of [undefined, ...s.places.map((x) => x.id)]) {
        const c = compareWithToday(s, { place: p }, now)
        expect(c.differences.filter((d) => d.fix === null)).toEqual([])
        for (const d of c.differences) expect(Object.keys(FIXES)).toContain(d.fix!)
      }
      // what this proves: each need's target exists on that day, read off the day itself, not off Needs (that a tap
      // opens it, and under Needs you, is the readers' cutover in step 2): each task it holds is a row the Tasks
      // panel draws today (nowGroups over the day's tasks), else its chat is a space's or a task's chat on that day
      const drawn = new Set(nowGroups(withActions(s, attentionOf(s, now)).tasks, taskAlerts(s, now)).flatMap((g) => g.tasks.map((t) => t.id)))
      const chats = new Set([...s.places.map((p) => p.chat), ...s.tasks.flatMap((t) => (t.agent?.chat ? [t.agent.chat] : []))])
      for (const n of needsYou(s, {}, now)) {
        const rows = n.tasks ?? (n.task ? [n.task] : [])
        if (rows.length) for (const id of rows) expect([n.id, drawn.has(id)]).toEqual([n.id, true])
        else expect([n.id, chats.has(n.chat!)]).toEqual([n.id, true])
      }
    })
})

describe("round 1's findings, as cases", () => {
  test('one hand-up over tasks of two spaces lists each task only in its own space', () => {
    const up = { at: T0, what: 'Which database for both?', lead: 'w1' }
    const s = snapOf({ places: [place(), place({ id: 'docs', chat: 'docs/assistant' })],
      tasks: [task('A', { status: 'need', wait: wait('w1', { up }) }), task('B', { status: 'need', place: 'docs', wait: wait('w2', { up }) })], needs: [inferred('A'), { ...inferred('B'), place: 'docs' }] })
    expect([...tasksNeedingYou(s, { place: 'shop' }, NOW)]).toEqual(['A'])
    expect([...tasksNeedingYou(s, { place: 'docs' }, NOW)]).toEqual(['B'])
    expect([...tasksNeedingYou(s, {}, NOW)]).toEqual(['A', 'B'])
    // in one space, today counts it once there too: no difference
    expect(compareWithToday(s, { place: 'shop' }, NOW).differences).toEqual([])
  })

  test('a vision hold and a proof hold on one Ready head are two needs of the person\'s, each with its own words', () => {
    const ready = (id: string, holds: object) => task(id, { status: 'ready', needsAt: T0, waitsWhy: 'Ready for review', settings: { holds } as Task['settings'] })
    const both = snapOf({ tasks: [ready('A', { vision: 'VISION.md changed: Who it is for', proof: true })] })
    expect(needsYou(both, {}, NOW).map((n) => [n.id, n.hold, n.why])).toEqual([
      ['hold:proof:A:1000000000', 'proof', 'Waiting for proof'],
      ['hold:vision:A:1000000000', 'vision', 'VISION.md changed: Who it is for'],
    ])
    expect(compareWithToday(both, {}, NOW).differences).toEqual([{ kind: 'count', key: 'review:A:1000000000', today: 1, needs: 2, fix: 'each-hold-its-own-need' }])
    // the vision hold clears on the same head: the proof hold keeps its id and its words, and today and Needs agree
    const proof = snapOf({ tasks: [ready('A', { proof: true })] })
    expect(needsYou(proof, {}, NOW).map((n) => [n.id, n.why])).toEqual([['hold:proof:A:1000000000', 'Waiting for proof']])
    expect(compareWithToday(proof, {}, NOW).differences).toEqual([])
  })

  test('a vision hold names the pair it holds: a new head or base is a new need, a sibling clearing keeps it, its saved reason stays', () => {
    const why = 'Waits for your Accept: it changes the project’s vision file.'
    const held = (head: string, holds: object) => snapOf({ tasks: [task('A', { status: 'ready', needsAt: T0, waitsWhy: why, visionHeld: { head, base: 'b' }, settings: { holds } as Task['settings'] })] })
    // as the demo's SHOP-12: only visionHeld and the saved reason
    expect(needsYou(held('h1', {}), {}, NOW).map((n) => [n.id, n.hold, n.why])).toEqual([['hold:vision:A:h1..b', 'vision', why]])
    expect(compareWithToday(held('h1', {}), {}, NOW).differences).toEqual([])
    // the merge guard parks a new head on the same hand-in: a new need
    expect(needsYou(held('h2', {}), {}, NOW).map((n) => n.id)).toEqual(['hold:vision:A:h2..b'])
    // the base moves, the head stays: a new pair to accept, a new need
    const rebased = snapOf({ tasks: [task('A', { status: 'ready', needsAt: T0, waitsWhy: why, visionHeld: { head: 'h1', base: 'b2' } })] })
    expect(needsYou(rebased, {}, NOW).map((n) => n.id)).toEqual(['hold:vision:A:h1..b2'])
    // a proof hold beside it on h1, then cleared: the vision hold's id stays
    expect(needsYou(held('h1', { proof: true }), {}, NOW).map((n) => n.id)).toEqual(['hold:proof:A:1000000000', 'hold:vision:A:h1..b'])
  })

  test('mixed holds each keep their saved words, not the generic ones', () => {
    const waived = 'Waits for you to merge it: one of its reviewers was skipped on your word.'
    const s = snapOf({ tasks: [task('A', { status: 'ready', needsAt: T0, waitsWhy: waived, visionHeld: { head: 'h', base: 'b' }, settings: { holds: { vision: 'VISION.md changed: Who it is for', proof: true, risk: true } } as Task['settings'] })] })
    expect(needsYou(s, {}, NOW).map((n) => [n.hold, n.why])).toEqual([
      ['ban-risk', waived],
      ['proof', 'Waiting for proof'],
      ['vision', 'VISION.md changed: Who it is for'],
    ])
    // a vision hold known only from visionHeld, beside a proof hold whose fixed line is the saved one: each its own
    const pair = snapOf({ tasks: [task('A', { status: 'ready', needsAt: T0, waitsWhy: 'Waits for you to merge it: Proof is on and it has none yet.', visionHeld: { head: 'h', base: 'b' }, settings: { holds: { proof: true } } as Task['settings'] })] })
    expect(needsYou(pair, {}, NOW).map((n) => [n.hold, n.why])).toEqual([
      ['proof', 'Waits for you to merge it: Proof is on and it has none yet.'],
      ['vision', 'Waits for your Accept: it changes the vision file'],
    ])
  })

  test('a risk hold with no saved words is not called a risky change; the plain Accept keeps its saved reason', () => {
    const legacy = snapOf({ tasks: [task('A', { status: 'ready', needsAt: T0, settings: { holds: { risk: true } } as Task['settings'] })] })
    expect(needsYou(legacy, {}, NOW).map((n) => [n.hold, n.why])).toEqual([['ban-risk', 'Waits for you to merge it']])
    const plain = snapOf({ tasks: [task('A', { status: 'ready', needsAt: T0, waitsWhy: 'Waits for your Accept: its checks are green.' })] })
    expect(needsYou(plain, {}, NOW).map((n) => [n.hold, n.why])).toEqual([['merge-accept', 'Waits for your Accept: its checks are green.']])
  })

  test('On hold keeps the proof and vision holds landing keeps beside it, each a need of its own', () => {
    const s = snapOf({ tasks: [task('A', { status: 'need', visionHeld: { head: 'h', base: 'b' }, settings: { onHold: 'Its Assistant held it: a ban-risk flag', onHoldAt: T0, holds: { vision: 'VISION.md changed', proof: true } } as Task['settings'] })] })
    expect(needsYou(s, {}, NOW).map((n) => [n.id, n.hold, n.why])).toEqual([
      ['hold:on-hold:A:1000000000', 'on-hold', 'Its Assistant held it: a ban-risk flag'],
      ['hold:proof:A:1000000000', 'proof', 'Waiting for proof'],
      ['hold:vision:A:h..b', 'vision', 'VISION.md changed'],
    ])
    expect(compareWithToday(s, {}, NOW).differences).toEqual([{ kind: 'count', key: 'review:A:1000000000', today: 1, needs: 3, fix: 'each-hold-its-own-need' }])
  })

  test("a task on another machine (its id carries the machine's name) pairs its holds by its own id", () => {
    const s = snapOf({ tasks: [task('vm:SHOP-1', { status: 'ready', needsAt: T0, settings: { holds: { vision: 'VISION.md changed', proof: true } } as Task['settings'] })] })
    expect(needsYou(s, {}, NOW).map((n) => [n.id, n.task])).toEqual([['hold:proof:vm:SHOP-1:1000000000', 'vm:SHOP-1'], ['hold:vision:vm:SHOP-1:1000000000', 'vm:SHOP-1']])
    expect(compareWithToday(s, {}, NOW).differences).toEqual([{ kind: 'count', key: 'review:vm:SHOP-1:1000000000', today: 1, needs: 2, fix: 'each-hold-its-own-need' }])
  })

  test('an earlier merge-queue entry and a stopped schedule are quiet needs', () => {
    const s = snapOf({ tasks: [task('A', { queueUnsure: true })],
      automations: { shop: [{ name: 'Nightly', place: 'shop', stop: { at: T0, limit: true, why: 'Out of allowance' } }] } as unknown as Snapshot['automations'] })
    expect(needsOf(s, {}, NOW).map((n) => [n.id, n.source, n.hold ?? null, n.level, n.closes])).toEqual([
      ['hold:queue-unsure:A', 'hold', 'queue-unsure', 1, 'someone confirms the earlier entry was checked on GitHub (shepherdr-task queue-checked)'],
      ['schedule:shop|Nightly:1000000000', 'schedule', null, 1, "the person's Resume clears its provider stop (a Run now starts one run and leaves the stop)"],
    ])
    expect(compareWithToday(s, {}, NOW).differences).toEqual([])
  })

  test("a space's stopped Assistant is its chat's need through row 2 (no Assistant runs there), not one of the person's four", () => {
    const s = snapOf({ needs: [{ id: 'attention', chat: ASSISTANT, place: 'shop', at: T0, text: 'Stopped' }] })
    expect(needsYou(s, {}, NOW).map((n) => [n.source, n.up, n.row, n.why, n.closes])).toEqual([['chat', 'no-shepherdr', 2, 'Stopped', 'the Assistant runs again and waits on nothing']])
    expect(compareWithToday(s, {}, NOW).differences).toEqual([])
  })
})

describe("issue #829's must-adds for this row", () => {
  test("a status line is never a need: a working task whose worker's line asks something raises nothing", () => {
    const s = snapOf({ tasks: [task('A', { report: { msg: 'Which database do you want?' } as Task['report'] })] })
    expect(needsOf(s, {}, NOW)).toEqual([])
    expect(compareWithToday(s, {}, NOW).differences).toEqual([])
  })

  test('a blocked command on a working task is a need of the person\'s, and holds the task', () => {
    // its agent stopped on its own permission prompt while the task's status still says Working
    const s = snapOf({ tasks: [task('A')], needs: [{ id: 'perm-1', chat: 'A/worker', place: 'shop', task: 'A', at: T0, text: 'Allow rm -rf build/?' } as Need] })
    expect(needsYou(s, {}, NOW).map((n) => [n.id, n.source, n.task, n.why])).toEqual([['need:A/worker:perm-1', 'prompt', 'A', 'Allow rm -rf build/?']])
    expect([...tasksNeedingYou(s, {}, NOW)]).toEqual(['A'])
    expect(compareWithToday(s, {}, NOW).differences).toEqual([])
  })
})

describe("the person's Accept a task waits on (acceptOf, dmalis/shepherdr#861): read from its needs, never from its words", () => {
  const MIN = 60_000
  const onBranch = (o: Partial<Task> = {}) => task('A', { status: 'ready', needsAt: T0, branch: 'task/a', repo: 'branch', ...o })

  test('a Ready card held for the developer is their Accept, and the Accept merges its branch', () => {
    const got = acceptOf(snapOf({ tasks: [onBranch({ waitsWhy: 'Waits for you to merge it: tasks here merge only when you say so.' })] }), 'A', NOW)
    expect(got?.does).toBe('merge')
    expect(got?.needs.map((n) => [n.source, n.hold, n.owner])).toEqual([['hold', 'merge-accept', 'person']])
    // the vision file's hold is the developer's Accept too, and so is Proof's
    expect(acceptOf(snapOf({ tasks: [onBranch({ visionHeld: { head: 'h', base: 'b' }, settings: { holds: { vision: 'VISION.md changed', proof: true } } as Task['settings'] })] }), 'A', NOW)?.needs.map((n) => n.hold).sort()).toEqual(['proof', 'vision'])
  })

  test("a branch waiting on its Assistant's landing decision is not the developer's Accept, whatever its saved words say", () => {
    const typedAsk = { id: 'w1', q: "Review isn't fully green on 4c1d2e8. Decide its landing.", choices: ['Merge', 'One targeted fix'], first: T0, deadline: T0 + 5 * MIN, landing: true } as Task['typedAsk']
    const deciding = onBranch({ status: 'need', wait: wait('w1', { deadline: T0 + 5 * MIN }), typedAsk, report: { msg: "Waiting for Shepherdr's decision" } as Task['report'] })
    expect(acceptOf(snapOf({ tasks: [deciding], needs: [inferred('A')] }), 'A', NOW)).toBeNull()
    // handed up to the developer it is theirs, and still a landing decision (a wait), not the Accept
    const up = { at: T0 + MIN, what: 'Merge, or one targeted fix?', lead: 'w1' }
    const handed = snapOf({ tasks: [{ ...deciding, wait: wait('w1', { deadline: T0 + 5 * MIN, up }) }], needs: [inferred('A')] })
    expect(needsYou(handed, {}, NOW).map((n) => n.source)).toEqual(['hand-up'])
    expect(acceptOf(handed, 'A', NOW)).toBeNull()
  })

  test("Ready, its merge held for its Assistant's landing decision (Merge is Your Assistant decides): the Assistant's, never Needs you (#883)", () => {
    // landing.py MERGE_UNBOUND, as it saves it: the branch still shows Ready
    const held = snapOf({ tasks: [onBranch({ waitsWhy: "Waits for its Assistant's landing decision: Merge is Your Assistant decides, and no decision of its speaks for this commit and its base." })] })
    // published as what the rule read: a wait (no hold of the developer's), so its owner follows from its own facts
    const [need] = needsOf(held, { task: 'A' }, NOW)
    expect([need?.source, need?.hold, need?.owner, need?.level]).toEqual(['wait', undefined, 'assistant', 1])
    expect(rule({ source: need!.source, ...(need!.hold ? { hold: need!.hold } : {}) })).toMatchObject({ owner: need!.owner, level: need!.level })
    // a need of its own, not the developer's Accept hold for the same hand-in: its own id, and what ends it
    expect(need?.id).toBe(`landing:A:${T0}`)
    expect(need?.closes).toBe('its Assistant decides its landing, or hands it up')
    // today's screen still lists it under Needs you: a difference Needs names, never a silent one
    expect(compareWithToday(held, {}, NOW).differences).toEqual([
      { kind: 'count', key: `review:A:${T0}`, today: 1, needs: 0, fix: 'landing-is-the-assistants' },
      { kind: 'task', key: 'A', today: 1, needs: 0, fix: 'landing-is-the-assistants' }])
    expect(needsYou(held, { task: 'A' }, NOW)).toEqual([])
    expect(acceptOf(held, 'A', NOW)).toBeNull()
    // switched to Your Assistant decides after it said ready (landing.py SWITCHED): it waits for the developer's Accept
    const switched = snapOf({ tasks: [onBranch({ waitsWhy: 'Waits for you to merge it: Merge became Your Assistant decides after it said ready.' })] })
    expect(acceptOf(switched, 'A', NOW)?.needs.map((n) => n.owner)).toEqual(['person'])
  })

  test("the end-to-end runner's projection (test/e2e/snapshot.ts asked) carries these answers, never its own", () => {
    const held = snapOf({ tasks: [onBranch({ waitsWhy: "Waits for its Assistant's landing decision: Merge is Your Assistant decides, and no decision of its speaks for this commit and its base." })] })
    expect(asked(held, NOW)).toEqual({ person: {}, accept: {} })
    const mine = asked(snapOf({ tasks: [onBranch({ waitsWhy: 'Waits for you to merge it: tasks here merge only when you say so.' })] }), NOW)
    const merge = { id: `hold:merge-accept:A:${T0}`, source: 'hold', hold: 'merge-accept', task: 'A', why: 'Waits for you to merge it: tasks here merge only when you say so.' }
    expect(mine).toEqual({ person: { A: [merge] }, accept: { A: { holds: ['merge-accept'], does: 'merge' } } })
  })

  test("the runner's projection names a handed-up question by its wait, the worker's own ask (U2), and no step from a task-less alert (U6)", () => {
    // a worker's typed ask its Assistant handed up: one need of the person's, wait:<the ask's id>
    // the Assistant runs and handles the wait first (its inferred need), as in a run
    const of = (up: Record<string, unknown>) => asked(snapOf({ tasks: [task('A', { status: 'need', wait: wait('a1b2', { up: { at: T0, what: 'Accept strings?', lead: 'a1b2', ...up } }) })], needs: [inferred('A')] }), NOW)
    const up = of({})
    expect(up.person).toEqual({ A: [{ id: 'wait:a1b2', source: 'hand-up', task: 'A', why: 'Accept strings?' }] })
    // taken back (the answer came): the Assistant's again, the person's no more
    expect(of({ settled: T0 + 5 })).toEqual({ person: {}, accept: {} })
    // the gap U6 reports as unproven: an Assistant's alert about no task (a project setting's step) is in no one's Needs
    const step = snapOf({ tasks: [task('A')], alerts: [{ id: 'a1', at: T0, title: 'Set Review rounds to 2', what: 'Set Review rounds to 2', body: 'In Settings', place: 'shop', notify: false }] } as Partial<Snapshot>)
    expect(asked(step, NOW)).toEqual({ person: {}, accept: {} })
    expect(needsYou(step, { place: 'shop' }, NOW)).toEqual([])
  })

  test('On hold, a red base and a Ready card nothing holds for the developer are no Accept', () => {
    expect(acceptOf(snapOf({ tasks: [onBranch({ status: 'work', settings: { onHold: 'On hold: two refunds', onHoldAt: T0 } as Task['settings'] })] }), 'A', NOW)).toBeNull()
    // its merge waits while main is red: a quiet hold of the Assistant's, and its card doesn't show Ready
    expect(acceptOf(snapOf({ tasks: [onBranch({ status: 'work', baseWait: { line: 'main is red', base: 'main', state: 'red', since: T0 } })] }), 'A', NOW)).toBeNull()
    // Ready, and its Accept already pressed (merging): nothing waits on them
    expect(acceptOf(snapOf({ tasks: [onBranch({ accepting: true })] }), 'A', NOW)).toBeNull()
    expect(acceptOf(snapOf({ tasks: [] }), 'A', NOW)).toBeNull()
  })

  test('what the Accept does comes from its card: a task that changed nothing closes, one in the folder is marked done', () => {
    expect(acceptOf(snapOf({ tasks: [onBranch({ nothingToMerge: true })] }), 'A', NOW)?.does).toBe('close')
    expect(acceptOf(snapOf({ tasks: [task('A', { status: 'ready', needsAt: T0, repo: 'folder' })] }), 'A', NOW)?.does).toBe('done')
  })
})

describe('dmalis/shepherdr#934: a fix for a red main shows its Accept under Needs you', () => {
  // the hold's record as shepherdr-task keeps it (main_breaks.hold): only its red base holds it, its own checks pass,
  // so the record names the person's Accept of the commit it would land
  const WORDS = 'Merges while main is red, on your Accept: its own checks pass'
  const held = (o: Partial<Task> = {}, accept: object | null = { head: 'abc1234def', words: WORDS }) => task('A', {
    status: 'work', branch: 'task/a', repo: 'branch', pr: { number: 931 } as Task['pr'],
    baseWait: { line: 'Waits: main is red since 08:17 (check)', base: 'main', state: 'red', check: 'check', url: 'https://github.com/o/r/actions/runs/9', since: T0, ...(accept ? { accept } : {}) } as Task['baseWait'],
    ...o,
  })

  test("its Accept is the person's: one need, its card's words, the red main still a quiet need of its own", () => {
    const s = snapOf({ tasks: [held()] })
    expect(needsYou(s, {}, NOW).map((n) => [n.task, n.source, n.hold, n.level, n.owner, n.why, n.card])).toEqual([
      ['A', 'hold', 'merge-accept', 2, 'person', WORDS, 'review:A'],
    ])
    expect(needsOf(s, {}, NOW).filter((n) => n.hold === 'main-red').map((n) => [n.level, n.why])).toEqual([[1, 'Waits: main is red since 08:17 (check)']])
    // the same in every count and list: its task under Needs you, one red dot, and no difference with today's
    const listed = withActions(s, attentionOf(s, NOW))
    expect(nowGroups(listed.tasks, taskAlerts(s, NOW)).find((g) => g.name === 'Needs you')!.tasks.map((t) => t.id)).toEqual(['A'])
    expect(needsCount(listed)).toBe(1)
    // its row says what the Accept does, as its card and its pin do
    expect(taskLine(listed.tasks[0])).toBe(WORDS)
    expect(compareWithToday(s, {}, NOW).differences).toEqual([])
    // the Accept it waits on merges its branch
    expect(acceptOf(s, 'A', NOW)?.needs.map((n) => [n.hold, n.owner])).toEqual([['merge-accept', 'person']])
    // and its chat pins the decision in the record's words
    expect(openQuestions(s, { task: 'A' }, NOW).map((q) => [q.kind, q.what])).toEqual([['decision', WORDS]])
  })

  test('a red main that names no Accept stays quiet, as does one already accepted, done or archived', () => {
    for (const t of [held({}, null), held({ accepting: true }), held({ status: 'merging' }), held({ status: 'done' }), held({ archived: NOW })]) {
      const s = snapOf({ tasks: [t] })
      expect(needsYou(s, {}, NOW)).toEqual([])
      expect(needsCount(withActions(s, attentionOf(s, NOW)))).toBe(0)
    }
  })

  test('another hold of the person\'s keeps its own card: no red-main Accept beside On hold, the vision file, Proof or a risk', () => {
    const others: Partial<Task>[] = [
      { settings: { onHold: 'On hold: two refunds', onHoldAt: T0, onHoldHead: 'abc1234def' } as Task['settings'] },
      { visionHeld: { head: 'abc1234def', base: 'main' } },
      ...[{ vision: 'VISION.md changed' }, { proof: true }, { risk: true }].map((holds) => ({ settings: { holds } as Task['settings'] })),
    ]
    for (const o of others) {
      const s = snapOf({ tasks: [held(o)] })
      expect(needsOf(s, {}, NOW).filter((n) => n.why === WORDS)).toEqual([])
      expect(openQuestions(s, { task: 'A' }, NOW).map((q) => q.what)).not.toContain(WORDS)
    }
  })

  test('a new head is a new need the person has not seen', () => {
    const one = (head: string) => needsYou(snapOf({ tasks: [held({}, { head, words: WORDS })] }), {}, NOW)[0].id
    expect(one('abc1234def')).not.toBe(one('fed4321cba'))
  })
})

describe("#928: an Assistant's request for a project setting is under Needs you, the developer's to settle", () => {
  const SETTING = { key: 'tasks.review_rounds', label: 'Review rounds', value: 2, was: 1, valueWords: '2', wasWords: '1', project: 'shop', repo: '/w/shop' }
  const req = { id: 'r9', q: 'Two review rounds for this project?', why: 'One round let two bugs through.', place: 'shop', at: T0, setting: SETTING }

  test('it is one need of the person, source override (row 1), with no task, its row naming the question', () => {
    const s = snapOf({ personAsks: [req] })
    const [n, ...more] = needsYou(s, {}, NOW)
    expect(more).toEqual([])
    expect([n!.id, n!.source, n!.row, n!.level, n!.owner, n!.task, n!.place, n!.why]).toEqual(['ask:r9', 'override', 1, 2, 'person', undefined, 'shop', 'Two review rounds for this project?'])
    expect(n!.closes).toBe('the setting is set or answered, or its task is done')
    expect(needsCount(s, 'shop')).toBe(1)
    expect([...tasksNeedingYou(s, {}, NOW)]).toEqual([])
    // the same red count as today's reader: nothing else moved
    expect(compareWithToday(s, {}, NOW).differences).toEqual([])
  })

  test('may_settle gives it to the developer only, never to its own Assistant', () => {
    const [n] = needsYou(snapOf({ personAsks: [req] }), {}, NOW)
    const need = { source: n!.source, space: 'shop' }
    expect(maySettle(need, { position: Position.DEVELOPER }, {})).toEqual({ may: true, who: ['developer'], because: null })
    expect(maySettle(need, { position: Position.ASSISTANT, space: 'shop' }, { 'tasks.decides': 'assistant' }).because).toBe('developer-only')
    // a plain question card of the Assistant's stays its own to withdraw (row 2 moved up from 4)
    const [plain] = needsYou(snapOf({ personAsks: [{ ...req, setting: undefined }] }), {}, NOW)
    expect([plain!.source, maySettle({ source: plain!.source, up: plain!.up, space: 'shop' }, { position: Position.ASSISTANT, space: 'shop' }, {}).may]).toEqual(['ask', true])
  })

  test('answered or withdrawn, it is gone (the service lists only the open ones)', () => {
    expect(needsYou(snapOf({ personAsks: [] }), {}, NOW)).toEqual([])
  })
})

describe('Statements never ask: words that ask nothing are no one\'s wait (the stall sweep, watchremote)', () => {
  // WatchRemote MVP build got its typed answer, then said "Then I'll hand in": shepherdr-task kept that as a statement
  // (wait_record.py statement()), and it still stood under Needs for over 1.5 hours. Expected values are written from
  // the brief: never Needs you, never Waiting on anyone, never late; idle past its limit, a stall that is nobody's.
  const MIN = 60_000
  const SAID = "Then I'll hand in"
  const build = (o: Partial<Task> = {}) => task('W', { status: 'need', needsAt: T0, report: { msg: SAID } as Task['report'],
    wait: wait('ws', { kind: 'reply', deadline: T0 + 5 * MIN, statement: true }), ...o })
  const at = (s: Snapshot, now: number) => withActions(s, attentionOf({ ...s, attention: undefined }, now))
  const row = (s: Snapshot, now: number) => at(s, now).tasks.find((t) => t.id === 'W')!
  const group = (s: Snapshot, now: number) => nowGroups(at(s, now).tasks).find((g) => g.tasks.some((t) => t.id === 'W'))?.name
  const running = () => snapOf({ tasks: [build()], needs: [inferred('W')] })
  const noAssistant = () => snapOf({ places: [place({ shepherdr: 'stopped' })], tasks: [build()], needs: [inferred('W')] })
  const WITHIN = T0 + 2 * MIN
  const LATER = T0 + 94 * MIN

  for (const [name, s] of [['with its Assistant running', running], ['with no Assistant in its space', noAssistant]] as const) {
    test(`within its limit it reads Working, ${name}: no need, nothing counted`, () => {
      expect(needsOf(s(), {}, WITHIN)).toEqual([])
      expect(needsYou(s(), {}, WITHIN)).toEqual([])
      expect(needsCount(at(s(), WITHIN))).toBe(0)
      expect(group(s(), WITHIN)).toBe('Working')
      expect(statusWord(row(s(), WITHIN))).toEqual({ word: 'Working', tone: 'mute' })
      expect(taskLine(row(s(), WITHIN))).toBe(SAID)
    })

    test(`idle 1 h 34 m later it is a stall that is nobody's, ${name}: never late, never Needs you, never Waiting on anyone`, () => {
      expect(needsOf(s(), {}, LATER).map((n) => [n.id, n.source, n.level, n.late])).toEqual([['wait:ws', 'stall', 1, undefined]])
      expect(needsYou(s(), {}, LATER)).toEqual([])
      expect(needsCount(at(s(), LATER))).toBe(0)
      expect(group(s(), LATER)).toBe('Working')
      expect(statusWord(row(s(), LATER))).toEqual({ word: 'Stalled', tone: 'warn' })
      expect(taskLine(row(s(), LATER))).toBe(`Stalled since ${day(T0)} · Its agent stopped after saying “${SAID}”`)
    })
  }

  test('its stall dates from its words, not from an earlier question of the same run of waits (One wait, one since)', () => {
    const s = snapOf({ tasks: [build({ wait: wait('ws', { kind: 'reply', began: T0 - 30 * MIN, deadline: T0 + 5 * MIN, statement: true }) })], needs: [inferred('W')] })
    expect(taskLine(row(s, LATER))).toBe(`Stalled since ${day(T0)} · Its agent stopped after saying “${SAID}”`)
  })

  test('its Assistant\'s own word still counts: a hand-up is the person\'s, whose step it is keeps its dependency', () => {
    const up = snapOf({ tasks: [build({ wait: wait('ws', { kind: 'reply', deadline: T0 + 5 * MIN, statement: true, up: { at: T0 + MIN, what: 'Deploy with which credentials?', lead: 'ws' } }) })], needs: [inferred('W')] })
    expect(needsYou(up, {}, LATER).map((n) => [n.id, n.source, n.why])).toEqual([['wait:ws', 'hand-up', 'Deploy with which credentials?']])
    const dep = snapOf({ tasks: [build({ wait: wait('ws', { kind: 'reply', deadline: T0 + 5 * MIN, statement: true, on: { whose: 'project', what: 'The deploy credentials', at: T0 + MIN } }) })], needs: [inferred('W')] })
    expect(group(dep, LATER)).toBe('Waiting on another task or project')
    expect(needsYou(dep, {}, LATER)).toEqual([])
  })

  test('a wait whose words ask something is unchanged: late, its Assistant\'s (#883)', () => {
    const s = snapOf({ tasks: [build({ wait: wait('ws', { kind: 'reply', deadline: T0 + 5 * MIN }) })], needs: [inferred('W')] })
    expect(needsOf(s, {}, LATER).map((n) => [n.source, n.level, n.owner, n.late])).toEqual([['wait', 1, 'assistant', true]])
    expect(group(s, LATER)).toBe('Waiting on an Assistant')
  })
})

describe('Assistant keeps its own calls: a chat ask about a call its settings give the Assistant is its own wait', () => {
  // the space's settings as the service sends them (snapshot.config): its repo's Approvals, Everywhere's otherwise
  const config = (decides: 'assistant' | 'person') => ({ all: { decides: 'assistant' }, spaces: {}, repos: [{ key: '/shop', folder: '/shop', machine: null, name: 'shop', spaces: ['shop'], tasks: 1, own: ['decides'], decides }], secrets: [], plugins: [] })
  const asking = (words: string, o: Partial<Snapshot> & { decides?: 'assistant' | 'person' | null } = {}) => {
    const { decides = 'assistant', ...rest } = o
    return snapOf({ places: [place({ asks: plainAskOf({ who: 'agent', text: words, at: T0 }, 7) })], last: { [ASSISTANT]: 7 }, ...(decides ? { config: config(decides) } : {}), ...rest } as Partial<Snapshot>)
  }
  const chatAction = (s: Snapshot) => attentionOf(s, NOW).actions.find((a) => a.id === 'chat:shop')

  test("globerush: asked to Mark as done a task its Merge lands, it stays the Assistant's, quiet and uncounted", () => {
    const s = asking('The uninstall fix is ready to land. Can you Mark as done the uninstall fix?', { tasks: [task('A', { status: 'merging' })] })
    expect(whoseCall(s, 'shop', 'landing')).toBe('assistant')
    expect(needsCount(s, 'shop')).toBe(0)
    expect([chatAction(s)?.owner, chatAction(s)?.ownCall]).toEqual(['shepherdr', 'landing'])
    expect(needsYou(s, {}, NOW)).toEqual([])
  })

  test("a landing the Merge gate holds for the developer's Accept stays theirs", () => {
    const s = asking('Can you Mark as done the uninstall fix?', { tasks: [task('A', { status: 'ready', needsAt: T0 })] })
    expect(whoseCall(s, 'shop', 'landing')).toBe('person')
    expect(chatAction(s)?.owner).toBe('you')
  })

  test("a landing held for its Assistant's own landing decision is the Assistant's", () => {
    const s = asking('Should I merge the uninstall fix?', { tasks: [task('A', { status: 'ready', needsAt: T0, waitsWhy: "Waits for its Assistant's landing decision" })] })
    expect(whoseCall(s, 'shop', 'landing')).toBe('assistant')
  })

  test('byrokko-auth: an optional device check follows Approvals', () => {
    const words = 'The optional device check can only run on a phone. Should I skip it?'
    expect(chatAction(asking(words))?.owner).toBe('shepherdr')
    expect(chatAction(asking(words, { decides: 'person' }))?.owner).toBe('you')
    expect(needsCount(asking(words, { decides: 'person' }), 'shop')).toBe(1)
  })

  test('cartboss-support: a restart is the Assistant’s, unless the recovery hold is on', () => {
    const words = 'Jobs are on again. Do you want me to restart Deploy check and rollback?'
    expect(chatAction(asking(words))?.ownCall).toBe('restart')
    expect(needsCount(asking(words), 'shop')).toBe(0)
    const held = asking(words, { automations: { shop: [{ name: 'nightly', pause: { by: 'recovery' } }] } } as unknown as Partial<Snapshot>)
    expect(whoseCall(held, 'shop', 'restart')).toBe('person')
    expect(needsCount(held, 'shop')).toBe(1)
  })

  test('a retry follows Approvals', () => {
    expect(whoseCall(asking('Shall I retry the checks?'), 'shop', 'retry')).toBe('assistant')
    expect(whoseCall(asking('Shall I retry the checks?', { decides: 'person' }), 'shop', 'retry')).toBe('person')
  })

  test("a product call, or a snapshot without settings, stays the developer's as before", () => {
    expect(chatAction(asking('Which name do you prefer for the new page?'))?.owner).toBe('you')
    expect(chatAction(asking('Can you Mark as done the uninstall fix?', { decides: null }))?.owner).toBe('you')
  })
})
