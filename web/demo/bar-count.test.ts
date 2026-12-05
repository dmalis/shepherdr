// UI slice 2 (docs/specs/ui-rebuild.md; VISION promise 6): a chat's pinned bar, the Tasks badge and Needs you are one
// number, on every day the demo can show, and nothing the question tray held is missing from the bar.
import { expect, test } from 'bun:test'
import { snapshot } from './data.ts'
import { barItems, openQuestions } from '../shared/open-questions.ts'
import { needsCount } from '../shared/view.ts'

const DAYS = ['normal', 'more', 'long', 'handup', 'triage', 'drafts', 'cards', 'asks', 'stalls', 'law', 'pins', 'pinstop', 'personask',
  'handupsent', 'mainred', 'mainfix', 'landing', 'landingup', 'landinggroup', 'late', 'latestop', 'waitingon', 'whosup', 'marks', 'settingask', 'held'] as const

test.each(DAYS)('?case=%s: each space bar counts what its red count counts, and holds every open question', (day) => {
  const s = snapshot(day)
  const now = Date.now()
  for (const p of s.places) {
    const bar = barItems(s, { place: p.id }, now)
    expect([p.name, bar.length]).toEqual([p.name, needsCount(s, p.id)])
    for (const q of openQuestions(s, { place: p.id }, now)) expect(bar.some((i) => i.q?.id === q.id)).toBe(true)
  }
  for (const t of s.tasks) {
    const bar = barItems(s, { task: t.id }, now)
    for (const q of openQuestions(s, { task: t.id }, now)) expect([t.id, bar.some((i) => i.q?.id === q.id)]).toEqual([t.id, true])
  }
})
