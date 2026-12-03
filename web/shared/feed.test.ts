// Core rebuild layer 12 (docs/specs/layers/12-the-page.md): the page over revisioned patches. subscribe(rev) gives a
// page what changed since the revision it has, each step naming the revision it builds on, or the snapshot whole when
// that base is gone; follow() builds it on the page, or says it can't (the page asks for it whole: never a blank).
import { expect, test } from 'bun:test'
import { Feed, follow, type Feeding } from './patch.ts'

const task = (id: string, title = `Task ${id}`) => ({ id, title, prompt: 'x'.repeat(500) })
const snap = (n: number, more: Record<string, unknown> = {}) => ({
  name: 'demo',
  tasks: Array.from({ length: 100 }, (_, i) => task(`t${i}`, i === 3 ? `Step ${n}` : `Task t${i}`)),
  last: { a: n },
  ...more,
})
const size = (f: Feeding) => JSON.stringify(f).length

test('a page at the current revision gets one step, naming the revision it builds on', () => {
  const f = new Feed({ epoch: 'e1' })
  f.publish(snap(0))
  const first = f.subscribe(null)!
  expect(first.type).toBe('snapshot')
  const step = f.publish(snap(1))!
  expect(step.base).toBe(first.rev)
  expect(step.rev).not.toBe(first.rev)
  const got = f.subscribe(first.rev)!
  expect(got).toEqual({ type: 'patches', rev: step.rev, steps: [step] })
  const have = follow({ rev: first.rev, snap: snap(0) }, got)
  expect(have).toEqual({ rev: step.rev, snap: snap(1) })
})

test('nothing changed: no step, the revision stays', () => {
  const f = new Feed({ epoch: 'e1' })
  f.publish(snap(0))
  const rev = f.rev
  expect(f.publish(JSON.parse(JSON.stringify(snap(0))))).toBeNull()
  expect(f.rev).toBe(rev)
  expect(f.subscribe(rev)).toEqual({ type: 'patches', rev: rev!, steps: [] })
})

test('a reconnect resumes: the steps since its revision, smaller than the snapshot, building the same', () => {
  const f = new Feed({ epoch: 'e1' })
  f.publish(snap(0))
  const r0 = f.rev!
  for (let n = 1; n <= 5; n++) f.publish(snap(n))
  const got = f.subscribe(r0)!
  expect(got.type).toBe('patches')
  if (got.type !== 'patches') return
  expect(got.steps.length).toBe(5)
  expect(size(got)).toBeLessThan(JSON.stringify(snap(5)).length / 10)
  expect(follow({ rev: r0, snap: snap(0) }, got)!.snap).toEqual(snap(5))
})

test('a reload (no revision) gets the snapshot whole, with its revision', () => {
  const f = new Feed({ epoch: 'e1' })
  f.publish(snap(0))
  f.publish(snap(1))
  const got = f.subscribe(undefined)!
  expect(got.type).toBe('snapshot')
  if (got.type !== 'snapshot') return
  expect(JSON.parse(got.json)).toEqual(snap(1))
  expect(got.rev).toBe(f.rev!)
  // a page builds from it like any other whole snapshot
  expect(follow<unknown>({ rev: null, snap: null }, got)).toEqual({ rev: f.rev!, snap: snap(1) })
})

test('a stale cursor gets the snapshot: another run of the service, a revision it no longer keeps, or one it never had', () => {
  const old = new Feed({ epoch: 'e1' })
  old.publish(snap(0))
  const fromBefore = old.rev!
  const f = new Feed({ epoch: 'e2', keep: 3 })
  f.publish(snap(0))
  expect(f.subscribe(fromBefore)!.type).toBe('snapshot')
  const r0 = f.rev!
  for (let n = 1; n <= 4; n++) f.publish(snap(n))
  // four steps since r0, three kept: r0 is gone
  expect(f.subscribe(r0)!.type).toBe('snapshot')
  expect(f.subscribe('e2.999')!.type).toBe('snapshot')
  expect(f.subscribe('nonsense')!.type).toBe('snapshot')
})

test('a slow tab whose steps would weigh more than the snapshot is reset to the snapshot', () => {
  const f = new Feed({ epoch: 'e1', keep: 100 })
  f.publish(snap(0))
  const r0 = f.rev!
  // every task renamed, many times: the steps are bigger than the snapshot they build
  for (let n = 1; n <= 6; n++) f.publish({ ...snap(n), tasks: snap(n).tasks.map((t) => ({ ...t, title: `${t.title} ${n}` })) })
  const got = f.subscribe(r0)!
  expect(got.type).toBe('snapshot')
  // and the feed itself keeps no more than its byte bound
  const f2 = new Feed({ epoch: 'e1', bytes: 2000 })
  f2.publish(snap(0))
  const s0 = f2.rev!
  for (let n = 1; n <= 40; n++) f2.publish(snap(n))
  expect(f2.subscribe(s0)!.type).toBe('snapshot')
  expect(f2.kept().bytes).toBeLessThanOrEqual(2000)
})

test('two tabs at two revisions each get their own steps, and both reach the same snapshot', () => {
  const f = new Feed({ epoch: 'e1' })
  f.publish(snap(0))
  const a = { rev: f.rev, snap: snap(0) as unknown }
  f.publish(snap(1))
  f.publish(snap(2))
  const b = { rev: f.rev, snap: snap(2) as unknown }
  f.publish(snap(3))
  const ga = f.subscribe(a.rev)!, gb = f.subscribe(b.rev)!
  expect(ga.type === 'patches' && ga.steps.length).toBe(3)
  expect(gb.type === 'patches' && gb.steps.length).toBe(1)
  expect(follow(a, ga)).toEqual(follow(b, gb))
  expect(follow(a, ga)!.snap).toEqual(snap(3))
})

test('a lost response: a step whose base is not the page\'s revision is not applied, the page asks again', () => {
  const f = new Feed({ epoch: 'e1' })
  f.publish(snap(0))
  const r0 = f.rev!
  f.publish(snap(1))
  const step2 = f.publish(snap(2))!
  // the page missed step 1: step 2 builds on a revision it doesn't have
  expect(follow({ rev: r0, snap: snap(0) }, { type: 'patches', rev: step2.rev, steps: [step2] })).toBeNull()
  // nothing to build on (a page with no snapshot yet)
  expect(follow({ rev: null, snap: null }, { type: 'patches', rev: step2.rev, steps: [step2] })).toBeNull()
  // asked again, it gets both, and they build
  expect(follow({ rev: r0, snap: snap(0) }, f.subscribe(r0)!)!.snap).toEqual(snap(2))
})

test('a step the page can\'t apply never drops a section: the page keeps what it had and asks again (11f)', () => {
  const have = { rev: 'e1.1', snap: snap(0) as unknown }
  const broken: Feeding = { type: 'patches', rev: 'e1.2', steps: [{ base: 'e1.1', rev: 'e1.2', patch: { items: { tasks: { up: [{ id: 'x' }] } } } }] }
  expect(follow(have, broken)).toBeNull()
  expect(have.snap).toEqual(snap(0))
  // a chain with a gap inside it
  const gap: Feeding = { type: 'patches', rev: 'e1.4', steps: [{ base: 'e1.1', rev: 'e1.2', patch: {} }, { base: 'e1.3', rev: 'e1.4', patch: {} }] }
  expect(follow(have, gap)).toBeNull()
})

test('random changes, followed from any revision kept, always give the snapshot sent', () => {
  let seed = 11
  const rnd = (n: number) => ((seed = (seed * 1103515245 + 12345) % 2 ** 31), seed % n)
  const f = new Feed({ epoch: 'e1', keep: 400, bytes: 1 << 24 })
  let s: Record<string, unknown> = snap(0)
  const seen: { rev: string; snap: unknown }[] = []
  f.publish(s)
  seen.push({ rev: f.rev!, snap: structuredClone(s) })
  for (let round = 0; round < 150; round++) {
    const tasks = [...(s.tasks as { id: string }[])]
    const op = rnd(4)
    if (op === 0) tasks.splice(rnd(tasks.length + 1), 0, task(`n${round}`))
    else if (op === 1 && tasks.length) tasks.splice(rnd(tasks.length), 1)
    else if (op === 2 && tasks.length) tasks[rnd(tasks.length)] = { ...tasks[rnd(tasks.length)]!, id: tasks[rnd(tasks.length)]!.id }
    else s = { ...s, last: { a: round, [`k${rnd(5)}`]: round } }
    s = { ...s, tasks }
    f.publish(s)
    seen.push({ rev: f.rev!, snap: structuredClone(s) })
  }
  for (const at of seen.filter((_, i) => i % 7 === 0)) expect(follow(at, f.subscribe(at.rev)!)!.snap).toEqual(s)
})
