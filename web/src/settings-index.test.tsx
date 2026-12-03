// Settings' search (dmalis/shepherdr#995): what a query finds, in what order, and that every indexed row is really on
// its section's page.
import { expect, test } from 'bun:test'
import { findSettings, INDEX, scoreOf, type Entry } from './settings-index.ts'

const labels = (q: string, entries: Entry[] = INDEX) => findSettings(q, entries).map((e) => `${e.sec} › ${e.label}`)

test('a label that starts with the words comes first, then a word inside a label, then a section, then other words', () => {
  const list: Entry[] = [
    { label: 'Must fix', sec: 'Review', words: 'merge findings' },
    { label: 'When main breaks', sec: 'Merge and landing' },
    { label: 'Merge', sec: 'Merge and landing' },
    { label: 'Theme', sec: 'General' },
  ]
  expect(labels('merge', list)).toEqual(['Merge and landing › Merge', 'Merge and landing › When main breaks', 'Review › Must fix'])
})

test('every word of the query must be found, in any order, whatever its case or accents', () => {
  expect(labels('ROUNDS review')).toEqual(['Review › Review rounds'])
  expect(labels('review rounds nothing')).toEqual([])
  expect(scoreOf({ label: 'When review isn’t fully green', sec: 'Review' }, 'isnt')).toBeGreaterThan(0)
})

test('people find a setting by the words they use, not only its name', () => {
  expect(labels('dark')[0]).toBe('General › Theme')
  expect(labels('approvals')[0]).toBe('Tasks › Who decides')
  expect(labels('api key')[0]).toBe('Secrets › Secrets')
  expect(labels('red ci')[0]).toBe('Merge and landing › When main breaks')
})

test('nothing typed finds nothing', () => {
  expect(findSettings('  ', INDEX)).toEqual([])
})

test('a row on two pages is a result on each, never twice on one', () => {
  expect(labels('late after')).toEqual(['Notifications › Late after', 'Tasks › Late after'])
})
