// The quiet stall view on the page (dmalis/shepherdr#488): a held install's line at the top of Tasks › Now, a stalled
// Working task's "With Shepherdr · …" line. Quiet: never counted in Needs you, never red; without the service's
// fields (the plugin off) nothing shows and every count is what it was.
import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot } from '@shared/types.ts'
import { NO_FILTER } from '@shared/task-filter.ts'
import { attentionOf } from '@shared/attention.ts'
import { isEverything, needsCount, taskInSpace, taskLine, taskOf } from '@shared/view.ts'
import { snapshot } from '../../demo/data.ts'
import { HELD_LABEL, HeldLines, MENU_LABEL, forWords, heldHere, menusHere } from './client.tsx'

const withStalls = () => snapshot('stalls')
/** the same day as the plugin off: the service sends neither field */
const without = (s: Snapshot): Snapshot => ({ ...s, stalls: undefined, tasks: s.tasks.map(({ stall: _, ...t }) => t) })
/** and with no agent on its own menu: its card is the service's own Needs you item, there with the plugin off too */
const noMenu = (s: Snapshot): Snapshot => ({ ...s, needs: (s.needs ?? []).filter((n) => !n.question?.menu) })

test('a stalled Working task says so with its tier, and stays Working', () => {
  const s = withStalls()
  const t = taskOf(s, 'SHOP-22')!
  expect(taskLine(t)).toBe('With Shepherdr · Went quiet: nothing for 25 min')
  expect(t.status).toBe('work')
})

test('never counted: Needs you is the same with and without the stall view, everywhere and in each space', () => {
  const s = withStalls()
  const off = without(s)
  expect(needsCount(s)).toBe(needsCount(off))
  for (const p of s.places ?? []) expect(needsCount(s, p.id)).toBe(needsCount(off, p.id))
  expect(s.attention).toEqual(off.attention)
})

test('the held install shows everywhere, and in a space only with its run there', () => {
  const s = withStalls()
  expect(heldHere(s, NO_FILTER, 'p:mac-mini:~').map((h) => h.id)).toEqual(['12'])
  const here = { ...NO_FILTER, here: true }
  const runAt = taskOf(s, 'SHOP-16')!
  const spaces = (s.places ?? []).map((p) => p.id)
  const shown = spaces.filter((p) => heldHere(s, here, p).length)
  // Everything (each machine's ~) shows every space's tasks, so every held install
  expect(shown).toEqual(spaces.filter((p) => isEverything(s, p) || taskInSpace(runAt, p)))
  expect(shown.length).toBeGreaterThan(0)
  expect(shown.length).toBeLessThan(spaces.length)
})

test('only under All: the Needs you view (or another) lists only its own rows', () => {
  const s = withStalls()
  expect(heldHere(s, { ...NO_FILTER, view: 'needs' }, 'p:mac-mini:~')).toEqual([])
})

test('its line: what holds it and for how long, a button to its run, never red', () => {
  const html = renderToStaticMarkup(<HeldLines snap={withStalls()} place="p:mac-mini:~" />)
  expect(html).toContain(HELD_LABEL)
  expect(html).toContain('With Shepherdr · v3.2.25 waits on patch #12')
  expect(html).toContain('<button')
  expect(html).toContain('Open its run.')
  expect(html).not.toContain('c-red')
  // without the run to open it only says it
  const s = withStalls()
  const noRun = noMenu({ ...s, stalls: { held: s.stalls!.held.map(({ task: _, ...h }) => h) } })
  const plain = renderToStaticMarkup(<HeldLines snap={noRun} place="p:mac-mini:~" />)
  expect(plain).not.toContain('<button')
  expect(plain).toContain('role="note"')
})

test('switched off (no fields from the service): nothing shows', () => {
  expect(renderToStaticMarkup(<HeldLines snap={noMenu(without(withStalls()))} place="p:mac-mini:~" />)).toBe('')
  expect(taskLine(taskOf(without(withStalls()), 'SHOP-22')!)).not.toContain('Went quiet')
})

// never-stalls 4a: an agent on its own menu (Codex's rate-limit switch) is the service's red Needs you item; the stall
// view only adds a line saying where the work stands still, read off that same open action
test('an agent on its own menu: red under Needs you, and one line here that opens its task', () => {
  const s = withStalls()
  const t = taskOf(s, 'SHOP-15')!
  expect(t.status).toBe('need')
  expect(attentionOf(s).actions.filter((a) => a.task === 'SHOP-15').map((a) => [a.owner, a.id])).toEqual([['you', 'need:SHOP-15/worker:scr-t51-1']])
  expect(menusHere(s, NO_FILTER, 'p:mac-mini:~').map((n) => n.id)).toEqual(['scr-t51-1'])
  const html = renderToStaticMarkup(<HeldLines snap={s} place="p:mac-mini:~" />)
  expect(html).toContain(MENU_LABEL)
  expect(html).toContain('data-stall-menu="scr-t51-1"')
  expect(html).toContain('Needs you · A reviewer of Bigger checkout button on phones waits on Codex&#x27;s rate-limit menu')
  // its name is its title; what it shows under it and its age, read in words, describe it (no label over them)
  const row = html.slice(html.indexOf('data-stall-menu'))
  const [, named] = row.match(/aria-labelledby="([^"]+)"/)!, [, d] = row.match(/aria-describedby="([^"]+)"/)!
  expect(row).toContain(`id="${named}" class="l1">${MENU_LABEL}<`)
  expect(d.split(' ').map((x) => row.includes(`id="${x}"`))).toEqual([true, true])
  expect(row.slice(0, row.indexOf('>'))).not.toContain('aria-label=')
  expect(row).toMatch(/class="vh">(for \d+ (minute|hour|day|week)s?|just now)</)
  expect([forWords('6m'), forWords('1h'), forWords('now')]).toEqual(['for 6 minutes', 'for 1 hour', 'just now'])
  // only under All, in a space only its own tasks', and never for a task that's done
  expect(menusHere(s, { ...NO_FILTER, view: 'needs' }, 'p:mac-mini:~')).toEqual([])
  const here = { ...NO_FILTER, here: true }
  for (const p of s.places ?? []) expect(menusHere(s, here, p.id).length).toBe(isEverything(s, p.id) || taskInSpace(t, p.id) ? 1 : 0)
  const done = { ...s, attention: undefined, tasks: s.tasks.map((x) => (x.id === 'SHOP-15' ? { ...x, status: 'done' as const, state: 'done' as const } : x)) }
  expect(menusHere(done, NO_FILTER, 'p:mac-mini:~')).toEqual([])
})
