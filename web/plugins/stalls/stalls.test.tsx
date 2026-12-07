// The quiet stall view on the page (dmalis/shepherdr#488): a held install's line at the top of Tasks › Now, a stalled
// Working task's "With Shepherdr · …" line. Quiet: never counted in Needs you, never red; without the service's
// fields (the plugin off) nothing shows and every count is what it was.
import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot } from '@shared/types.ts'
import { NO_FILTER } from '@shared/task-filter.ts'
import { attentionOf } from '@shared/attention.ts'
import { isEverything, needsCount, taskInSpace, taskLine, taskOf } from '@shared/view.ts'
import { EV, STALL_WAITS, snapshot } from '../../demo/data.ts'
import { CAUSE_UNKNOWN, FIRST_SEEN, HELD_LABEL, HeldLines, MENU_LABEL, WAITS_FIRST, WAIT_LABEL, forWords, heldHere, menusHere, overdueCommands, waitLine, waitsHere } from './client.tsx'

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
  const here = NO_FILTER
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
  const here = NO_FILTER
  for (const p of s.places ?? []) expect(menusHere(s, here, p.id).length).toBe(isEverything(s, p.id) || taskInSpace(t, p.id) ? 1 : 0)
  const done = { ...s, attention: undefined, tasks: s.tasks.map((x) => (x.id === 'SHOP-15' ? { ...x, status: 'done' as const, state: 'done' as const } : x)) }
  expect(menusHere(done, NO_FILTER, 'p:mac-mini:~')).toEqual([])
})

// dmalis/shepherdr#597: the overdue waits, one quiet list under the held installs and menus
test('every overdue wait is a row in Everything, oldest first: what waits, its kind, its cause or "cause unknown"', () => {
  const s = withStalls()
  const html = renderToStaticMarkup(<HeldLines snap={s} place={EV} />)
  const rows = [...html.matchAll(/data-wait="([^"]+)"/g)].map((m) => m[1])
  // the oldest few, then the rest behind one "Show more" (the list never pushes the tasks far down)
  expect(rows).toEqual(STALL_WAITS.slice(0, WAITS_FIRST).map((w) => w.id))
  expect(html).toMatch(new RegExp(`<button type="button" class="fold stall-more" aria-expanded="false">.*Show ${STALL_WAITS.length - WAITS_FIRST} more</button>`))
  const few = { ...s, stalls: { held: [], waits: STALL_WAITS.slice(0, WAITS_FIRST) } }
  expect(renderToStaticMarkup(<HeldLines snap={few} place={EV} />)).not.toContain('stall-more')
  // newer waits past a machine's bound (service/stalls.ts WAITS_KEPT): counted in one quiet line, once all listed
  // show, naming the one command that lists every one there (shepherdr-task overdue), on each machine that counted some
  expect(html).not.toContain('stall-over')
  const here = { ...STALL_WAITS[1], id: '|held:t1:1:0', more: 3 }
  const over = { ...s, stalls: { held: [], waits: [STALL_WAITS[0], here] } }
  expect(renderToStaticMarkup(<HeldLines snap={over} place={EV} />)).toContain(
    '<p class="stall-over">3 newer waits not listed. To see them all, run <code>shepherdr-task overdue</code>.</p>')
  const one = { ...s, stalls: { held: [], waits: [{ ...here, more: 1 }] } }
  expect(renderToStaticMarkup(<HeldLines snap={one} place={EV} />)).toContain('1 newer wait not listed. To see it, run <code>shepherdr-task overdue</code>.')
  const both = [here, { ...here, id: 'vm|held:t2:1:0', more: 2 }, { ...here, id: 'vm|held:t3:1:0', more: 1 }, { ...here, id: 'vm|held:t4:1:0', more: 0 }]
  expect(overdueCommands(both)).toEqual(['shepherdr-task overdue', 'shepherdr-task --on vm overdue'])
  expect(overdueCommands(both.slice(1))).toEqual(['shepherdr-task --on vm overdue'])
  expect(new Set(STALL_WAITS.map((w) => w.kind)).size).toBe(8)
  expect(waitLine({ id: 'vm|held:t31:1:0', kind: 'ask', what: 'A request from shop to notes', since: 1, cause: null })).toBe(`${WAIT_LABEL.ask} · ${CAUSE_UNKNOWN}`)
  expect(CAUSE_UNKNOWN).toBe('cause unknown')
  expect(waitLine(STALL_WAITS.find((w) => w.kind === 'stopped')!)).toBe("Stopped · Out of allowance: its plan's limit")
  // no start time on record: its age is since Shepherdr first saw it, and it says so
  expect(waitLine(STALL_WAITS[0])).toBe(`${WAIT_LABEL.after} · after “Shared button styles” on vm · ${FIRST_SEEN}`)
  expect(html).not.toContain('c-red')
})

test('a wait row opens its task, else its space chat; with neither it only says it; its age is read in words', () => {
  const picked = ['|stopped:garden#4:1', '|held:t12:1:0', '|quiet:shop#22:1']
  const html = renderToStaticMarkup(<HeldLines snap={{ ...withStalls(), stalls: { held: [], waits: STALL_WAITS.filter((w) => picked.includes(w.id)) } }} place={EV} />)
  const row = (id: string) => { const at = html.indexOf(`data-wait="${id}"`); return html.slice(html.lastIndexOf('<', at), html.indexOf('</time>', at)) }
  expect(row('|stopped:garden#4:1')).toMatch(/^<button/)
  expect(row('|held:t12:1:0')).toMatch(/^<button/)
  const lone = { ...withStalls(), stalls: { held: [], waits: [{ ...STALL_WAITS[2], place: undefined }] } }
  const plain = renderToStaticMarkup(<HeldLines snap={noMenu(lone)} place={EV} />)
  expect(plain).toContain('role="note"')
  expect(plain).not.toContain('<button')
  const r = row('|quiet:shop#22:1')
  const [, named] = r.match(/aria-labelledby="([^"]+)"/)!, [, d] = r.match(/aria-describedby="([^"]+)"/)!
  expect(r).toContain(`id="${named}" class="l1">Share the review checklist<`)
  expect(d.split(' ').map((x) => r.includes(`id="${x}"`))).toEqual([true, true])
  expect(r).toMatch(/<time[^>]+dateTime="\d{4}-\d\d-\d\dT/i)
  expect(r).toContain('class="vh">for 25 minutes<')
})

// task "Handoff rows say what": two requests to one space, told apart at a glance
test('a request from another space says its subject, who asked, where it goes, its step and since when, and its cause', () => {
  const asks = STALL_WAITS.filter((w) => w.kind === 'ask')
  const html = renderToStaticMarkup(<HeldLines snap={{ ...withStalls(), stalls: { held: [], waits: asks } }} place={EV} />)
  const row = (id: string) => { const at = html.indexOf(`data-wait="${id}"`); return html.slice(html.lastIndexOf('<', at), html.indexOf('</button>', at)) }
  const [a, b] = asks.map((w) => row(w.id))
  expect(a).toContain('class="l1">Add a CSV export to the orders page<')
  expect(a).toContain('class="l2">Request from shop to notes · Sent, not delivered · cause unknown · asked by “Monthly orders report”<')
  expect(b).toContain('class="l1">Is the shared button style ready to use?<')
  expect(b).toContain('class="l2">Request from blog to notes · Sent, not delivered · its agent is busy<')
  // since when it was sent, read in words too
  expect(a).toContain('class="vh">for 13 minutes<')
  // its owner is the Assistant it goes to: a tap opens that space's chat (a button), and it is never a Needs you row
  expect(a).toMatch(/^<button/)
  expect(waitsHere(withStalls(), { ...NO_FILTER, view: 'needs' }, EV)).toEqual([])
  // nor under a red count's "Needs you in notes": that lists what the person must do, and this is not theirs
  const needsIn = { ...NO_FILTER, needs: ['p:mac-mini:notes'] }
  expect(waitsHere(withStalls(), needsIn, 'p:mac-mini:notes')).toEqual([])
  expect(heldHere(withStalls(), needsIn, 'p:mac-mini:notes')).toEqual([])
  expect(waitsHere(withStalls(), NO_FILTER, 'p:mac-mini:notes').map((w) => w.id)).toEqual(asks.map((w) => w.id))
})

test('in a space only its own waits: its tasks, or its own Assistant; only under All', () => {
  const s = withStalls()
  const here = NO_FILTER
  expect(waitsHere(s, here, 'p:mac-mini:blog').map((w) => w.kind)).toEqual(['after', 'held'])
  expect(waitsHere(s, here, 'p:mac-mini:notes').map((w) => w.kind)).toEqual(['ask', 'ask'])
  expect(waitsHere(s, here, EV)).toHaveLength(STALL_WAITS.length)
  // "Tasks follows the open space": All spaces picked in a space lists every space's waits, as Everything does
  expect(waitsHere(s, { ...NO_FILTER, allSpaces: true }, 'p:mac-mini:blog')).toHaveLength(STALL_WAITS.length)
  expect(waitsHere(s, { ...NO_FILTER, view: 'needs' }, EV)).toEqual([])
})

test('the waits never count: Needs you is the same with and without them, everywhere and in each space', () => {
  const s = withStalls()
  const none = { ...s, stalls: { held: s.stalls!.held } }
  expect(needsCount(s)).toBe(needsCount(none))
  for (const p of s.places ?? []) expect(needsCount(s, p.id)).toBe(needsCount(none, p.id))
})

test('a Space picked shows only the lines of that space: in Everything, or with All spaces (dmalis/shepherdr#1176)', () => {
  const s = withStalls()
  // where each line was said: its task's space (where it was asked), else the space it is in
  const spaceOf = (task?: string, place?: string) => {
    const t = task ? taskOf(s, task) : undefined
    return t ? t.asked || t.place : place
  }
  for (const at of [EV, 'p:mac-mini:blog']) {
    for (const p of s.places ?? []) {
      const f = { ...NO_FILTER, space: [p.id], allSpaces: at !== EV }
      expect(waitsHere(s, f, at).map((w) => w.id)).toEqual(STALL_WAITS.filter((w) => spaceOf(w.task, w.place) === p.id).map((w) => w.id))
      expect(heldHere(s, f, at).every((h) => spaceOf(h.task) === p.id)).toBe(true)
      expect(menusHere(s, f, at).every((n) => spaceOf(n.task, n.place) === p.id)).toBe(true)
    }
  }
  // the shop's: its held install and its agent on its own menu; never the blog's
  const shop = { ...NO_FILTER, space: [taskOf(s, 'SHOP-16')!.asked || taskOf(s, 'SHOP-16')!.place] }
  expect(heldHere(s, shop, EV).map((h) => h.id)).toEqual(['12'])
  expect(menusHere(s, shop, EV)).toHaveLength(1)
  expect(heldHere(s, { ...NO_FILTER, space: ['p:mac-mini:blog'] }, EV)).toEqual([])
  // a Machine or Project picked narrows them as it narrows the tasks: a line of no task has no project
  expect(waitsHere(s, { ...NO_FILTER, repo: ['nowhere'] }, EV)).toEqual([])
})
