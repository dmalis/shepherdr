// Layer 10c, part 2 (#834): the tray, voice and Radar read Needs through needsOf, behind the layer's switch
// `settlement` (off). Through the readers' own interfaces: the tray's list (needs-you.ts needsYou, waitsOnPerson),
// what voice says (service/voice-hear.ts needsNow) and Radar's red cards (radar/row.tsx liveOf). Expected values are
// written by hand from the rule's table (needs-rule.json), never read off the code under test.
import { describe, expect, test } from 'bun:test'
import { attentionOf } from './attention.ts'
import { FIXES, compareOwners } from './needs-compare.ts'
import { SETTLEMENT, attentionNow, ownedByNeeds, settlementOn } from './needs.ts'
import { needsYou, waitsOnPerson } from './needs-you.ts'
import { needsNow } from '../../service/voice-hear.ts'
import { alertsOf } from '../../service/push.ts'
import { liveOf } from '../plugins/radar/row.tsx'
import { attend } from '../../service/attention.ts'
import { plainAskOf } from './plain-ask.ts'
import { snapshot as demoDay } from '../demo/data.ts'
import type { Need, Place, Snapshot, Task, WaitRecord } from './types.ts'

const T0 = 1_000_000_000
const NOW = T0 + 60_000
const MIN = 60_000
const ASSISTANT = 'shop/assistant'
const place = (o: Record<string, unknown> = {}) => ({ id: 'shop', name: 'shop', chat: ASSISTANT, machine: 'mac', shepherdr: 'running', ...o }) as unknown as Place
const task = (id: string, o: Partial<Task> = {}) => ({ id, name: id, place: 'shop', status: 'work', at: T0, ...o }) as Task
const inferred = (t: string): Need => ({ id: 'attention', chat: `${t}/worker`, place: 'shop', task: t, at: T0, assistantFirst: true })
const wait = (id: string, o: Partial<WaitRecord> = {}) => ({ id, gen: 1, first: T0, deadline: T0 + 3_600_000, ...o }) as WaitRecord
/** the service's snapshot: `off` is Settings › Plugins' switched-off list (service/next.ts offPlugins) */
const ON: string[] = [], OFF = [SETTLEMENT]
const snapOf = (off: string[] | undefined, o: Partial<Snapshot> & { places?: unknown[] } = {}) =>
  ({ host: 'mac', machines: [{ machine: 'mac', name: 'mac', here: true, status: 'on' }], places: [place()], tasks: [], needs: [], ...(off ? { off } : {}), ...o }) as unknown as Snapshot

/** the snapshot as the service sends it: its attention worked out once, with Needs' owners while the switch is on */
const served = (s: Snapshot, at = NOW) => attend(structuredClone(s), at, new Map())
const tray = (s: Snapshot, at = NOW) => needsYou(served(s, at), at).map((w) => w.key)
const waits = (s: Snapshot, task: string, at = NOW) => waitsOnPerson(served(s, at), task, at)
const said = (s: Snapshot) => [...needsNow(served(s)).keys()]
/** what may reach a device, the glance feed's Ready rows among them (service/push.ts alertsOf) */
const pushed = (s: Snapshot) => [...alertsOf(served(s)).keys()]

/** Ready, its merge held for its Assistant's landing decision (landing.py MERGE_UNBOUND, as it saves it) */
const landing = (off: string[] | undefined) => snapOf(off, { tasks: [task('A', { status: 'ready', needsAt: T0, branch: 'task/a', waitsWhy: "Waits for its Assistant's landing decision: Merge is Your Assistant decides, and no decision of its speaks for this commit and its base." } as Partial<Task>)] })
/** an Assistant's plain closing words, read today as an ask of its chat */
const words = (off: string[] | undefined) => snapOf(off, { places: [place({ asks: plainAskOf({ who: 'agent', text: 'Next is the protocol: how messages travel, when something goes up to you, how you see it was received.' }, 7) })], last: { [ASSISTANT]: 7 } })

describe('the switch: settlement, read from the snapshot', () => {
  test("on only when the service's list of switched-off plugins is there and leaves it out", () => {
    expect(settlementOn(snapOf(ON))).toBe(true)
    expect(settlementOn(snapOf(OFF))).toBe(false)
    expect(settlementOn(snapOf(['voice', SETTLEMENT]))).toBe(false)
    // a snapshot with no list (a test, an older service): off, today's path
    expect(settlementOn(snapOf(undefined))).toBe(false)
  })

  test("off, the readers' door is today's attention, the very same object", () => {
    const s = landing(OFF)
    const att = attentionOf(s, NOW)
    expect(attentionNow({ ...s, attention: att } as Snapshot, NOW)).toBe(att)
    expect(attentionNow(s, NOW)).toEqual(att)
  })
})

describe('switched off, every reader is as today', () => {
  test("a landing decision of its Assistant's: today still the person's, said by voice, sent to the phone", () => {
    expect(pushed(landing(OFF))).toEqual(['ready:A'])
    expect(waits(landing(OFF), 'A')).toBe(true)
    expect(said(landing(OFF))).toEqual(['ready:A'])
  })
  test("an Assistant's plain words: today still in the tray", () => {
    expect(tray(words(OFF))).toEqual(['chat:shop'])
  })
})

describe('switched on, the readers list what Needs gives the developer', () => {
  test("a landing decision is its Assistant's (#883, #965): out of the tray, not said, not waiting on the person", () => {
    const s = landing(ON)
    expect(pushed(s)).toEqual([])
    expect(waits(s, 'A')).toBe(false)
    expect(said(s)).toEqual([])
  })

  test("an Assistant's plain words raise nothing (Feedback d712b176f6)", () => {
    expect(tray(words(ON))).toEqual([])
  })

  test("#965's rule kept: a late Assistant decision is no row of the developer's", () => {
    const LATE = T0 + 2 * 3_600_000
    const s = snapOf(ON, { tasks: [task('A', { status: 'need', needsAt: T0, report: { msg: "Waiting for Shepherdr's decision" } as Task['report'], wait: wait('w1', { deadline: T0 + 5 * MIN }) })], needs: [inferred('A')] })
    expect(tray(s, LATE)).toEqual([])
    expect(waits(s, 'A', LATE)).toBe(false)
  })

  test("what is the developer's stays: a prompt, a hand-up, a settings request, a Ready card held for their Accept", () => {
    const prompt: Need = { id: 'p1', chat: 'B/worker', place: 'shop', task: 'B', at: T0, question: { id: 'q', kind: 'Permission', text: 'Allow rm?' } } as unknown as Need
    const up = { at: T0, what: 'Which database?', lead: 'w1' }
    const asked = { overrideAsks: [{ id: 'r1', field: 'merge', value: 'auto', by: 'Assistant', at: T0 }] } as Task['settings']
    const s = snapOf(ON, { needs: [prompt, inferred('C')], tasks: [task('B', { status: 'need' }), task('C', { status: 'need', wait: wait('w1', { up }) }), task('D', { settings: asked }), task('E', { status: 'ready', needsAt: T0 })] })
    expect(tray(s).sort()).toEqual(['need:B/worker:p1', 'need:C/worker:attention', 'override:D:r1'].sort())
    expect(pushed(s).sort()).toEqual(expect.arrayContaining(['ready:E']))
    for (const t of ['B', 'C', 'E']) expect([t, waits(s, t)]).toEqual([t, true])
    expect(said(s).sort()).toEqual(['need:B/worker#p1', 'need:C/worker#attention', 'ready:E'].sort())
  })
})

describe('the pinned card: a card and a typed ask stay until answered, through Needs', () => {
  const card: Need = { id: 'p1', chat: 'B/worker', place: 'shop', task: 'B', at: T0, question: { id: 'q', kind: 'Question', text: 'Stripe or Adyen?', options: ['Stripe', 'Adyen'] } } as unknown as Need
  const ask = { id: 'q1', q: 'Merge the zoom patch now?', place: 'shop', at: T0 }
  const day = (o: Partial<Snapshot> = {}) => snapOf(ON, { tasks: [task('B')], needs: [card], personAsks: [ask], ...o } as Partial<Snapshot>)

  test('both are in the tray, however much talk comes after them', () => {
    expect(tray(day()).sort()).toEqual(['ask:q1', 'need:B/worker:p1'])
    // the Assistant's chat carries on: newer words, read or not, never push them out
    const talk = day({ last: { [ASSISTANT]: NOW + 10 * MIN, 'B/worker': NOW + 10 * MIN }, read: { [ASSISTANT]: NOW + 10 * MIN } })
    expect(tray(talk).sort()).toEqual(['ask:q1', 'need:B/worker:p1'])
  })

  test('with its Assistant not running, both still show', () => {
    expect(tray(day({ places: [place({ shepherdr: 'stopped' })] })).sort()).toEqual(['ask:q1', 'need:B/worker:p1'])
  })

  test('answered, each leaves: its record goes', () => {
    expect(tray(day({ needs: [] }))).toEqual(['ask:q1'])
    expect(tray(day({ personAsks: [] }))).toEqual(['need:B/worker:p1'])
  })
})

describe("the shadow: the readers' answers on Needs' path differ from today's only by named fixes", () => {
  test('each case above, named', () => {
    expect(compareOwners(landing(ON), NOW)).toEqual([{ key: `review:A:${T0}`, today: 'you', needs: 'shepherdr', fix: 'landing-is-the-assistants' }])
    expect(compareOwners(words(ON), NOW)).toEqual([{ key: 'chat:shop', today: 'you', needs: 'shepherdr', fix: 'words-raise-nothing' }])
  })

  // every day the demo draws, with the switch on: each reader's items that differ belong to an action whose owner
  // differs, and each such action names its fix
  const MODES = ['normal', 'empty', 'down', 'more', 'long', 'one', 'five', 'post', 'ship', 'machines', 'handup', 'triage', 'drafts', 'cards', 'radar', 'asks', 'stalls', 'gate', 'law', 'pins', 'pinstop', 'saves', 'personask', 'handupsent', 'mainred', 'landing'] as const
  for (const mode of MODES)
    test(mode, () => {
      const day = demoDay(mode), now = Date.now()
      const off = { ...day, off: OFF } as Snapshot, on = { ...day, off: ON } as Snapshot
      const diff = compareOwners(on, now)
      for (const d of diff) expect([d.key, d.fix && FIXES[d.fix] ? d.fix : null]).toEqual([d.key, d.fix])
      expect(diff.filter((d) => d.fix === null)).toEqual([])
      const moved = new Set(diff.map((d) => d.key))
      // the tray: an item on one side only is an action whose owner moved
      const a = new Map(needsYou(served(off, now), now).map((w) => [w.key, w.action.id])), b = new Map(needsYou(served(on, now), now).map((w) => [w.key, w.action.id]))
      for (const [k, id] of a) if (!b.has(k)) expect([k, moved.has(id)]).toEqual([k, true])
      for (const [k, id] of b) if (!a.has(k)) expect([k, moved.has(id)]).toEqual([k, true])
      // voice: what it says on Needs' path is what it says today, less what moved to the Assistant
      const todaySaid = new Set(said(off)), needsSaid = said(on)
      for (const k of needsSaid) expect([k, todaySaid.has(k)]).toEqual([k, true])
      // and each line it no longer says is a moved action's: a Ready task's review, or a need's own card
      const movedActions = attentionOf(on, now).actions.filter((x) => moved.has(x.id))
      for (const k of todaySaid) if (!needsSaid.includes(k)) expect([k, movedActions.some((x) => k === `ready:${x.task}` ? x.kind === 'review' : !!x.need && k === `need:${x.need.chat}#${x.need.id}`)]).toEqual([k, true])
      // what reaches a device (and the glance feed's Ready rows): the same
      const todaySent = new Set(pushed(off)), needsSent = pushed(on)
      for (const k of needsSent) expect([k, todaySent.has(k)]).toEqual([k, true])
      // the service sets Needs' owners once (service/attention.ts attend); a reader's door reading them again moves nothing
      const once = ownedByNeeds(on, now), owners = (x: { actions: { id: string; owner: string }[] }) => x.actions.map((y) => [y.id, y.owner])
      expect(owners(ownedByNeeds({ ...on, attention: once } as Snapshot, now))).toEqual(owners(once))
      // Radar: its red cards are Triage's, the developer's either way
      expect([...liveOf(on).cards].sort()).toEqual([...liveOf(off).cards].sort())
    })
})
