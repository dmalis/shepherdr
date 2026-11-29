// fork #596: while Shepherdr can't be reached, each status that shows reads as Last known, to the eye and to a screen
// reader, and stands still: no turning ring, no time left, no red count, no answer buttons; the words stay readable.
import { afterEach, expect, mock, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Chat, Question, Task } from '@shared/types.ts'
import { schedulesOf } from '@shared/view.ts'
import { chats as demoChats, snapshot } from '../demo/data.ts'

// the formatted words need a browser (DOMPurify): here they are drawn as they are (as working.test.tsx does)
const realMarkdown = await import('@plugins/chat/markdown.tsx')
mock.module('@plugins/chat/markdown.tsx', () => ({ ...realMarkdown, Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t }))
;(globalThis as { location?: unknown }).location ??= new URL('http://127.0.0.1/')
const { getState, setUI } = await import('./kernel.ts')
const { StatusIcon } = await import('@plugins/tasks/icon.tsx')
const { ChecksCard } = await import('@plugins/tasks/checks-card.tsx')
const { QuestionCard } = await import('@plugins/chat/cards.tsx')
const { Jobs } = await import('@plugins/chat/jobs.tsx')
const { WorkingSign } = await import('@plugins/chat/client.tsx')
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
  setUI({ offline: null })
  Object.assign(getState(), { snap: null, stale: {} })
  resetSaid()
})
const html = (n: React.ReactNode) => renderToStaticMarkup(<>{n}</>)

test('the top line: since the first failure, plain, no button', () => {
  expect(html(<OfflineLine />)).toBe('')
  lose()
  const line = html(<OfflineLine />)
  expect(line).toMatch(/^<div class="tline"><span>Can&#x27;t reach Shepherdr since [^<]*(2:02|14:02)[^<]*<\/span><\/div>$/)
  expect(line).not.toContain('<button')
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
  expect(past).toContain('<li>Ship it</li><li>Wait</li>')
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
  const x = schedulesOf(snap).find((s) => !s.once)!
  expect(html(<History id={x.id} name={x.name} close={() => {}} />)).toContain('<p>Earlier runs</p>')
  lose()
  expect(html(<History id={x.id} name={x.name} close={() => {}} />)).toContain('<p>Last known · earlier runs</p>')
  setUI({ offline: null })
  const gone = html(<History id="p:gone|Nightly" name="Nightly" close={() => {}} />)
  expect(gone).toContain('<h2>Nightly</h2>')
  expect(gone).toContain('This schedule is gone')
})

test('a line said before the live region is in the page is added once it is, so it is spoken', () => {
  say("Can't reach Shepherdr.")
  expect(regionLines()).toEqual([])
  const down = regionUp()
  expect(regionLines().map((l) => l.text)).toEqual(["Can't reach Shepherdr."])
  down()
})
