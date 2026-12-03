// Layer 12's numbers (docs/specs/layers/12-the-page.md): what a page is sent on a reconnect, resumed from its revision
// against the snapshot whole, on the demo's day; and how long a step takes to make and to follow. `bun web/demo/feed-numbers.ts`
import { Feed, feedText, follow } from '../shared/patch.ts'
import { snapshot } from './data.ts'

const day = snapshot('normal')
const f = new Feed({ epoch: 'n' })
f.publish(day)
const r0 = f.rev!
const whole = feedText(f.subscribe(null)!).length
const make: number[] = [], fol: number[] = []
let have = { rev: r0 as string, snap: day as unknown }
for (let i = 1; i <= 200; i++) {
  const s = { ...day, tasks: day.tasks.map((t, j) => (j === i % day.tasks.length ? { ...t, sub: `round ${i}` } : t)) }
  let t = performance.now()
  f.publish(s)
  make.push(performance.now() - t)
  t = performance.now()
  have = follow(have, f.subscribe(have.rev)!)!
  fol.push(performance.now() - t)
}
const p = (xs: number[], q: number) => [...xs].sort((a, b) => a - b)[Math.floor(q * (xs.length - 1))]!.toFixed(2)
const g = new Feed({ epoch: 'm' })
g.publish(day)
const g0 = g.rev!
const back = (n: number) => { for (let i = 1; i <= n; i++) g.publish({ ...day, tasks: day.tasks.map((t, j) => (j === i % day.tasks.length ? { ...t, sub: `away ${i}` } : t)) }) }
back(1)
const one = feedText(g.subscribe(g0)!).length
back(10)
const ten = feedText(g.subscribe(g0)!).length
console.log(JSON.stringify({ tasks: day.tasks.length, snapshotBytes: whole, resumeAfter1: one, resumeAfter10: ten, makeMs: { p50: p(make, 0.5), p95: p(make, 0.95) }, followMs: { p50: p(fol, 0.5), p95: p(fol, 0.95) } }))
