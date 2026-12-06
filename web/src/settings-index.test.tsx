// Settings' search (dmalis/shepherdr#995): what a query finds, in what order, and that every indexed row is really on
// its section's page.
import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot } from '@shared/types.ts'
import { snapshot } from '../demo/data.ts'
import { getState, setUI, type Registry, type SettingsSection } from './kernel.ts'
import { warmLater } from './later.tsx'
import { Section } from './settings.tsx'
import SCHEMA from '../shared/settings-schema.json'
import { findSettings, INDEX, isPart, scoreOf, type Entry } from './settings-index.ts'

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
  expect(labels('ROUNDS review')).toEqual(['Review › Review rounds', 'Review › Later review rounds'])   // #1149: its label has both words
  expect(labels('review rounds nothing')).toEqual([])
  expect(scoreOf({ label: 'When review isn’t fully green', sec: 'Review' }, 'isnt')).toBeGreaterThan(0)
})

test('people find a setting by the words they use, not only its name', () => {
  expect(labels('dark')[0]).toBe('General › Theme')
  expect(labels('who decides')[0]).toBe('Tasks › Approvals')   // its name before #603
  expect(labels('live product')[0]).toBe('Tasks › Preset')
  expect(labels('api key')[0]).toBe('Secrets › Secrets')
  expect(labels('red ci')[0]).toBe('Merge and landing › When main breaks')
})

test('nothing typed finds nothing', () => {
  expect(findSettings('  ', INDEX)).toEqual([])
})

test('a row on two pages is a result on each, never twice on one', () => {
  expect(labels('late after')).toEqual(['Notifications › Late after', 'Tasks › Late after'])
})

// The index points at rows by their label: a row renamed or moved to another page fails here, never in the person's
// search. Every section is drawn as the window draws it, on the demo's Settings day, Everywhere's and shop's.
const text = (html: string) => html.replace(/<wbr\/?>/g, '').replace(/<[^>]+>/g, ' ').replace(/&#x27;|&#39;|&#x2019;/g, '’').replace(/&amp;/g, '&').replace(/\s+/g, ' ')
const same = (s: string) => s.replace(/'/g, '’')

test('every indexed row is on its section’s page, at the scope it is indexed for', async () => {
  const snap = snapshot('settings') as Snapshot
  Object.assign(getState(), { snap })
  // the pages' parts that come later (laterView), here before the pages are drawn
  warmLater([], 0)
  await new Promise((r) => setTimeout(r, 1500))
  const shop = snap.config!.repos!.find((r) => r.name === 'shop')!.key
  const draw = (sec: string, repo: string | null) => {
    setUI({ settings: { scope: 'all', sec, repo } })
    return text(renderToStaticMarkup(<Section snap={snap} place="all" sec={sec} />))
  }
  const missing: string[] = []
  // a result that is the page itself only opens it; a row this device never shows is no result
  for (const e of INDEX.filter((e) => e.label !== e.sec)) {
    const at = e.project ? [shop] : e.everywhere || !isPart(e.sec) ? [null] : [null, shop]
    // a row its own rule hides at this scope (Keep the screen on without a wake lock, Changes to the vision file with
    // the vision off) is no result there
    for (const repo of at.filter((r) => !e.shown || e.shown(snap, r ? `repo:${r}` : 'all'))) {
      const page = same(draw(e.sec, repo))
      // a row its switch hides is found by that switch (Review's rows while review is off)
      if (!page.includes(same(e.label)) && !(e.under && page.includes(same(e.under)))) missing.push(`${e.sec} › ${e.label}${repo ? ' (shop)' : ''}`)
    }
  }
  expect(missing).toEqual([])
  setUI({ settings: null })
  Object.assign(getState(), { snap: null })
})

// dmalis/shepherdr#1154 (VISION promise 8: a switch is shown, never hidden): Land only up to date was declared, enforced
// and set from nowhere. Every setting the declaration lets a person set Everywhere or per project, on the pages of a
// task's life (Tasks, Review, Merge and landing), is a row of Settings, found by the index (whose own test above fails
// when an indexed row isn't on its page). The groups outside these pages are not held to it: Agents and Machine are
// pickers and cards, Moving Stable up is Channels' page, and Advanced is the settings file's own (docs/settings.md).
const PAGES = ['starting', 'working', 'review', 'landing', 'telling']
/** declared and set Everywhere or per project, shown nowhere yet: each a switch the person can't find. This list only
 *  shrinks: a key that gets its row leaves it (the next test fails until it does), and a new key never joins it. */
const NOT_SHOWN_YET: Record<string, string> = {
  'tasks.brief_review': 'Brief review before start',
  'tasks.understand_first': 'Understand first (advice)',
  'tasks.autopilot': 'Autopilot (advice)',
  'tasks.review_final_check': 'Final check (advice; replaced on the page by When review isn’t fully green)',
  'tasks.review_timing': 'Review timing',
  'tasks.review_timing_low': 'Review timing for low risk',
  'tasks.review_timing_medium': 'Review timing for medium risk',
  'tasks.review_timing_high': 'Review timing for high risk',
  'tasks.deploy': 'Deploy',
  'tasks.issue_required': 'An issue for each task',
}
const onPages = (SCHEMA.settings as { key: string; group: string; scopes?: string[]; retired?: boolean }[])
  .filter((r) => PAGES.includes(r.group) && !r.retired && (r.scopes ?? []).some((s) => s === 'everywhere' || s === 'repo'))

test('every setting a person can set on the task pages is a row of Settings, so a switch is never hidden', () => {
  const shown = new Set(INDEX.map((e) => e.key))
  expect(onPages.filter((r) => !shown.has(r.key) && !(r.key in NOT_SHOWN_YET)).map((r) => r.key)).toEqual([])
  expect(shown.has('tasks.land_up_to_date')).toBe(true)
})

test('a setting that got its row leaves the not-shown-yet list, and every name on it is declared', () => {
  const shown = new Set(INDEX.map((e) => e.key))
  const declared = new Set(onPages.map((r) => r.key))
  expect(Object.keys(NOT_SHOWN_YET).filter((k) => shown.has(k) || !declared.has(k))).toEqual([])
})

test('every row a plugin page names for search is on that page, at the scope search offers it', async () => {
  const pages: SettingsSection[] = []
  // each plugin's setup, into a registry that keeps only its settings pages
  const reg = new Proxy({ settings: pages }, { get: (t, k) => (k === 'settings' ? t.settings : []) }) as unknown as Registry
  for (const name of ['channel', 'triage', 'shortcuts', 'analytics']) (await import(`../plugins/${name}/client.tsx`)).default.setup(reg)
  // voice's client loads its call, which its own tests load first with a fake page: its settings page by itself
  const voice = await import('../plugins/voice/settings.tsx')
  pages.push({ name: voice.NAME, icon: 'mic', order: 80, scope: 'all', View: voice.VoiceSettings, rows: voice.ROWS })
  pages.sort((a, b) => a.order - b.order)
  // Triage's page comes later (laterView): here before it is drawn
  warmLater([], 0)
  await new Promise((r) => setTimeout(r, 1500))
  const snap = { ...snapshot('triage'), stableMoves: { hours: 24, hoursFrom: 'Default', e2e: true, e2eFrom: 'Default' } } as Snapshot
  Object.assign(getState(), { snap })
  const shop = snap.config!.repos!.find((r) => r.name === 'shop')!.key
  expect(pages.map((p) => p.name)).toEqual(['Channels', 'Triage', 'Shortcuts', 'Voice', 'Personal analytics'])
  const missing: string[] = []
  for (const p of pages) {
    expect(p.rows?.length).toBeGreaterThan(0)
    const draw = (repo: string | null) => {
      setUI({ settings: { scope: 'all', sec: p.name, repo } })
      return same(text(renderToStaticMarkup(<p.View place="all" />)))
    }
    for (const r of p.rows ?? []) {
      const row = typeof r === 'string' ? { label: r } : r
      const at = 'project' in row && row.project ? [shop] : 'everywhere' in row && row.everywhere ? [null] : [null, shop]
      const under = 'under' in row ? row.under : undefined
      for (const repo of at) {
        const page = draw(repo)
        if (!page.includes(same(row.label)) && !(under && page.includes(same(under)))) missing.push(`${p.name} › ${row.label}${repo ? ' (shop)' : ''}`)
      }
    }
  }
  expect(missing).toEqual([])
  setUI({ settings: null })
  Object.assign(getState(), { snap: null })
})

// The reviewer's blocker (round 1): focus moved to the found row's first control, and that was Merge's Reset, so a
// Return still held from the search cleared a project's value. Focus goes to the row itself; Tab goes on into it.
// Proven in a browser by shots (a held Return after opening Merge on shop leaves shop's Merge set); here the rule.
test('opening a result focuses its row, never a control in it', () => {
  const src = readFileSync(new URL('./settings-window.tsx', import.meta.url), 'utf8')
  const spot = src.slice(src.indexOf('function useSpot('), src.indexOf('/* ---------- what the window holds'))
  expect(spot).toContain('unit.tabIndex = -1')
  expect(spot).toContain('unit.focus({ preventScroll: true })')
  expect(spot).not.toMatch(/querySelector[^\n]*\.focus\(/)
})
