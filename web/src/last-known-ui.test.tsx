// fork #596: while Shepherdr can't be reached, each status that shows reads as Last known, to the eye and to a screen
// reader, and stands still: no turning ring, no time left, no red count, no answer buttons; the words stay readable.
import { afterEach, expect, setSystemTime, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Chat, Question, Task } from '@shared/types.ts'
import { schedulesOf } from '@shared/view.ts'
import { chats as demoChats, snapshot } from '../demo/data.ts'
import { mockModule } from '@client/mock-module.ts'

// the formatted words need a browser (DOMPurify): here they are drawn as they are (as working.test.tsx does)
await mockModule(import.meta, '@plugins/chat/markdown.tsx', () => ({ Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t }))
;(globalThis as { location?: unknown }).location ??= new URL('http://127.0.0.1/')
const { getState, setUI } = await import('./kernel.ts')
const { StatusIcon } = await import('@plugins/tasks/icon.tsx')
const { ChecksCard } = await import('@plugins/tasks/checks-card.tsx')
const { QuestionCard, SecretCard } = await import('@plugins/chat/cards.tsx')
const { Jobs } = await import('@plugins/chat/jobs.tsx')
const { BackgroundNote, WorkingSign } = await import('@plugins/chat/client.tsx')
const { GitStrip, HeadPr, ReviewCard, TaskRow } = await import('@plugins/tasks/client.tsx')
const { markPast } = await import('./past.ts')
const { send } = await import('./send.ts')
const { tstate } = await import('@shared/view.ts')
const { History } = await import('@plugins/schedules/history.tsx')
const { MachineCard } = await import('./machine-card.tsx')
const { NeedsCount } = await import('./needs-count.tsx')
const { OfflineLine } = await import('./offline-line.tsx')
const { regionLines, regionUp, resetSaid, say } = await import('./live.ts')
const { withoutLeft } = await import('./states.ts')

const AT = new Date(2026, 10, 28, 14, 2).getTime()
const snap = snapshot('normal')
const lose = () => setUI({ offline: AT })
afterEach(() => {
  setSystemTime()
  setUI({ offline: null })
  Object.assign(getState(), { snap: null, stale: {} })
  resetSaid()
})
const html = (n: React.ReactNode) => renderToStaticMarkup(<>{n}</>)

test('the top line: since the first failure, plain, no button', () => {
  // the clock stands an hour after AT (local time), so "since" reads 14:02 on any date and in any time zone: on the
  // real clock it read "Nov 28" from six days on (2026-12-04 14:02 UTC), and failed every run
  setSystemTime(new Date(2026, 10, 28, 15, 0))
  expect(html(<OfflineLine />)).toBe('')
  lose()
  const line = html(<OfflineLine />)
  expect(line).toMatch(/^<div class="tline"><span><span class="tl-lead">Can&#x27;t reach Shepherdr since [^<]*(2:02|14:02)[^<]*<\/span>/)
  // its last words label everything under it, in every view: shortened on a phone, never dropped (last-known.css)
  expect(line).toContain('</span> <span class="tl-lk">· <span class="tl-long">Showing last known</span><span class="tl-short">Last known</span></span>')
  expect(line).toMatch(/<span class="tl-tiny">Disconnected since [^<]*(2:02|14:02)[^<]*<\/span>/)
  expect(line).not.toContain('<button')
  const css = readFileSync(new URL('./last-known.css', import.meta.url), 'utf8')
  expect(css).toContain('@media (max-width:480px){.tline .tl-long{display:none}.tline .tl-short{display:inline}}')
  expect(css).toContain('@media (max-width:374px){.tline .tl-lead{display:none}.tline .tl-tiny{display:inline}}')
  // the phone's Spaces drawer covers that line, so it carries its own over its counts, always the short words
  expect(html(<OfflineLine inDrawer />)).toMatch(/^<div class="tline tl-in">/)
  expect(css).toContain('.tline.tl-in .tl-lead,.tline.tl-in .tl-long{display:none}')
  expect(css).toContain('.tline.tl-in .tl-tiny,.tline.tl-in .tl-short{display:inline}')
  const app = readFileSync(new URL('./App.tsx', import.meta.url), 'utf8')
  expect(app).toMatch(/<SideDrawer>\s*(\{\/\*[^]*?\*\/\}\s*)?<OfflineLine inDrawer \/>\s*<List snap=\{snap\} \/>/)
})

test('a task working: its mark dims and stands still, said as Last known, with no time left', () => {
  // one whose ring turns while live (working, no share reported yet)
  const t = snap.tasks.find((x) => html(<StatusIcon t={x} />).includes('turn')) as Task
  expect(t).toBeDefined()
  lose()
  const past = html(<StatusIcon t={t} />)
  expect(past).toContain('class="tring t-working past"')
  expect(past).toMatch(/aria-label="Last known: [^"]+"/)
  expect(past).not.toContain('turn')
  expect(past).not.toContain('class="tl"')
})

test('a status said as last known carries no estimate of the time left', () => {
  expect(withoutLeft("Waiting for GitHub's checks · 1 of 2 passed · about 8 min")).toBe("Waiting for GitHub's checks · 1 of 2 passed")
  expect(withoutLeft('Writing tests · 12 min left')).toBe('Writing tests')
  expect(withoutLeft('Almost there · almost done')).toBe('Almost there')
  const t = snap.tasks.find((x) => x.checksWait?.state === 'running')!
  expect(html(<StatusIcon t={t} />)).toMatch(/aria-label="[^"]*about \d+ min"/)
  lose()
  expect(html(<StatusIcon t={t} />)).toMatch(/aria-label="Last known: Waiting for GitHub&#x27;s checks · \d of \d passed"/)
})

test('the Needs you count: quiet and said as Last known', () => {
  expect(html(<NeedsCount n={2} onOpen={() => {}} />)).toContain('class="cnt needs"')
  lose()
  const past = html(<NeedsCount n={2} onOpen={() => {}} />)
  expect(past).toContain('<span class="cnt">2</span>')
  expect(past).toContain('aria-label="Last known: 2 need you"')
})

test('a check card: Last known, its clock and time left stopped, no longer a live region', () => {
  const t = snap.tasks.find((x) => x.checksWait && x.checksWait.state === 'running')!
  lose()
  const past = html(<ChecksCard t={t} />)
  expect(past).toContain('Last known · ')
  expect(past).not.toMatch(/about \d+ min|almost done|of about/)
  expect(past).not.toContain('role="status"')
})

const q: Question = { id: 'q1', title: 'Deploy now?', kind: 'Question', choices: [{ label: 'Ship it' }, { label: 'Wait' }] } as Question

test('an open question from before: readable as history, its choices listed, nothing to press', () => {
  expect(html(<QuestionCard q={q} chat="p:x" />)).toContain('<button')
  const past = html(<QuestionCard q={q} chat="p:x" past />)
  expect(past).toContain('Last known · it can be answered once Shepherdr is back')
  expect(past).toContain('Deploy now?')
  // its choices as the decision card's rows, listed, none pressable
  expect(past).toMatch(/<ul class="dc-opts" aria-label="Its choices"><li class="dc-opt">(?:(?!<\/li>).)*Ship it<\/span><\/li><li class="dc-opt">(?:(?!<\/li>).)*Wait<\/span><\/li><\/ul>/)
  expect(past).not.toContain('<button')
})

test('the working sign: one still line in words, no dots', () => {
  const c = { key: 'p:still', cli: 'claude', messages: [{ id: 'm0', who: 'you', text: 'go' }], working: true, doing: 'Running tests' } as Chat
  expect(html(<WorkingSign chat={c} />)).toContain('wdots')
  lose()
  const past = html(<WorkingSign chat={c} />)
  expect(past).toMatch(/>Last known · [^<]+</)
  expect(past).not.toContain('wdots')
})

test('jobs: Last known, with no ages counting on', () => {
  const c = Object.values(demoChats).find((x) => (x.jobs?.length ?? 0) === 1)!
  const now = html(<Jobs chat={c} />)
  const past = html(<Jobs chat={c} past />)
  expect(past).toContain('Last known')
  expect(past.length).toBeLessThan(now.length + 40)
  expect(now).toMatch(/>\d+m</)
  expect(past).not.toMatch(/>\d+m</)
})

test('a machine card: its health and work as Last known, its dot dimmed', () => {
  const m = snap.machines[0]!
  const props = { m, role: 'Linked', agents: 3, working: 1, limits: [], foldable: false }
  const past = html(<MachineCard {...props} past />)
  expect(past).toMatch(/<span class="mc-hst"[^>]*>Last known: /)
  expect(past).toContain('mc-dot')
  expect(past).toMatch(/class="mc-dot [a-z]+ past"/)
  expect(html(<MachineCard {...props} />)).not.toContain('Last known')
})

test('a history dialog left open: last known meanwhile, then the runs it has now, or that it is gone', () => {
  Object.assign(getState(), { snap })
  const x = schedulesOf(snap).find((s) => !s.once && (s.runs?.length ?? 0) > 1)!
  // one dialog, as opened: it reads its schedule from what shows, by id, each time it draws (the browser check,
  // web/demo/live-check.ts, keeps one open in a page through a loss)
  const dialog = <History id={x.id} name={x.name} close={() => {}} />
  const rows = (h: string) => h.split('class="row').length - 1
  const live = html(dialog)
  expect(live).toContain('<p>Earlier runs</p>')
  lose()
  expect(html(dialog)).toContain('<p>Last known · earlier runs</p>')
  // back, and its runs moved on meanwhile: one more, and the schedule renamed
  const runs = [{ at: Date.now(), task: x.runs![0]!.task }, ...x.runs!]
  const each = (s: typeof snap, f: (list: NonNullable<typeof snap.automations>[string]) => typeof list) => ({ ...s, automations: Object.fromEntries(Object.entries(s.automations ?? {}).map(([k, list]) => [k, f(list)])) })
  const moved = each(snap, (list) => list.map((s) => (s.id === x.id ? { ...s, name: `${x.name}, renamed`, runs } : s)))
  Object.assign(getState(), { snap: moved })
  setUI({ offline: null })
  const back = html(dialog)
  expect(back).toContain(`<h2>${x.name}, renamed</h2>`)
  expect(rows(back)).toBe(rows(live) + 1)
  // and then gone
  Object.assign(getState(), { snap: each(moved, (list) => list.filter((s) => s.id !== x.id)) })
  const gone = html(dialog)
  expect(gone).toContain('This schedule is gone')
  expect(gone).toContain(`<h2>${x.name}</h2>`)
})

test('a question an unstarted Assistant kept from before: history with all its words, said as no longer waiting', () => {
  const asked: Question = { ...q, id: 'q-kept', asks: 'Claude Code asks', why: 'The guard held it: it writes outside the folder.', screen: 'Do you want to proceed?\n❯ 1. Yes', choices: [{ label: 'Ship it', description: 'Deploys now' }, { label: 'Wait' }] }
  expect(html(<QuestionCard q={asked} chat="p:x" />)).toContain('<button')
  markPast(asked)
  const kept = html(<QuestionCard q={asked} chat="p:x" />)
  expect(kept).toContain('Asked earlier · nothing waits on it now')
  for (const words of ['Claude Code asks', 'The guard held it', 'Do you want to proceed?', 'Deploys now', 'Wait']) expect(kept).toContain(words)
  expect(kept).not.toContain('<button')
  expect(kept).not.toContain('data-ask')
})

test('a secret asked for from before: its name and why, nothing to paste, save or decline', () => {
  const ask = { id: 's1', name: 'STRIPE_KEY', why: 'To charge test cards', levels: [{ id: 'all', label: 'Everywhere' }] }
  expect(html(<SecretCard ask={ask} chat="p:x" />)).toContain('<input')
  for (const past of [html(<SecretCard ask={ask} chat="p:x" past />), (markPast(ask), html(<SecretCard ask={ask} chat="p:x" />))]) {
    expect(past).toContain('A secret: STRIPE_KEY')
    expect(past).toContain('To charge test cards')
    expect(past).not.toContain('<input')
    expect(past).not.toContain('<button')
  }
})

test('a task\'s row and page, with a branch and in the folder alone: Last known, no time left, its PR state too', () => {
  Object.assign(getState(), { snap })
  const git = snap.tasks.find((t) => t.pr?.checks === 'running' && t.repo === 'branch' && tstate(t) !== 'done')!
  const folder = snap.tasks.find((t) => t.repo === 'folder' && tstate(t) !== 'done')!
  // research in a folder with no Git at all (the demo's NOTES-4): no branch, no strip, its row and page as any other
  const noGit = snap.tasks.find((t) => t.id === 'NOTES-4')!
  expect(noGit.repo).toBeUndefined()
  expect(html(<GitStrip t={noGit} />)).toBe('')
  expect(git && folder).toBeTruthy()
  lose()
  for (const t of [git, folder, noGit]) {
    const row = html(<TaskRow snap={snap} t={t} tag={false} />)
    expect(row).toContain('Last known · ')
    expect(row).not.toMatch(/\d+ min left|about \d+ min/)
    expect(html(<StatusIcon t={t} />)).toContain('aria-label="Last known: ')
  }
  const strip = html(<GitStrip t={git} />)
  expect(strip).toContain('Last known · checks running')
  expect(html(<HeadPr t={git} />)).toContain('aria-label="Last known: pull request')
  expect(html(<GitStrip t={folder} />)).toContain('Works in the folder itself')
  setUI({ offline: null })
  expect(html(<GitStrip t={git} />)).not.toContain('Last known')
})

test('a merge seen going: Last known · Merging, nothing turning, not busy', () => {
  Object.assign(getState(), { snap })
  const t = { ...snap.tasks.find((x) => tstate(x) === 'ready' && x.repo === 'branch')!, status: 'merging' } as Task
  expect(html(<ReviewCard t={t} ctx="thread" />)).toContain('Merging…')
  lose()
  const past = html(<ReviewCard t={t} ctx="thread" />)
  expect(past).toContain('Last known · Merging')
  expect(past).not.toContain('aria-busy')
  expect(past).not.toContain('Merging…')
})

test('a background command from before: said as Last known, no live region', () => {
  const c = { key: 'p:bg', cli: 'claude', messages: [], working: false, bgNote: '1 background command running' } as unknown as Chat
  expect(html(<BackgroundNote chat={c} />)).toContain('role="status"')
  lose()
  const past = html(<BackgroundNote chat={c} />)
  expect(past).toContain('Last known · 1 background command running')
  expect(past).not.toContain('role=')
  // a settings update it was going through, the same way
  const updating = { ...c, settingsUpdate: 'Restarting…' } as Chat
  const upd = html(<BackgroundNote chat={updating} />)
  expect(upd).toContain('Last known · Restarting…')
  expect(upd).not.toContain('role=')
  setUI({ offline: null })
  expect(html(<BackgroundNote chat={updating} />)).toContain('<p class="bgnote" role="status">Restarting…</p>')
})

test('a sign-in or a folder\'s trust from before: what it asks and what trusting allows, kept to read', () => {
  const trust: Question = { id: 'q-trust', title: 'Trust this folder?', kind: 'Question', to: 'p:x', choices: [{ label: 'Trust and start' }, { label: 'No' }], trust: { cli: 'Claude Code', folder: '~/dev/blog', waits: 'Claude Code waits for you before it starts.', allows: 'Trusting lets its project settings and hooks run.' } }
  const login: Question = { id: 'q-login', title: 'Sign in', kind: 'Question', to: 'p:x', choices: [], login: { cli: 'Codex', how: 'Run codex login in its terminal.' } }
  lose()
  const t = html(<QuestionCard q={trust} chat="p:x" past />)
  for (const words of ['~/dev/blog', 'waits for you before it starts', 'project settings and hooks run', 'Trust and start']) expect(t).toContain(words)
  expect(t).not.toContain('<button')
  const l = html(<QuestionCard q={login} chat="p:x" past />)
  expect(l).toContain('Codex: Run codex login in its terminal.')
  expect(l).not.toContain('<button')
})

test('a message sent from a chat still last known goes to the outbox as ever', () => {
  const key = 'p:mac-mini:shop'
  Object.assign(getState(), { snap, stale: { [key]: true } })
  lose()
  const before = getState().outbox.length
  send(key, key, 'still here?')
  const out = getState().outbox
  expect(out.length).toBe(before + 1)
  expect(out.at(-1)).toMatchObject({ chat: key, text: 'still here?' })
})

test('a line said before the live region is in the page is added once it is, so it is spoken', () => {
  say("Can't reach Shepherdr.")
  expect(regionLines()).toEqual([])
  const down = regionUp()
  expect(regionLines().map((l) => l.text)).toEqual(["Can't reach Shepherdr."])
  down()
})
