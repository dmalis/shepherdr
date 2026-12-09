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
// and set from nowhere. Every setting the declaration lets a person set (Everywhere, per project, per space or per
// machine) is a row of Settings, found by the index (whose own test above fails when an indexed row isn't on its page),
// or is named below with where it is shown instead, or that it is not shown yet.
/** declared and set somewhere, with no row of its own in the index: where it is shown instead, or NOT SHOWN. This list
 *  only shrinks: a key that gets its row leaves it (the next test fails until it does), and a new key never joins it. */
const NOT_INDEXED: Record<string, string> = {
  // not shown anywhere yet: each a switch the person can't find (follow-ups)
  'tasks.brief_review': 'NOT SHOWN: Brief review before start',
  'tasks.understand_first': 'NOT SHOWN: Understand first (advice)',
  'tasks.autopilot': 'NOT SHOWN: Autopilot (advice)',
  'tasks.review_final_check': 'NOT SHOWN: Final check (advice; its page row was replaced by When review isn’t fully green)',
  'tasks.review_timing': 'NOT SHOWN: Review timing',
  'tasks.review_timing_low': 'NOT SHOWN: Review timing for low risk',
  'tasks.review_timing_medium': 'NOT SHOWN: Review timing for medium risk',
  'tasks.review_timing_high': 'NOT SHOWN: Review timing for high risk',
  'tasks.deploy': 'NOT SHOWN: Deploy',
  'tasks.issue_required': 'NOT SHOWN: An issue for each task',
  // Advanced: the settings file's own (docs/settings.md), or a plugin's page; not checked row by row here
  'tasks.branch': 'Advanced', 'tasks.worktree_root': 'Advanced', 'tasks.accept_command': 'Advanced', 'tasks.archive_after': 'Advanced',
  'tasks.claude_flags': 'Advanced', 'tasks.codex_flags': 'Advanced', 'tasks.review_records': 'Advanced', 'tasks.takes_asks': 'Advanced',
  'automations.enabled': 'Advanced', 'rebuild.effective_settings': 'Advanced',
  // a plugin's own settings page, named for search by that page (the plugin-page test below)
  'alerts': 'Space alerts: the space page', 'agents.reactions': 'Reactions plugin page', 'agents.suggestions': 'Suggested replies plugin page',
  'agents.feedback': 'Feedback plugin page', 'agents.feedback_repo': 'Feedback plugin page',
  'channels.promote_hours': 'Channels page', 'channels.promote_e2e': 'Channels page', 'channels.promote_card': 'Channels page',
  // the Machines page's cards, found by its Start limits row
  'machine.start_load': 'Start limits row', 'machine.start_disk': 'Start limits row', 'machine.low_priority': 'Machines card',
  'machine.worker_memory': 'Machines card', 'machine.home': 'Machines card',
}
const everySet = (SCHEMA.settings as { key: string; scopes?: string[]; retired?: boolean }[]).filter((r) => !r.retired && (r.scopes ?? []).some((s) => s !== 'task'))

test('every setting a person can set is a row of Settings or named as shown elsewhere, so a switch is never hidden', () => {
  const shown = new Set(INDEX.map((e) => e.key))
  expect(everySet.filter((r) => !shown.has(r.key) && !(r.key in NOT_INDEXED)).map((r) => r.key)).toEqual([])
  expect(shown.has('tasks.land_up_to_date')).toBe(true)
})

test('a setting that got its row leaves the not-indexed list, and every name on it is declared', () => {
  const shown = new Set(INDEX.map((e) => e.key))
  const declared = new Set(everySet.map((r) => r.key))
  expect(Object.keys(NOT_INDEXED).filter((k) => shown.has(k) || !declared.has(k))).toEqual([])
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
  const snap = { ...snapshot('triage'), stableMoves: { hours: 24, hoursFrom: 'Default', e2e: true, e2eFrom: 'Default', card: true, cardFrom: 'Default' } } as Snapshot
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
