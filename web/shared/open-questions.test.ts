// dmalis/shepherdr#592: the open questions a chat's question tray holds, read from the snapshot's facts only. Two at
// once, a space's and a task's view, an answer from the other view, withdrawn, cancelled, a hand-up over two tasks
// once, a typed ask hidden under a later wait, and the rows rebuilt from what was kept. Made-up data.
import { expect, test } from 'bun:test'
import { allQuestions, assistantDown, barItems, blockerRank, handUpTasks, openQuestions, pinnable } from './open-questions.ts'
import { typedAskOf } from '../../service/typed-ask.ts'

const NOW = 1_800_000_000_000
const min = 60_000
const SHOP = 'p:box:shop', BLOG = 'p:box:blog', ROOT = 'p:box:root'
const place = (id: string, x: any = {}) => ({ id, name: id.split(':').pop(), machine: 'box', level: 0, status: 'idle', chat: id, shepherdr: 'running', ...x })
const worker = (id: string) => ({ chat: `${id}/worker`, role: 'worker', cli: 'claude', status: 'need', running: true, age: '', note: '' })
const task = (id: string, x: any = {}) => ({ id, name: `Task ${id}`, place: SHOP, status: 'work', state: 'work', on: 'box', created: '', age: '', at: NOW - 60 * min, agent: worker(id), ...x })
const question = (id: string, title: string, x: any = {}) => ({ id, title, kind: 'Question', choices: [{ label: 'Yes' }, { label: 'No' }], to: '', ...x })
const card = (id: string, chat: string, at: number, q: any, taskId?: string, where = SHOP) => ({ id, chat, place: where, ...(taskId ? { task: taskId } : {}), at, question: q })
const inferred = (id: string, where = SHOP) => ({ id: 'attention', chat: `${id}/worker`, place: where, task: id, at: NOW - 10 * min, text: 'Waits', assistantFirst: true })
/** a worker's typed ask as shepherdr-task keeps it (asks.py cmd_ask), and the wait it opened under the same id */
const rawAsk = (id: string, x: any = {}) => ({ id, q: `Ask ${id}?`, choices: ['Keep', 'Drop'], at: NOW - 12 * min, first: NOW - 12 * min, deadline: NOW - 7 * min, ...x })
const asking = (id: string, ask: any, x: any = {}) => task(id, { status: 'need', state: 'need', needsAt: ask.first, wait: { id: ask.id, gen: 1, kind: 'reply', first: ask.first, deadline: ask.deadline }, typedAsk: typedAskOf(ask, true), ...x })
const snapOf = (tasks: any[], needs: any[], x: any = {}): any => ({ name: '', host: 'box', user: '', demo: false, everything: ROOT,
  machines: [{ id: 'm:box', machine: 'box', name: 'box', status: 'idle', here: true }],
  places: [place(ROOT, { home: true }), place(SHOP), place(BLOG)], tasks, needs, automations: {}, artifacts: [], asks: {}, settings: [], ...x })
const ids = (s: any, scope: any, now = NOW) => openQuestions(s, scope, now).map((q) => q.id)
/** #883: a typed ask is the person's only once handed up or while no Shepherdr runs in its space (late or not): the
 *  space's Shepherdr stopped, so its typed asks are rows */
const DOWN = { places: [place(ROOT, { home: true }), place(SHOP, { shepherdr: 'stopped' }), place(BLOG)] }

test('two questions at once: both in the space, oldest first, each in its own task only', () => {
  const s = snapOf([task('SHOP-1', { status: 'need' }), asking('SHOP-2', rawAsk('w2'))], [
    card('q1', 'SHOP-1/worker', NOW - 20 * min, question('q1', 'Which provider?'), 'SHOP-1'), inferred('SHOP-2')], DOWN)
  expect(ids(s, { place: SHOP })).toEqual(['need:SHOP-1/worker:q1', 'typed:w2'])
  expect(ids(s, { task: 'SHOP-1' })).toEqual(['need:SHOP-1/worker:q1'])
  expect(ids(s, { task: 'SHOP-2' })).toEqual(['typed:w2'])
  // another space holds none of them; Everything holds every one
  expect(ids(s, { place: BLOG })).toEqual([])
  expect(ids(s, { place: ROOT })).toHaveLength(2)
  const [c, t] = openQuestions(s, { place: SHOP }, NOW)
  expect(c).toMatchObject({ kind: 'card', what: 'Which provider?', chat: 'SHOP-1/worker', tasks: ['SHOP-1'] })
  expect(t).toMatchObject({ kind: 'typed', what: 'Ask w2?', chat: 'SHOP-2/worker', typed: { id: 'w2', choices: ['Keep', 'Drop'] } })
})

test("the Assistant's own question card is its space's, in no task", () => {
  const s = snapOf([], [card('q-own', SHOP, NOW - 5 * min, question('q-own', 'Ship today?'))])
  expect(openQuestions(s, { place: SHOP }, NOW)).toMatchObject([{ id: `need:${SHOP}:q-own`, kind: 'card', tasks: [], chat: SHOP }])
  expect(ids(s, { place: BLOG })).toEqual([])
})

test('a hand-up over two tasks is one row in the space and a row on each task', () => {
  const up = { at: NOW - 3 * min, what: 'Which index?', why: 'Both work', choices: ['New', 'Old'], lead: 'w-a' }
  const s = snapOf([
    task('SHOP-3', { status: 'need', wait: { id: 'w-a', gen: 1, kind: 'reply', first: NOW - 9 * min, deadline: NOW - 4 * min, up } }),
    task('SHOP-4', { status: 'need', wait: { id: 'w-b', gen: 1, kind: 'reply', first: NOW - 6 * min, deadline: NOW - min, up } }),
  ], [inferred('SHOP-3'), inferred('SHOP-4')])
  const rows = openQuestions(s, { place: SHOP }, NOW)
  expect(rows).toMatchObject([{ id: 'wait:w-a', kind: 'handup', what: 'Which index?', tasks: ['SHOP-3', 'SHOP-4'] }])
  expect(ids(s, { task: 'SHOP-3' })).toEqual(['wait:w-a'])
  expect(ids(s, { task: 'SHOP-4' })).toEqual(['wait:w-a'])
  // taken back once its answer reached Shepherdr: gone from every tray
  const settled = structuredClone(s)
  for (const t of settled.tasks) t.wait.up.settled = true
  expect(allQuestions(settled, NOW)).toEqual([])
})

test('answered from the other view: the card leaves the space and the task at once', () => {
  const q = question('q1', 'Which provider?')
  const s = snapOf([task('SHOP-1', { status: 'need' })], [card('q1', 'SHOP-1/worker', NOW - 20 * min, q, 'SHOP-1')])
  expect(ids(s, { task: 'SHOP-1' })).toHaveLength(1)
  // the answer sent from the space's chat: its card says so, and the service drops its need after
  const sent = snapOf(s.tasks, [card('q1', 'SHOP-1/worker', NOW - 20 * min, { ...q, sent: 0, said: 'Yes' }, 'SHOP-1')])
  expect([ids(sent, { place: SHOP }), ids(sent, { task: 'SHOP-1' })]).toEqual([[], []])
  const gone = snapOf(s.tasks, [])
  expect([ids(gone, { place: SHOP }), ids(gone, { task: 'SHOP-1' })]).toEqual([[], []])
})

test('withdrawn or cancelled: a closed card, a typed ask answered or replaced, a task done or archived', () => {
  const ask = rawAsk('w5')
  const open = snapOf([asking('SHOP-5', ask)], [inferred('SHOP-5')], DOWN)
  expect(ids(open, { place: SHOP })).toEqual(['typed:w5'])
  // the worker took it back or another answered it: shepherdr-task records its outcome, so the service sends none
  expect(typedAskOf({ ...ask, outcome: 'answered' }, true)).toBeUndefined()
  expect(ids(snapOf([asking('SHOP-5', ask, { typedAsk: undefined, wait: undefined, status: 'work' })], [], DOWN), { place: SHOP })).toEqual([])
  // a new ask in its place: a new row, never the old one's id
  expect(ids(snapOf([asking('SHOP-5', rawAsk('w6'))], [inferred('SHOP-5')], DOWN), { place: SHOP })).toEqual(['typed:w6'])
  // its task done or archived
  expect(ids(snapOf([asking('SHOP-5', ask, { status: 'done' })], [inferred('SHOP-5')], DOWN), { place: SHOP })).toEqual([])
  expect(ids(snapOf([asking('SHOP-5', ask, { archived: NOW })], [inferred('SHOP-5')], DOWN), { place: SHOP })).toEqual([])
  // a card closed without an answer (Dismiss, talked over in the chat)
  const closed = snapOf([task('SHOP-1', { status: 'need' })], [card('q1', 'SHOP-1/worker', NOW, question('q1', 'Go?', { closed: 'Dismissed on the web' }), 'SHOP-1')])
  expect(allQuestions(closed, NOW)).toEqual([])
})

test("a typed ask is the worker's question to Shepherdr, its deadline passing or not (#883); the person's at once with no Shepherdr running", () => {
  const ask = rawAsk('w7', { deadline: NOW + 3 * min })
  const s = snapOf([asking('SHOP-7', ask)], [inferred('SHOP-7')])
  expect(ids(s, { place: SHOP })).toEqual([])
  expect(ids(s, { place: SHOP }, NOW + 3 * min)).toEqual([])
  const stopped = snapOf(s.tasks, s.needs, { places: [place(ROOT, { home: true }), place(SHOP, { shepherdr: 'stopped' }), place(BLOG)] })
  expect(ids(stopped, { place: SHOP })).toEqual(['typed:w7'])
  expect(assistantDown(stopped, SHOP)).toBe(true)
  // a machine that can't be read: its last rows stay, and it says nothing of whether Shepherdr stopped
  const far = snapOf(s.tasks, s.needs, { places: [place(ROOT, { home: true }), place(SHOP, { shepherdr: 'stopped', machine: 'vm' }), place(BLOG)],
    machines: [{ id: 'm:box', machine: 'box', name: 'box', status: 'idle', here: true }, { id: 'm:vm', machine: 'vm', name: 'vm', status: 'off', unreachableSince: '14:02' }] })
  expect(assistantDown(far, SHOP)).toBe(false)
})

test('a typed ask hidden under a later wait stays a row while no Shepherdr runs; the later wait is its own', () => {
  const ask = rawAsk('w8', { hidden: true })
  // failing checks took the task's wait record after the ask: the ask itself still counts
  const later = { wait: { id: 'w-checks', gen: 2, kind: 'attention', first: NOW - 2 * min, deadline: NOW + 3 * min } }
  const s = snapOf([asking('SHOP-8', ask, later)], [inferred('SHOP-8')], DOWN)
  expect(ids(s, { place: SHOP })).toEqual(['typed:w8'])
  // its Shepherdr running: past its deadline, still Shepherdr's (#883)
  expect(ids(snapOf([asking('SHOP-8', ask, later)], [inferred('SHOP-8')]), { place: SHOP })).toEqual([])
  expect(openQuestions(s, { task: 'SHOP-8' }, NOW)[0]?.typed).toMatchObject({ id: 'w8', hidden: true })
  // the ask handed up by Shepherdr: its hand-up row says it, not a second one
  const up = { at: NOW - min, what: 'Ask w8?', lead: 'w8' }
  const handed = snapOf([asking('SHOP-8', ask, { wait: { id: 'w8', gen: 1, kind: 'reply', first: ask.first, deadline: ask.deadline, up } })], [inferred('SHOP-8')])
  expect(ids(handed, { place: SHOP })).toEqual(['wait:w8'])
})

test('a hand-up keeps every task it holds when something else of the person’s comes up on one of them', () => {
  const up = { at: NOW - 3 * min, what: 'Which index?', choices: ['New', 'Old'], lead: 'w-a' }
  const two = (needs: any[]) => snapOf([
    task('SHOP-3', { status: 'need', wait: { id: 'w-a', gen: 1, kind: 'reply', first: NOW - 9 * min, deadline: NOW - 4 * min, up } }),
    task('SHOP-4', { status: 'need', wait: { id: 'w-b', gen: 1, kind: 'reply', first: NOW - 6 * min, deadline: NOW - min, up } }),
  ], [inferred('SHOP-3'), inferred('SHOP-4'), ...needs])
  // a permission on the second task (the person's, under Needs you's own row): the question still holds both
  const perm = (id: string) => card(`p-${id}`, `${id}/worker`, NOW - min, question(`p-${id}`, 'Run it?', { command: 'npm test' }), id)
  for (const s of [two([perm('SHOP-4')]), two([perm('SHOP-3')]), two([perm('SHOP-3'), perm('SHOP-4')])]) {
    expect(openQuestions(s, { place: SHOP }, NOW)).toMatchObject([{ id: 'wait:w-a', kind: 'handup', tasks: ['SHOP-3', 'SHOP-4'] }])
    expect(ids(s, { task: 'SHOP-3' })).toEqual(['wait:w-a'])
    expect(ids(s, { task: 'SHOP-4' })).toEqual(['wait:w-a'])
  }
})

test('a machine out of reach: its rows stay, saying so, and nothing new is made the person’s from its old read', () => {
  const off = { machines: [{ id: 'm:box', machine: 'box', name: 'box', status: 'idle', here: true }, { id: 'm:vm', machine: 'vm', name: 'vm', status: 'off', unreachableSince: '14:02' }] }
  const up = { at: NOW - 3 * min, what: 'Which index?', lead: 'w-a' }
  const handed = snapOf([task('SHOP-3', { on: 'vm', status: 'need', wait: { id: 'w-a', gen: 1, kind: 'reply', first: NOW - 9 * min, deadline: NOW - 4 * min, up } })], [inferred('SHOP-3')], off)
  expect(openQuestions(handed, { place: SHOP }, NOW)).toMatchObject([{ id: 'wait:w-a', stale: 'vm' }])
  // a typed ask hidden under a later wait, its deadline passing while its machine can't be read: not made a row then
  const ask = rawAsk('w8', { hidden: true, deadline: NOW + min })
  const s = snapOf([asking('SHOP-8', ask, { on: 'vm', wait: { id: 'w-checks', gen: 2, kind: 'attention', first: NOW - 2 * min, deadline: NOW + 3 * min } })], [inferred('SHOP-8')], off)
  expect(ids(s, { place: SHOP }, NOW + 2 * min)).toEqual([])
  // one that was the person's at its machine's last read (the service stamps it: service/typed-kept.ts) stays, saying so
  const was = { ...s, tasks: s.tasks.map((t: any) => ({ ...t, typedAsk: { ...t.typedAsk, yours: true } })) }
  expect(openQuestions(was, { place: SHOP }, NOW + 2 * min)).toMatchObject([{ id: 'typed:w8', stale: 'vm' }])
  // a typed ask under its own wait, the person's with no Shepherdr running: still a row once its machine drops (Needs
  // you hands its wait back to Shepherdr then, quiet), and a row in its task's tray too
  const mine = rawAsk('w9')
  const reach = (m: any) => snapOf([asking('SHOP-9', mine, { on: 'vm' })], [inferred('SHOP-9')], { ...m, ...DOWN })
  expect(ids(reach({ machines: [...off.machines.slice(0, 1), { ...off.machines[1], status: 'idle' }] }), { task: 'SHOP-9' })).toEqual(['typed:w9'])
  const stamped = reach(off)
  stamped.tasks[0].typedAsk.yours = true
  expect(openQuestions(stamped, { task: 'SHOP-9' }, NOW)).toMatchObject([{ id: 'typed:w9', stale: 'vm' }])
  // a reload during the outage (a new page, nothing it showed): rebuilt from the service's Needs you, its last read
  // standing, where the wait was the person's; one the service last had as Shepherdr's is not made a row
  const kept = (owner: 'you' | 'shepherdr') => ({ ...reach(off), attention: { at: NOW, actions: [{ id: 'wait:w9', owner, kind: 'wait', what: 'Ask w9?', since: mine.first, place: SHOP, task: 'SHOP-9', card: null, stale: 'vm', ...(owner === 'you' ? { up: 'no-shepherdr' } : {}) }] } })
  expect(openQuestions(kept('you'), { task: 'SHOP-9' }, NOW)).toMatchObject([{ id: 'typed:w9', stale: 'vm' }])
  expect(ids(kept('shepherdr'), { task: 'SHOP-9' })).toEqual([])
})

test('only questions: permissions, trust, sign-in, menus and Herdr’s own asks stay where they are; a plan is one', () => {
  expect(pinnable(question('p', 'Run a command', { command: 'npm test' }) as any)).toBe(false)
  expect(pinnable(question('t', 'Trust this folder?', { trust: true }) as any)).toBe(false)
  expect(pinnable(question('l', 'Sign in', { login: true }) as any)).toBe(false)
  expect(pinnable(question('menu:x', 'Pick one') as any)).toBe(false)
  expect(pinnable(question('plan', '', { kind: 'Plan', plan: '1. Do it' }) as any)).toBe(true)
  const s = snapOf([task('SHOP-1', { status: 'need' })], [card('plan', 'SHOP-1/worker', NOW, question('plan', '', { kind: 'Plan', plan: '1. Do it' }), 'SHOP-1')])
  expect(openQuestions(s, { task: 'SHOP-1' }, NOW)[0]?.what).toBe('A plan to approve')
  // a card read off a screen with no title: its worker's latest words say the question
  const bare = snapOf([task('SHOP-1', { status: 'need', report: { msg: 'Which install command first?' } })], [card('q2', 'SHOP-1/worker', NOW, question('q2', ''), 'SHOP-1')])
  expect(openQuestions(bare, { task: 'SHOP-1' }, NOW)[0]?.what).toBe('Which install command first?')
  // a review decision or "Out of review rounds" (by herdr): answered by a command, never a typed answer
  expect(typedAskOf(rawAsk('h', { by: 'herdr' }), true)).toBeUndefined()
})

test('rebuilt from what was kept: the same rows after a reload or a restart', () => {
  const ask = rawAsk('w9')
  const kept = { tasks: [{ id: 'SHOP-9', ask }] }
  // the service reads the task list again (shepherdr-task's own file) and the page gets a fresh snapshot
  const again = JSON.parse(JSON.stringify(kept))
  const build = (k: any) => snapOf([asking('SHOP-9', k.tasks[0].ask), task('SHOP-1', { status: 'need' })],
    [inferred('SHOP-9'), card('q1', 'SHOP-1/worker', NOW - 20 * min, question('q1', 'Which provider?'), 'SHOP-1')], DOWN)
  expect(openQuestions(build(again), { place: SHOP }, NOW)).toEqual(openQuestions(build(kept), { place: SHOP }, NOW))
  expect(ids(build(again), { place: SHOP })).toEqual(['need:SHOP-1/worker:q1', 'typed:w9'])
  // what the service sends: one line, its choices, no stray fields; nothing for a stopped or finished task
  expect(typedAskOf({ ...ask, q: '  Keep\n the  old sizes? ', choices: ['A', 'A', '', 3, 'B'] }, true)).toEqual({ id: 'w9', q: 'Keep the old sizes?', choices: ['A', 'B'], first: ask.first, deadline: ask.deadline })
  expect(typedAskOf(ask, false)).toBeUndefined()
  expect(typedAskOf({ id: 'x', q: 'Go?', at: NOW }, true)).toMatchObject({ first: NOW, deadline: NOW + 5 * min })
})

test('a hand-up holds every task its wait records name, whatever Needs you counts one of them under', () => {
  const up = { at: NOW - 3 * min, what: 'Which index?', lead: 'w-a' }
  const t = (id: string, wait: string) => ({ id, name: id, place: 'p:box:shop', status: 'need', state: 'need', on: 'box', created: '', age: '', at: NOW, agent: { chat: `${id}/worker` },
    wait: { id: wait, gen: 1, kind: 'reply', first: NOW - 9 * min, deadline: NOW - 4 * min, up } })
  // a permission on B: Needs you counts B under it, the question still holds both
  const s: any = { host: 'box', everything: 'p:box:root', machines: [{ id: 'm:box', machine: 'box', name: 'box', status: 'idle', here: true }],
    places: [{ id: 'p:box:shop', chat: 'p:box:shop', machine: 'box', shepherdr: 'running' }], tasks: [t('SHOP-3', 'w-a'), t('SHOP-4', 'w-b')],
    needs: [{ id: 'p', chat: 'SHOP-4/worker', place: 'p:box:shop', task: 'SHOP-4', at: NOW - min, question: { id: 'p', title: 'Run it?', command: 'npm test', to: '' } }] }
  expect(handUpTasks(s, 'w-a')).toEqual(['SHOP-3', 'SHOP-4'])
  expect(openQuestions(s, { place: 'p:box:shop' }, NOW).find((q) => q.kind === 'handup')?.tasks).toEqual(handUpTasks(s, 'w-a'))
})

// dmalis/shepherdr#898: a chat shows a hand-in as one line, so a decision that is the developer's own stays pinned:
// its question, in its space's tray and its task's, and gone once it is merged or the Assistant lands it (#882)
test("a hand-in that waits on the developer's own decision is pinned; one being merged is not", () => {
  const ready = task('SHOP-1', { status: 'ready', state: 'ready', needsAt: NOW - 5 * min, repo: 'branch', worktree: true, branch: 'task/x', base: 'main' })
  const held = task('SHOP-2', { needsAt: NOW - 9 * min, settings: { onHold: 'On hold: review isn’t fully green', onHoldWhy: 'review isn’t fully green', onHoldAt: NOW - 8 * min } })
  const s = snapOf([ready, held], [])
  expect(openQuestions(s, { place: SHOP }, NOW)).toMatchObject([
    { kind: 'decision', what: 'On hold: review isn’t fully green', tasks: ['SHOP-2'], chat: 'SHOP-2/worker' },
    { kind: 'decision', what: 'Merge its changes into main?', tasks: ['SHOP-1'], chat: 'SHOP-1/worker' },
  ])
  expect(ids(s, { task: 'SHOP-1' })).toEqual([`review:SHOP-1:${NOW - 5 * min}`])
  // merging (its Merge setting landed it, or the developer's Accept): nothing waits on them
  expect(ids(snapOf([{ ...ready, status: 'merging' }], []), { place: SHOP })).toEqual([])
  expect(ids(snapOf([{ ...ready, accepting: true }], []), { place: SHOP })).toEqual([])
})

// Layer 11c: a command the guard held for the developer is a pinned question (#600: shown on the Assistant's side and
// pinned), in its task's tray and its space's, or its space's alone when an Assistant was held; never a timeline row
test("a held command is a pinned question in its task's tray and its space's, standing until it is left", () => {
  const held = (id: string, x: any = {}) => ({ id, at: NOW - 30 * min, title: `Fix · Run it yourself?`, what: 'Run `hc server restart` yourself?', body: 'Recommended: run it only if you asked for exactly this',
    notify: true, stands: true, prompt: true, command: 'hc server restart', session: 'shepherdr', folder: '/w/shop', ...x })
  const s = snapOf([task('SHOP-1')], [], { alerts: [held('prompt:t1:aa', { task: 'SHOP-1', chat: 'SHOP-1/worker' }), held('prompt:t9:bb', { place: SHOP, what: 'Run `shepherdr update` yourself?' })] })
  const later = NOW + 10 * 60 * min   // hours on: it still stands
  expect(openQuestions(s, { task: 'SHOP-1' }, later)).toMatchObject([{ id: 'alert:prompt:t1:aa', kind: 'command', what: 'Run `hc server restart` yourself?', tasks: ['SHOP-1'], alert: { command: 'hc server restart', session: 'shepherdr' } }])
  expect(ids(s, { place: SHOP }, later)).toEqual(['alert:prompt:t1:aa', 'alert:prompt:t9:bb'])
  expect(openQuestions(s, { place: SHOP }, later)[1]).toMatchObject({ kind: 'command', tasks: [], place: SHOP })
  expect(ids(s, { place: BLOG }, later)).toEqual([])
  // an agent's ordinary alert is no question here
  const plain = snapOf([task('SHOP-1')], [], { alerts: [held('a1', { task: 'SHOP-1', prompt: undefined })] })
  expect(ids(plain, { task: 'SHOP-1' })).toEqual([])
})

// review round 1 of layer 11c: every held command stands as its own question until it is left: two on one task, one
// under a newer ordinary alert of its task, and one whose task is done meanwhile
test('every held command stays pinned until it is left, whatever else its task does', () => {
  const held = (id: string, at: number, x: any = {}) => ({ id, at, title: 'Run it yourself?', what: `Run ${id} yourself?`, body: '', notify: true, prompt: true, command: id, session: 'shepherdr', ...x })
  const s = snapOf([task('SHOP-1'), task('SHOP-2', { status: 'done', state: 'done' })], [], { alerts: [
    held('prompt:t1:aa', NOW - 9 * min, { task: 'SHOP-1' }), held('prompt:t1:bb', NOW - 8 * min, { task: 'SHOP-1' }),
    { id: 'plain', at: NOW - min, title: 'Tests failed', body: 'See the log', notify: true, task: 'SHOP-1' },
    held('prompt:t2:cc', NOW - 7 * min, { task: 'SHOP-2' })] })
  expect(ids(s, { task: 'SHOP-1' })).toEqual(['alert:prompt:t1:aa', 'alert:prompt:t1:bb'])
  expect(ids(s, { place: SHOP })).toEqual(['alert:prompt:t1:aa', 'alert:prompt:t1:bb', 'alert:prompt:t2:cc'])
})

// UI slice 2 (docs/specs/ui-rebuild.md): a chat's pinned bar lists what its red count counts, blockers first: what an
// agent waits on (a question, a prompt, words) before Shepherdr's own ask, before a hand-in that waits for a review
test('the pinned bar: a question an agent waits on comes before an older hand-in, each with its card', () => {
  const ready = task('SHOP-1', { status: 'ready', state: 'ready', needsAt: NOW - 50 * min, repo: 'branch', worktree: true, branch: 'task/x', base: 'main' })
  const s = snapOf([ready, task('SHOP-2')], [card('q1', 'SHOP-2/worker', NOW - 2 * min, question('q1', 'Stripe or Adyen?'), 'SHOP-2')])
  const bar = barItems(s, { place: SHOP }, NOW)
  expect(bar.map((i) => [i.action.kind, i.action.task])).toEqual([['prompt', 'SHOP-2'], ['review', 'SHOP-1']])
  // each carries the card it opens: the question's, the hand-in's decision
  expect(bar.map((i) => i.q?.kind)).toEqual(['card', 'decision'])
  // a task's own bar: its own alone
  expect(barItems(s, { task: 'SHOP-1' }, NOW).map((i) => i.action.kind)).toEqual(['review'])
  expect(barItems(s, { place: BLOG }, NOW)).toEqual([])
})

test('blockers first: questions, prompts and words an agent waits on, then asks, then reviews, then the rest', () => {
  const rank = (kind: string, alert?: object) => blockerRank({ kind, alert } as never)
  expect(['prompt', 'question', 'wait'].map((k) => rank(k))).toEqual([0, 0, 0])
  expect(rank('alert', { prompt: true })).toBe(0)
  expect([rank('ask'), rank('chat')]).toEqual([1, 1])
  expect(rank('review')).toBe(2)
  expect([rank('alert'), rank('triage')]).toEqual([3, 3])
})
