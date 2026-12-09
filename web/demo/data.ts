// A fictional day for the demo (bun web/demo/serve.ts): Sam, the machines mac-mini, vm, studio and pi, the spaces
// shop, blog, notes and garden-app. Nothing here is real; it fills the same shapes the service sends, so every screen can be
// looked at, and compared with the design, without a single agent running.
import { settingsDay } from './settings-day.ts'
import type { Automation, Catalog, Chat, Config, MachineLimits, Message, PersonAsk, Place, Question, SettingRow, Snapshot, StallWait, Task, InboxItem, FeedbackList, TriageBatchItem, TriageView, WaitsOn } from '../shared/types.ts'
import { demoFacts, outOfFileSlots } from './machine-facts.ts'
import { marksDay } from './marks.ts'
import * as CW from '../../core/checks-wait.js'
import { ON_HOLD_NEXT } from '../../core/tasks.js'
import { repoApplies } from '../shared/applies.ts'
import { plainSuggests } from '../../core/plain-suggests.js'
import { plainAskOf } from '../shared/plain-ask.ts'

const NOW = Date.now()
const facts = demoFacts(NOW)
const min = 60_000
const hour = 60 * min
const day = 24 * hour
const today = (h: number, m = 0) => new Date(new Date().setHours(h, m, 0, 0)).getTime()

const place = (id: string, name: string, machine: string, x: Partial<Place> = {}): Place => ({ id, name, machine, level: 0, status: 'idle', chat: id, ...x })
export const EV = 'p:mac-mini:~'
/** a space's folder: the whole path, and as it shows (its machine's home as ~) */
const at = (folder: string, where = folder.replace(/^\/(Users|home)\/[^/]+/, '~'), x: Partial<Place> = {}): Partial<Place> => ({ folder, where, ...x })
const P = { shop: 'p:mac-mini:shop', blog: 'p:mac-mini:blog', notes: 'p:mac-mini:notes', docs: 'p:mac-mini:docs', garden: 'p:vm:garden-app', vmShop: 'p:vm:shop', vmRoot: 'p:vm:root', oldSite: 'p:mac-mini:old-site', studioSite: 'p:studio:site', vmPortal: 'p:vm:customer-portal-and-billing-redesign' }

// where a task works (SHEP-325): its space's folder unless it says otherwise; notes and the home folder are no repos
const FOLDER: Record<string, [string, string]> = { [EV]: ['/Users/sam', '~'], [P.shop]: ['/Users/sam/dev/shop', 'shop'], [P.blog]: ['/Users/sam/dev/blog', 'blog'], [P.notes]: ['/Users/sam/notes', 'notes'], [P.garden]: ['/home/sam/dev/garden-app', 'garden-app'], [P.vmShop]: ['/home/sam/clients/acme/shop', 'shop'], [P.vmRoot]: ['/home/sam/clients/acme/shop', 'shop'] }
const work = (folder: string, name: string): Task['work'] => ({ name, folder, short: folder.replace(/^\/(Users|home)\/[^/]+/, '~'), repo: !['~', 'notes'].includes(name) })
const task = (id: string, name: string, pl: string, status: Task['status'], x: Partial<Task> = {}): Task => ({ id, name, place: pl, asked: pl, status, state: status, on: pl === P.garden || pl === P.vmShop || pl === P.vmRoot ? 'vm' : 'mac-mini', created: '', age: '', work: FOLDER[pl] && work(...FOLDER[pl]), ...(FOLDER[pl] ? { taskFolder: FOLDER[pl][0] } : {}), agent: { chat: `${id}/worker`, role: 'worker', cli: pl === P.garden ? 'codex' : 'claude', status: status === 'need' ? 'need' : 'work', running: true, age: '', note: '' }, ...x })

/** the Feedback page (friction loop #94, service/feedback.ts): problems in Shepherdr itself, a fictional few */
export const feedback: FeedbackList = {
  found: 3,
  off: false,
  rows: [
    { id: 'a1f0c2', line: "The reply bubble doesn't show which message it answers", fix: 'Show the first line of the message it answers above it', kind: 'confusing', section: 'found', state: 'told', space: 'mac-mini/shop', from: { task: 'Sticker book' }, count: 3, at: NOW - 2 * hour,
      // shaped and checked (slice 3): a closed issue fixed before, the same in Shepherdr's own repo, a newer version
      check: { matches: [
        { repo: 'example/shepherdr', number: 31, title: 'Reply bubble loses the message it answers', url: 'https://github.com/example/shepherdr/issues/31', state: 'closed', reason: 'completed' },
        { repo: 'example/upstream', number: 1188, title: 'Show which message a reply answers', url: 'https://github.com/example/upstream/issues/1188', state: 'open', makers: true },
      ], newest: '3.2.23', installed: '3.2.22' } },
    { id: 'b2e1d3', line: 'Needs you showed a task with nothing for you to do', section: 'found', state: 'found', space: 'mac-mini/~', from: { chat: true }, count: 1, at: NOW - 26 * hour,
      check: { matches: [{ repo: 'example/shepherdr', number: 27, title: 'Needs you lists finished tasks', url: 'https://github.com/example/shepherdr/issues/27', state: 'closed', reason: 'not_planned' }], failed: true } },
    { id: 'c3d2e4', line: 'Scheduled tasks start twice after the machine wakes up', fix: 'Skip a start the last hour already made', kind: 'bug', section: 'found', state: 'found', space: 'vm/garden-app', from: { agent: true }, count: 2, at: NOW - 3 * day, off: true },
    { id: 'd4c3f5', line: 'A mention resolved to eleven tasks', fix: 'Mention a task by its title and open that one', kind: 'bug', section: 'filed', state: 'filed', space: 'mac-mini/blog', from: { task: 'Fix typo on the About page' }, count: 1, at: NOW - 4 * day, url: 'https://github.com/example/shepherdr/issues/12',
      // followed on GitHub (slice 5): what the issue says now
      outcome: { state: 'open', at: NOW - 20 * min } },
    { id: 'd5c4f6', line: 'Search in the task list misses tasks on another machine', fix: 'Search every linked machine’s tasks', kind: 'bug', section: 'filed', state: 'told', space: 'mac-mini/blog', from: { chat: true }, count: 2, at: NOW - 5 * day, url: 'https://github.com/example/shepherdr/issues/19', following: { title: 'Task search covers linked machines', url: 'https://github.com/example/shepherdr/issues/19' },
      outcome: { state: 'closed', reason: 'completed', at: NOW - 20 * min } },
    { id: 'd6b5a7', line: 'Ready failed to push after a rebase', fix: 'Push with lease after every rebase', kind: 'bug', section: 'filed', state: 'filed', space: 'mac-mini/shop', from: { task: 'Faster deploys' }, count: 1, at: NOW - 6 * day, url: 'https://github.com/example/shepherdr/issues/23',
      outcome: { state: 'closed', reason: 'duplicate', at: NOW - 20 * min, canonical: { title: 'Ready can’t push a rebased branch', url: 'https://github.com/example/shepherdr/issues/8', state: 'closed', reason: 'completed' } } },
    { id: 'd7a6b8', line: 'The service skipped a tick after a long sleep', kind: 'bug', section: 'filed', state: 'filed', space: 'vm/garden-app', from: { agent: true }, count: 1, at: NOW - 8 * day, url: 'https://github.com/example/shepherdr/issues/26',
      outcome: { state: 'closed', reason: 'not_planned', at: NOW - 3 * hour, failed: true } },
    { id: 'e5b4a6', line: 'The terminal pane scrolls to the top when a task finishes', section: 'later', state: 'found', space: 'mac-mini/shop', from: { person: true }, count: 1, at: NOW - 5 * hour, until: NOW + 20 * hour },
    { id: 'f6a5b7', line: 'Settings › Agents takes two taps to open on a phone', section: 'later', state: 'found', space: 'mac-mini/notes', from: { chat: true }, count: 1, at: NOW - 2 * day, until: null },
    { id: 'a7f6c8', line: 'The window asks which space twice when a task starts', section: 'declined', state: 'declined', space: 'mac-mini/docs', from: { task: 'Website copy' }, count: 4, at: NOW - 6 * day },
  ],
}

/** `?case=post` (friction loop slice 4, #94): a draft for File it…, and each step of a post after the person's yes */
const DRAFT_BODY = "## Goal\n\nSee which message a reply answers, at a glance.\n\n## What happened\n\nA reply in the chat shows only its own words: the message it answers isn't quoted above it.\n\n## Expected\n\nThe first line of the answered message above the reply, as Slack and iMessage show it.\n\n## Suggested fix\n\nShow the first line of the message it answers above it.\n\n## Environment\n\n- Shepherdr 3.2.22 (web)\n- Agent: claude"
const draftOf = (rev: number, title: string, target: NonNullable<FeedbackList['rows'][number]['draft']>['target'] = { repo: 'example/shepherdr', action: 'create' }) => ({ rev, title, body: DRAFT_BODY, target })
export const feedbackPost: FeedbackList = {
  ...feedback,
  note: 'Posting it also starts a fix here, in our own Shepherdr.',
  rows: [
    { ...feedback.rows[0], draft: draftOf(2, 'Reply bubble hides the message it answers') },
    ...feedback.rows.slice(1, 3),
    { id: 'g8e7d9', line: 'Dictation stops after the first sentence on a phone', fix: 'Keep listening until the person taps Stop', kind: 'bug', section: 'filed', state: 'told', space: 'mac-mini/notes', from: { chat: true }, count: 1, at: NOW - 3 * min,
      draft: draftOf(1, 'Dictation stops after the first sentence on a phone'), approved: 1, post: { state: 'waiting', rev: 1 } },
    { id: 'h9f8e0', line: 'A task row forgets its space after a restart', kind: 'bug', section: 'filed', state: 'told', space: 'vm/garden-app', from: { agent: true }, count: 1, at: NOW - 40 * min,
      draft: draftOf(1, 'Task row forgets its space after a restart'), approved: 1, post: { state: 'refused', rev: 1, why: 'gh is not signed in: run gh auth login' } },
    { id: 'i0a9f1', line: 'The Tasks panel loses its filter on reload', kind: 'bug', section: 'filed', state: 'told', space: 'mac-mini/shop', from: { task: 'Sticker book' }, count: 2, at: NOW - 2 * hour,
      draft: draftOf(3, 'Tasks panel loses its filter on reload'), approved: 3, post: { state: 'unsure', rev: 3 } },
    ...feedback.rows.slice(3),
  ],
}

/** `?case=gate` (#235): the filing gate's verdicts on rows under Found: being fixed now by a task, already open (its
 *  report went on that issue), fixed before, maybe the same as one (held for one judgement), and new */
const gh = (n: number, title: string) => ({ number: n, title, url: `https://github.com/example/shepherdr/issues/${n}` })
export const feedbackGate: FeedbackList = {
  ...feedback,
  found: 5,
  rows: [
    { id: 'm1a2b3', line: 'ready refuses a commit that was just reviewed', fix: 'Count the round recorded on HEAD', kind: 'bug', section: 'found', state: 'found', space: 'mac-mini/shop', from: { task: 'Sticker book' }, count: 4, at: NOW - 12 * min,
      draft: draftOf(1, 'ready refuses a commit that was just reviewed'),
      gate: { go: 'attach', why: 'the task lists #388', task: { title: 'Reviewed HEAD counts for ready' }, issue: gh(388, 'ready refuses a reviewed HEAD') } },
    { id: 'm2b3c4', line: 'git fetch fails in a task terminal: host key not known', kind: 'bug', section: 'found', state: 'found', space: 'vm/garden-app', from: { agent: true }, count: 2, at: NOW - 50 * min,
      gate: { go: 'comment', why: '5 telling words of its title', issue: gh(337, 'git fetch fails in task worktree: host key verification failed') } },
    { id: 'm3c4d5', line: 'Proof publishing hangs without an artifact', kind: 'bug', section: 'found', state: 'found', space: 'mac-mini/blog', from: { task: 'Fix typo on the About page' }, count: 1, at: NOW - 2 * hour,
      draft: draftOf(1, 'Proof publishing hangs without an artifact'),
      gate: { go: 'held', why: 'fixed before, and every report is older (4 telling words of its title)', issue: gh(393, 'Proof publication hangs without returning an artifact') } },
    { id: 'm4d5e6', line: 'wait-for on a reviewer returned before it answered', kind: 'bug', section: 'found', state: 'found', space: 'mac-mini/shop', from: { task: 'Sticker book' }, count: 1, at: NOW - 3 * hour,
      draft: draftOf(1, 'wait-for on a reviewer returned before it answered'),
      gate: { go: 'maybe', why: 'maybe a duplicate of #257 (3 telling words of its title)', issue: gh(257, 'wait-for returned at turn 0 while the reviewer was still working') } },
    ...feedback.rows.slice(0, 1),
    // #370: rows tied to the work that fixes them, under Filed: a task on it with its issue, an issue not read yet, and done
    { id: 't1a2b3', line: 'Screenshots in a proof page open blank on a phone', fix: 'Serve proof images with their own type', kind: 'bug', section: 'filed', state: 'found', space: 'mac-mini/shop', from: { task: 'Sticker book' }, count: 2, at: NOW - 25 * min,
      tie: { state: 'fixing', task: { title: 'Proof images open on a phone' }, issue: { number: 402, url: 'https://github.com/example/shepherdr/issues/402', title: 'Proof screenshots are blank on phones', open: true } } },
    { id: 't2b3c4', line: 'The rate limit notice names no time to wait', kind: 'confusing', section: 'filed', state: 'found', space: 'vm/garden-app', from: { agent: true }, count: 1, at: NOW - 90 * min,
      tie: { state: 'open', issue: { number: 410, url: 'https://github.com/example/shepherdr/issues/410' } } },
    { id: 't3c4d5', line: 'The install step asks twice for the same yes', fix: 'Keep the first yes for the whole install', kind: 'workaround', section: 'filed', state: 'found', space: 'mac-mini/blog', from: { chat: true }, count: 3, at: NOW - 5 * hour,
      tie: { state: 'done', task: { title: 'One yes per install', done: true } } },
  ],
}

/** `?case=ship` (friction loop slice 6, #94): a fix on this machine with what to try, one in a newer release, one this
 *  machine's build can't tell, one the person said works today, one folded under Fixed, and one that came back */
const COMMENT_BODY = 'This still happens here with the fix installed.\n\n## Environment\n\n- Shepherdr: 3.2.23 (build 4f1c2a9e7b30)\n- Machine: macOS 15.1 (arm64)'
export const feedbackShip: FeedbackList = {
  ...feedback,
  found: 4,
  rows: [
    { id: 'j1b0a2', line: 'The task list jumps to the top when a task finishes', fix: 'Keep the scroll position when a row changes', kind: 'bug', section: 'found', state: 'found', space: 'mac-mini/shop', from: { task: 'Sticker book' }, count: 2, at: NOW - 12 * min,
      back: { why: 'broken', issue: 'https://github.com/example/shepherdr/issues/34' }, tried: { result: 'broken', at: NOW - 12 * min },
      draft: { rev: 1, title: 'The task list jumps to the top when a task finishes', body: COMMENT_BODY, target: { repo: 'example/shepherdr', action: 'comment', issue: 34 } } },
    ...feedback.rows.slice(0, 2),
    { ...feedback.rows[4], url: 'https://github.com/example/shepherdr/issues/19', following: undefined,
      ship: { release: '3.2.23', here: true, tryIt: 'Search for a task on the VM from the Mac mini: it shows in the results' } },
    { id: 'k2c1b3', line: 'Dictation stops after the first sentence on a phone', fix: 'Keep listening until the person taps Stop', kind: 'bug', section: 'filed', state: 'filed', space: 'mac-mini/notes', from: { chat: true }, count: 1, at: NOW - 2 * day, url: 'https://github.com/example/shepherdr/issues/29',
      outcome: { state: 'closed', reason: 'completed', at: NOW - 20 * min }, ship: { release: '3.2.24', update: true } },
    { id: 'l3d2c4', line: 'A pasted image loses its name in the chat', kind: 'bug', section: 'filed', state: 'filed', space: 'vm/garden-app', from: { agent: true }, count: 1, at: NOW - 3 * day, url: 'https://github.com/example/shepherdr/issues/31',
      outcome: { state: 'closed', reason: 'completed', at: NOW - 20 * min }, ship: { unknown: true } },
    { id: 'm4e3d5', line: 'Settings › Agents forgets the model after a restart', fix: 'Keep the chosen model in the settings file', kind: 'bug', section: 'filed', state: 'filed', space: 'mac-mini/blog', from: { chat: true }, count: 1, at: NOW - 4 * day, url: 'https://github.com/example/shepherdr/issues/21',
      outcome: { state: 'closed', reason: 'completed', at: NOW - 20 * min }, ship: { release: '3.2.23', here: true }, tried: { result: 'works', at: NOW - 2 * hour } },
    ...feedback.rows.slice(3, 4),
    ...feedback.rows.slice(5),
    { id: 'n5f4e6', line: 'The Tasks panel loses its filter on reload', fix: 'Keep the filter in the page’s saved state', kind: 'bug', section: 'fixed', state: 'filed', space: 'mac-mini/shop', from: { task: 'Faster deploys' }, count: 2, at: NOW - 9 * day, url: 'https://github.com/example/shepherdr/issues/15',
      outcome: { state: 'closed', reason: 'completed', at: NOW - 20 * min }, ship: { release: '3.2.22', here: true }, tried: { result: 'works', at: NOW - 3 * day } },
  ],
}

/** `?case=machines` (friction loop slice 8, #94): every linked machine's problems too, each with its machine. studio's
 *  are read now (one id is also kept here: two problems), pi is out of reach (its rows as of its last read, nothing to
 *  act with), vm has an older Shepherdr (its record read as it is), and laptop has no Shepherdr at all */
export const feedbackMachines: FeedbackList = {
  ...feedback,
  found: 6,
  machines: [{ name: 'laptop', state: 'none', at: NOW - 2 * min }, { name: 'pi', state: 'stale', at: NOW - 50 * min }, { name: 'vm', state: 'old', at: NOW - 2 * min }],
  rows: [
    { id: 'a1f0c2', machine: 'studio', line: "The reply bubble doesn't show which message it answers", section: 'found', state: 'found', space: 'studio/site', from: { task: 'Site footer' }, count: 1, at: NOW - 40 * min },
    { id: 'j1b0a2', machine: 'pi', readOnly: 'stale', line: 'A schedule run shows no news when the machine was asleep', fix: 'Say the run was missed, with its time', kind: 'miss', section: 'found', state: 'found', space: 'pi/home', from: { agent: true }, count: 1, at: NOW - 70 * min },
    feedback.rows[0],
    { id: 'k2c1b3', machine: 'vm', readOnly: 'old', line: 'Approving a merge on the phone needs two taps', section: 'found', state: 'told', space: 'vm/shop', from: { chat: true }, count: 2, at: NOW - 20 * hour },
    ...feedback.rows.slice(1),
  ],
}

/** the bell's list (fork #37, service/inbox.ts): a fictional week of alerts */
const alertIn = (id: string, ago: number, title: string, body: string, topic: string, place: string, x: Partial<InboxItem> = {}): InboxItem => ({ id, at: NOW - ago, title, body, topic, tag: x.task ?? id, place, url: `./?${new URLSearchParams({ place, ...(x.task ? { task: x.task } : {}) })}`, ...x })
export const inbox: InboxItem[] = [
  alertIn('need:vm:GARDEN-4/worker:p1', 5 * min, 'Task · Photo upload · Needs you', 'Wants to run a command: npm install sharp', 'needs', P.garden, { task: 'vm:GARDEN-4', waits: true }),
  alertIn('alert:a7', 40 * min, 'Task · Bigger checkout button · Approval code', 'The payment sandbox sent a code to your phone: enter it in the browser', 'needs', P.shop, { task: 'SHOP-17' }),
  alertIn('alert:a9', 50 * min, 'Schedule run · Double-check the warehouse in… · Needs review', 'Three counts differ from last week: a person should look.', 'needs', P.notes),
  alertIn('ready:BLOG-10', hour, 'Task · Fix typo on the About page · Ready for review', 'Fixed the typo and two more I found on the same page.', 'ready', P.blog, { task: 'BLOG-10', waits: true }),
  alertIn('need:SHOP-14/worker:q2', 2 * hour, 'Task · Switch payment provider · Needs you', 'Which provider, Stripe or Adyen?', 'needs', P.shop, { task: 'SHOP-14', waits: true, read: true }),
  alertIn('need:p:mac-mini:shop:q9', 3 * hour, '#shop Assistant · Needs you', 'Start the three tasks for the spring sale?', 'needs', P.shop, { waits: true, closed: NOW - 2.5 * hour, read: true }),
  alertIn('ready:NOTES-4', 3 * hour + 10 * min, 'Task · Compare supplier quotes · Ready for review', 'Brightpack is cheapest at your volume. Norbox ships fastest.', 'ready', P.notes, { task: 'NOTES-4', waits: true, read: true }),
  alertIn('done:SHOP-11', 26 * hour, 'Task · Sale banner · Done and merged', 'The banner shows on every page until Sunday.', 'done', P.shop, { task: 'SHOP-11', read: true }),
  alertIn('need:vm:GARDEN-3/worker:q4', 27 * hour, 'Task · Watering schedule · Needs you', 'Keep the old reminders, or start fresh?', 'needs', P.garden, { task: 'vm:GARDEN-3', waits: true, closed: NOW - 26 * hour, read: true }),
  alertIn('msg:p:mac-mini:blog:9', 3 * 24 * hour, '#blog Assistant · New message', 'The draft for Thursday is in the drafts folder.', 'assistant', P.blog, { read: true }),
]
// SHOP-21's checks (dmalis/shepherdr#42): lint passed in 2 min, the full check runs 6 min of its usual 14
const SHOP21_RUNS = [
  { name: 'lint', state: 'passed', at: NOW - 9 * min, end: NOW - 7 * min, typical: 2 * min },
  { name: 'check', state: 'running', at: NOW - 6 * min, end: 0, typical: 14 * min },
] as const
// its hand-in as its agent wrote it, after a compacted conversation lost the <hc suggest> form: the service reads the
// plain list into suggestions (core/plain-suggests.js), and the task's pane shows none, as nothing waits on the person
export const SHOP21_HANDIN = 'Thumbnails are in. The product list loads its pictures as small thumbnails first and swaps in the full image once it scrolls into view.\n\nThe page shows in 0.9 s on a phone, down from 1.8 s. Tests and the visual check pass here; the pull request merges by itself once GitHub\'s checks pass.\n\nLater, if you want: the same for the search results page.\n\nSuggested replies:\n- "Good, let it merge when green"\n- "Do the search page next"'

export const tasks: Task[] = [
  // SHEP-348's six states on the repo line: own branch, no PR (SHOP-19); PR checks passed (SHOP-12), failed (SHOP-15),
  // running (GARDEN-3); merged (SHOP-11); in the folder itself (BLOG-10); research, no repo (NOTES-4)
  task('SHOP-12', 'Faster product search', P.shop, 'ready', { needsAt: NOW - 8 * hour, repo: 'branch', worktree: true, branch: 'task/faster-product-search', base: 'main', pr: { number: 212, url: 'https://github.com/example/shop/pull/212', checks: 'passed' }, summary: 'Results show in about 80 ms, down from 400.', proof: 'a-shop12', waitsWhy: 'Waits for you to merge it: in this repo, tasks merge only when you say so.' }),
  task('BLOG-10', 'Fix typo on the About page', P.blog, 'ready', { needsAt: NOW - hour, repo: 'folder', summary: 'Fixed the typo and two more I found on the same page.', unproven: ['Not reviewed: review was off', 'No proof: none was asked for', 'Check not run: no GitHub checks, as it has no pull request'], details: '- "Recieve" is now "Receive" in the About page heading\n- Also fixed "seperate" and "occured" further down\n- Checked: the site builds and the page reads right', waitsWhy: 'Waits for you to mark it as done: it worked in the folder itself, not on a branch of its own.' }),
  task('NOTES-4', 'Compare supplier quotes', P.notes, 'ready', { needsAt: NOW - 3 * hour, summary: 'Brightpack is cheapest at your volume. Norbox ships fastest. The comparison: https://claude.ai/code/artifact/5b2f1c7e-9a04-4d6b-8e3f-71c0a2d94e58', proof: 'a-quotes', waitsWhy: 'Waits for you to mark it as done: it worked in the folder itself, not on a branch of its own.' }),
  // dmalis/shepherdr#29: a check that changed nothing waits when Merge is When I mark it as done (vm's shop), and closes
  // by itself, what it found kept in its chat line, when Merge needs no one (blog)
  task('vm:ACME-9', 'Look into the slow search page', P.vmShop, 'ready', { needsAt: NOW - 12 * min, repo: 'branch', worktree: true, branch: 'task/look-into-the-slow-search-page', base: 'main', nothingToMerge: true, leftFiles: ['notes/search-timings.md'], summary: 'The search is slow only without the price index; timings written down, no fix yet.', waitsWhy: "Waits for you to close it: closing deletes the new files it left and didn't commit (notes/search-timings.md)." }),
  task('vm:ACME-8', 'Check the coupon rounding bug', P.vmShop, 'ready', { needsAt: NOW - 25 * min, repo: 'branch', worktree: true, branch: 'task/check-the-coupon-rounding-bug', base: 'main', nothingToMerge: true, summary: 'Already fixed in the last release: coupons round to the cent. Nothing to change.', waitsWhy: 'Waits for you to close it: it has nothing to merge, and in this repo tasks finish only when you say so.' }),
  task('SHOP-14', 'Switch payment provider', P.shop, 'need', { needsAt: NOW - 2 * hour, blocked: 'question', repo: 'branch', report: { msg: 'Which provider, Stripe or Adyen?', progress: 35, paused: true } }),
  task('vm:GARDEN-4', 'Photo upload', P.garden, 'need', { agent: { chat: 'vm:GARDEN-4/worker', role: 'worker', cli: 'claude', status: 'need', running: true, age: '', note: '' }, needsAt: NOW - 5 * min, blocked: 'permission', repo: 'branch', report: { msg: 'Wants to run a command', progress: 80, paused: true } }),
  task('SHOP-17', "Download last month's invoices", P.shop, 'need', { needsAt: NOW - 4 * min, blocked: 'auth', report: { msg: 'Needs your hands: enter the sign-in code', progress: 20, paused: true } }),
  // dmalis/shepherdr#42: said ready, merges on its own, its pull request's checks still run: what it waits for, a still
  // dot, a checks card in its pane (never "Merging")
  task('SHOP-21', 'Thumbnails on the product list', P.shop, 'work', { started: NOW - 50 * min, repo: 'branch', worktree: true, branch: 'task/thumbnails-on-the-product-list', base: 'main', pr: { number: 216, url: 'https://github.com/example/shop/pull/216', checks: 'running' }, summary: 'Product list pictures load as small thumbnails first, so the page shows in half the time.', report: { msg: 'Waiting for GitHub’s checks', progress: 100 }, checksWait: CW.waitWords({ runs: SHOP21_RUNS, more: false, auto: true }) as Task['checksWait'],
    // dmalis/shepherdr#602: seven review rounds of its own, Merge right away of its own, held for its proof; started on
    // Opus before shop moved its Tasks agent to extra-high effort
    settings: { repo: '/Users/sam/dev/shop', set: { review_rounds: 7, merge: 'auto' }, brief: { on: true, by: 'task', rounds: 7, roundsBy: 'task', finalCheck: true, finalCheckBy: 'repo' },
      reviewerKept: { agent: 'codex', model: 'gpt-5' }, launched: { agent: 'claude', model: 'opus', effort: 'high' }, launchedAt: NOW - 50 * min, mode: 'worktree', base: 'main', holds: { proof: true },
      // dmalis/shepherdr#643: started with a vision file of its own, while shop gives new tasks the default
      visionKept: { path: 'docs/checkout-vision.md', by: 'task', state: 'used' } } }),
  // dmalis/shepherdr#132 slice 11: a check failed and went back to its agent to fix: its own amber mark, never
  // Needs you's red, as nothing waits on the person
  task('SHOP-25', 'Search suggestions as you type', P.shop, 'work', { started: NOW - 40 * min, repo: 'branch', worktree: true, branch: 'task/search-suggestions', base: 'main', pr: { number: 218, url: 'https://github.com/example/shop/pull/218', checks: 'failed' }, report: { msg: 'Fixing the failed check', progress: 90 }, queueUnsure: true, checksWait: CW.waitWords({ runs: [{ name: 'lint', state: 'passed', at: NOW - 12 * min, end: NOW - 10 * min, typical: 2 * min }, { name: 'check', state: 'failed', at: NOW - 9 * min, end: NOW - 3 * min, typical: 14 * min }], more: false, auto: true, back: true }) as Task['checksWait'] }),
  task('SHOP-15', 'Bigger checkout button on phones', P.shop, 'work', { started: NOW - 10 * min, vision: { path: 'VISION.md', at: NOW - 10 * min }, repo: 'branch', worktree: true, branch: 'task/bigger-checkout-button', base: 'main', pr: { number: 214, url: 'https://github.com/example/shop/pull/214', checks: 'failed' }, report: { msg: 'Changing the button', progress: 50, eta: 13 }, blocked: 'prompt' }),
  // asked in Everything, works in shop: #shop's Tasks holds it too (SHEP-325)
  // dmalis/shepherdr#119: two urgent tasks, first in Working with their mark (the other is on vm, lower in the list)
  task('EV-14', 'Fix the cart badge count', EV, 'work', { started: NOW - 6 * min, urgent: true, repo: 'branch', work: work(...FOLDER[P.shop]), also: [P.shop], report: { msg: 'Reading the cart code', progress: 20 } }),
  // dmalis/shepherdr#131: #shop's Assistant started it in another repo: its row says "team-handbook · from #shop", so
  // "#shop only" listing it reads right
  task('SHOP-22', 'Share the review checklist', P.shop, 'work', { started: NOW - 3 * min, repo: 'branch', work: work('/Users/sam/dev/team-handbook', 'team-handbook'), taskFolder: '/Users/sam/dev/team-handbook', report: { msg: 'Writing the checklist page', progress: 30 } }),
  // a repo no space works in: its tag still shows its tasks (SHEP-325)
  task('EV-13', 'New level select', EV, 'need', { needsAt: NOW - 20 * min, repo: 'branch', work: work('/Users/sam/dev/tor-gameboy', 'tor-gameboy'), report: { msg: 'Should locked levels show?' } }),
  // dmalis/shepherdr#601: its Reviewer (Codex, from Everywhere) couldn't apply when its brief was written: Codex is
  // signed out on this machine, so Claude Code reviews, said on its page and in What applies here
  task('SHOP-16', 'Dependency check', P.shop, 'work', { started: NOW - 10 * min, schedule: 'Dependency check', report: { msg: 'Updating 3 packages', progress: 85, eta: 2 },
    reviewerNotice: "Reviewer: asked for Codex, runs on Claude Code instead, because Codex isn't signed in here.",
    settings: { repo: '/Users/sam/dev/shop', mode: 'worktree', base: 'main', brief: { on: true, by: 'repo', rounds: 2, roundsBy: 'repo' }, reviewerKept: { agent: 'claude', model: 'opus', effort: 'high' } } }),
  task('vm:ACME-7', 'Shipping rates by region', P.vmRoot, 'todo', { agent: undefined }),
  // Needs you 1/6 (red counts and taps): docs has one question (a tap on its count opens the card), site has two things
  // (a tap lists them), and / on vm has a task whose checks failed plus a message you haven't read (no red there)
  task('DOCS-3', 'Rewrite the setup guide', P.docs, 'need', { needsAt: NOW - 4 * min, blocked: 'question', repo: 'branch', report: { msg: 'Which install command should the guide show first?', progress: 40, paused: true } }),
  // Needs you 2/6 (dmalis/shepherdr#108): a Codex permission on vm whose chat nobody has opened still shows here and
  // in vm's shop count
  task('vm:ACME-10', 'Print the shipping labels', P.vmShop, 'need', { needsAt: NOW - 2 * min, blocked: 'permission', repo: 'branch', agent: { chat: 'vm:ACME-10/worker', role: 'worker', cli: 'codex', status: 'need', running: true, age: '', note: '' }, report: { msg: 'Wants to run a command', progress: 60, paused: true } }),
  task('studio:SITE-5', 'Contact form spam filter', P.studioSite, 'need', { on: 'studio', needsAt: NOW - 7 * min, blocked: 'permission', repo: 'branch', work: work('/Users/sam/dev/site', 'site'), report: { msg: 'Wants to run a command', progress: 70, paused: true } }),
  task('studio:SITE-6', 'Shorter cookie banner', P.studioSite, 'ready', { on: 'studio', needsAt: NOW - 50 * min, work: work('/Users/sam/dev/site', 'site'), summary: 'One short line, with Accept and Refuse side by side.', waitsWhy: 'Waits for you to mark it as done: it worked in the folder itself, not on a branch of its own.' }),
  task('vm:ROOT-3', 'Order export as CSV', P.vmRoot, 'work', { started: NOW - 25 * min, urgent: true, repo: 'branch', worktree: true, branch: 'task/order-export', base: 'main', pr: { number: 58, url: 'https://github.com/example/shop/pull/58', checks: 'failed' }, report: { msg: 'Fixing the test that failed', progress: 60, eta: 12 } }),
  task('vm:GARDEN-3', 'Watering reminders', P.garden, 'work', { started: NOW - 30 * min, repo: 'branch', worktree: true, branch: 'task/watering-reminders', base: 'main', pr: { number: 31, url: 'https://github.com/example/garden-app/pull/31', checks: 'running' }, report: { msg: 'Writing tests', progress: 25, eta: 110 } }),
  // SHEP-321: a task just started (no % yet: the turning ring) and one stopped by an error part way
  task('SHOP-18', 'Product page copy', P.shop, 'work', { started: NOW - 2 * min, report: { msg: 'Reading the product pages' },
    // dmalis/shepherdr#741: a reviewer refused on its first review: its card in the task's pane, while it works
    reviewerHeld: [{ who: 'Codex', why: 'it ended in an error, which can be its provider refusing it', agent: 'codex' },
      // dmalis/shepherdr#775: an empty end says how it ended, never "no findings"; each has the person's Try again
      { who: 'Claude Code', why: 'it ended with no words', agent: 'claude', exit: 'ran 4 s; Herdr says its terminal had ended (exit code 0); its last words: “Claude Code / Error: 429 rate limited”' }] }),
  // #1441: its agent stopped at Claude Code's folder-trust screen
  task('BLOG-12', 'Add an RSS feed', P.blog, 'need', { needsAt: NOW - 3 * min, report: { msg: 'A reviewer asks to trust this folder', paused: true } }),
  task('BLOG-11', 'Newsletter signup form', P.blog, 'need', { needsAt: NOW - 12 * min, stopped: { by: 'error', why: 'its session ended' }, report: { msg: 'Adding the form', progress: 45, paused: true } }),
  // fork Needs you 5/6: one the person stopped: Paused, no one's, a group of its own; its base moved meanwhile (dmalis/shepherdr#756)
  task('BLOG-15', 'Tag pages', P.blog, 'need', { needsAt: NOW - 30 * min, stopped: { by: 'you', at: NOW - 30 * min, kept: ['its base moved'] }, report: { msg: 'Listing the tags', progress: 30, paused: true } }),
  task('SHOP-19', 'Product page reviews', P.shop, 'work', { started: NOW - min, repo: 'branch', worktree: true, branch: 'task/product-page-reviews', base: 'main' }),
  task('BLOG-9', 'Dark mode for code blocks', P.blog, 'queued', { afterTitle: 'Fix typo on the About page', desc: 'Adds a dark theme to the code blocks on the blog', agent: undefined }),
  // dmalis/shepherdr#706: queued after one archived before it started: its row says it can't start, and why
  task('BLOG-16', 'Search suggestions', P.blog, 'queued', { afterTitle: 'Search page', desc: 'Suggests posts as you type in search', agent: undefined,
    queueHeld: 'Can’t start: “Search page” is archived' }),
  // ...and one held up past 20 minutes: in Needs you, still saying why; tapping it opens its Start dialog
  task('BLOG-17', 'Search result snippets', P.blog, 'need', { afterTitle: 'Search page', desc: 'Shows a snippet under each search result', agent: undefined,
    needsAt: NOW - 26 * min, queueHeld: 'Can’t start: “Search page” is archived' }),
  task('SHOP-13', 'Gift cards at checkout', P.shop, 'todo', { desc: 'Lets shoppers pay with a gift card at checkout', agent: undefined }),
  // "One wait, one since": added to wait for a task that is done since: its Start dialog says it can start now
  task('NOTES-5', "Sort last year's notes", P.notes, 'todo', { desc: "Sorts last year's notes into folders by topic", agent: undefined, afterDone: true }),
  task('SHOP-10', 'Look for stuck work', P.shop, 'done', { doneAt: NOW - 18 * min, quiet: 'nothing', schedule: 'Look for stuck work' }),
  task('SHOP-9', 'Look for stuck work', P.shop, 'done', { doneAt: NOW - 48 * min, quiet: 'nothing', schedule: 'Look for stuck work' }),
  task('EV-21', 'Install merged', EV, 'done', { doneAt: NOW - 30 * min, quiet: 'told', doneNote: 'told you in Everything', schedule: 'Install merged' }),
  task('EV-20', 'Install merged', EV, 'done', { doneAt: NOW - 3 * hour, quiet: 'told', doneNote: 'told you in Everything', schedule: 'Install merged' }),
  task('EV-12', 'Morning brief', EV, 'done', { doneAt: NOW - 4 * hour, quiet: 'told', doneNote: 'told you in Everything', schedule: 'Morning brief' }),
  task('BLOG-6', 'Broken link check', P.blog, 'done', { doneAt: NOW - 9 * hour, merged: true, doneNote: '1 link fixed', schedule: 'Broken link check' }),
  task('BLOG-13', 'Check the broken RSS link', P.blog, 'done', { doneAt: NOW - 40 * min, needsAtWas: NOW - 40 * min, repo: 'branch', worktree: true, branch: 'task/check-the-broken-rss-link', base: 'main', nothingToMerge: true, closedAlone: true, summary: 'The link works again: the host fixed it. Nothing to change.' }),
  // dmalis/shepherdr#48: merged, then one more commit on its branch: Done, offered as a follow-up; one whose later
  // commit main already has: Already on main, nothing offered; one Working whose agent sits idle: a still dot
  task('SHOP-20', 'Reactions on reviews', P.shop, 'done', { doneAt: NOW - 25 * min, needsAtWas: NOW - 50 * min, merged: true, repo: 'branch', worktree: true, branch: 'task/reactions-on-reviews', base: 'main', pr: { number: 216, url: 'https://github.com/example/shop/pull/216' }, afterMerge: { count: 1, commits: ['Keep the reaction bar on one line on phones'], onMain: false } }),
  task('BLOG-14', 'Tag pages', P.blog, 'done', { doneAt: NOW - 3 * hour, merged: true, repo: 'branch', worktree: true, branch: 'task/tag-pages', base: 'main', pr: { number: 58, url: 'https://github.com/example/blog/pull/58' }, afterMerge: { count: 1, commits: ['Sort tags by name'], onMain: true } }),
  task('SHOP-24', 'Order confirmation email', P.shop, 'work', { started: NOW - 40 * min, agentIdle: true, repo: 'branch', worktree: true, branch: 'task/order-confirmation-email', base: 'main' }),
  task('SHOP-11', 'Fix cart rounding', P.shop, 'done', { doneAt: NOW - 7 * day, merged: true, repo: 'branch', worktree: true, branch: 'task/fix-cart-rounding', base: 'main', pr: { number: 205, url: 'https://github.com/example/shop/pull/205' } }),
  task('BLOG-8', 'New post template', P.blog, 'done', { doneAt: NOW - 7 * day, merged: true }),
  task('BLOG-7', 'Faster image loading', P.blog, 'done', { doneAt: NOW - 7 * day, merged: true }),
  // #1560: an archived task, found in the search box once something is typed
  task('BLOG-5', 'Old comment widget', P.blog, 'done', { doneAt: NOW - 30 * day, archived: NOW - 20 * day }),
  // dmalis/shepherdr#706: archived while queued: it says it waits until it's back, never "Done"
  task('BLOG-14', 'Search page', P.blog, 'queued', { archived: NOW - 2 * day, afterTitle: 'Fix typo on the About page', agent: undefined,
    queueHeld: 'Archived: it won’t start until it’s back' }),
  // SHEP-331: more machines, spaces and states for the Tasks filter: a stopped one, a scheduled one, two on vm's shop and root
  task('vm:ACME-3', 'Sync stock from the warehouse', P.vmShop, 'need', { on: 'vm', stopped: { by: 'error', why: 'Its agent is no longer running.' }, needsAt: NOW - 25 * min, repo: 'branch' }),
  task('vm:ACME-4', 'Nightly price export', P.vmShop, 'scheduled', { on: 'vm', desc: 'Exports prices for the shop feed at 02:00', agent: undefined }),
  task('vm:ROOT-2', 'Rotate server logs', P.vmRoot, 'work', { on: 'vm', started: NOW - 6 * min, report: { msg: 'Compressing last week', progress: 30 } }),
  // SHEP-354: a long-named space, more repos (the filter's Repo search shows past eight) and a task whose space was
  // removed (the service gives it no space: the filter must not list a blank one)
  task('vm:PORTAL-2', 'Invoice PDF layout', P.vmPortal, 'work', { on: 'vm', started: NOW - 15 * min, repo: 'branch', work: work('/home/sam/clients/northwind/portal', 'portal'), report: { msg: 'Laying out the line items', progress: 50 } }),
  task('vm:PORTAL-1', 'Billing page tests', P.vmPortal, 'todo', { on: 'vm', agent: undefined, work: work('/home/sam/dev/payments-service', 'payments-service') }),
  task('vm:PORTAL-3', 'Shared button styles', P.vmPortal, 'done', { on: 'vm', doneAt: NOW - 2 * day, merged: true, work: work('/home/sam/dev/design-system', 'design-system') }),
  task('studio:SITE-3', 'Swap the hero image', P.studioSite, 'work', { on: 'studio', started: NOW - 4 * min, repo: 'branch', work: work('/Users/sam/dev/site', 'site'), report: { msg: 'Resizing the images', progress: 60 } }),
  task('studio:SITE-4', 'App store screenshots', P.studioSite, 'todo', { on: 'studio', agent: undefined, work: work('/Users/sam/dev/mobile-app', 'mobile-app') }),
  task('EV-15', 'Old export script', '', 'done', { doneAt: NOW - 3 * day, work: work('/Users/sam/dev/exports', 'exports') }),
]

const sched = (id: string, name: string, pl: string, when: string, nextWords: string, last: string, what: string, x: Partial<Automation> = {}): Automation => ({ id, name, place: pl, when, what, on: true, next: [], nextWords, last, ...x })
export const automations: Record<string, Automation[]> = {
  [EV]: [sched('EV-S1', 'Morning brief', EV, 'Every day 7:30', 'tomorrow 7:30', 'today 7:30 · 3 ready, 1 question', 'Tell me what needs me today.'), sched('EV-S2', 'Renew the domain', EV, 'Once · Fri 27 Nov 9:00', '', '', "Remind me to renew the shop's domain.", { once: true }),
    // dmalis/shepherdr#350: a check that found nothing all night shows on its row, with no run
    sched('EV-S3', 'Watch for new releases', EV, 'Every hour', 'in 40 min', '', 'Read the release notes and tell me what changed.', { checks: true, lastCheck: { at: NOW - 20 * min, result: 'nothing', said: 'nothing new' } })],
  [P.shop]: [
    sched('SHOP-S2', 'Update the changelog', P.shop, 'When a task is merged', '', 'last week, after Fix cart rounding merged', 'Add the merged task to the changelog.', { checks: true }),
    sched('SHOP-S3', 'Look for stuck work', P.shop, 'Every 30 minutes', 'in 12 min', '10:30 · nothing to do', 'Look over #shop. If something is stuck or failing, deal with it or tell me.', { runs: [{ at: NOW - 18 * min, task: 'SHOP-10' }, { at: NOW - 48 * min, task: 'SHOP-9' }], checks: true, lastCheck: { at: NOW - day, result: 'queued', said: 'two tasks already run' } }),
    sched('SHOP-S1', 'Dependency check', P.shop, 'Mondays 9:00', 'in 7 days', 'today 9:00 · 3 packages behind, updating', 'Check for outdated packages and tell me what you find.', { runs: [{ at: today(9), task: 'SHOP-16' }], checks: true, lastCheck: { at: today(9), result: 'started' } }),
    // dmalis/shepherdr#1098: who paused it and since when; one stopped with its space while the space is open
    sched('SHOP-S4', 'Weekly report', P.shop, 'Fridays 16:00', '', 'last Friday 16:00 · sent', 'Write the weekly report.', { on: false, pause: { by: 'you', at: NOW - day - 3 * hour } }),
    sched('SHOP-S5', 'Install each merge', P.shop, 'Every 10 minutes', '', 'yesterday 21:10 · installed', 'Install the newest merge.', { on: false, pause: { by: 'space', at: NOW - 2 * day, spaceOpen: true } }),
  ],
  [P.blog]: [sched('BLOG-S1', 'Broken link check', P.blog, 'Every night 2:00', 'in 9h', 'last night 2:00 · 1 link fixed', 'Check every link on the site and fix the broken ones.', { runs: [{ at: today(2), task: 'BLOG-6' }, { at: NOW - 35 * min, checkFailed: "its command wasn't found (127)" }], checks: true, lastCheck: { at: NOW - 35 * min, result: 'failed', said: "its command wasn't found (127)" } }),
    // dmalis/shepherdr#754: its agent's plan limit stopped a run: it starts nothing until the person resumes it
    sched('BLOG-S2', 'Draft social posts', P.blog, 'Every 4 hours', '', '2 hours ago · stopped by the plan limit', 'Draft posts about the newest merged tasks.', { on: false, stop: { at: NOW - 2 * hour, agent: 'Claude Code', limit: true, why: 'Out of allowance until 4pm' }, pause: { by: 'limit', at: NOW - 2 * hour, reset: NOW + 3 * hour }, runs: [{ at: NOW - 2 * hour, task: 'BLOG-7' }] })],
}

const art = (id: string, title: string, pl: string, at: number, x: Record<string, unknown> = {}) => ({ id, title, place: pl, v: 3, at, when: '', by: '', keeper: '', versions: [{ n: 3, at, when: '', by: '', html: 1 }, { n: 2, at: at - 4 * day, when: '', by: '', html: 1 }, { n: 1, at: at - 7 * day, when: '', by: '', html: 1 }], thumb: true, ...x })
export const artifacts = [
  art('a-quotes', 'Supplier quotes compared', P.notes, NOW - 3 * hour, { task: 'NOTES-4', proof: true }),
  art('a-plan', 'Holiday sale plan', P.shop, NOW - 2 * day),
  art('a-mock', 'Checkout mock-up', P.shop, NOW - 2 * day),
  art('a-deck', 'Launch deck', P.blog, NOW - 7 * day),
  art('a-csv', 'Sales 2026', P.notes, NOW - 14 * day),
  art('a-picks', 'Garden chair picks', P.shop, NOW - 5 * hour),
  art('a-shop12', 'Faster product search · Proof', P.shop, NOW - 8 * hour, { task: 'SHOP-12', proof: true }),
] as Snapshot['artifacts']

const cc = (model: string, effort: string) => ({ agent: 'claude', model, effort, fast: false as const, perm: null })
// the workers below run Opus fast: the usual Tasks setting says so too, so a row leaves its model out (dmalis/shepherdr#100)
const ccf = (model: string, effort: string) => ({ ...cc(model, effort), fast: true as const, compact: 300000 })
export const config: Config = {
  codexPerm: 'full',
  codexTrust: { all: false, spaces: { [P.shop]: true } }, // fork #784: shop's own, the rest follow Everything's
  // layer 11f: shop's chat may install and restart Shepherdr, and did once
  mayInstall: { spaces: { [P.shop]: true }, last: { [P.shop]: '`systemctl --user restart shepherdr.service`, 5 Dec 14:02' } },
  all: { agents: { Chats: cc('sonnet', 'medium'), Tasks: ccf('opus', 'high'), Reviews: { agent: 'codex', model: 'gpt-6.2-sol', effort: 'high', fast: false, perm: null } }, review: false, reviewBoth: false, merge: 'decides', proof: true },
  spaces: { [P.shop]: { agents: { Chats: cc('fable', 'high'), Tasks: ccf('opus', 'high'), Reviews: { agent: 'codex', model: 'gpt-6.2-sol', effort: 'high', fast: false, perm: null } }, review: false, reviewBoth: false, merge: 'decides', proof: true, own: ['agents.Chats'] },
    // fork Needs you 3/6: a space with its alerts muted (its menu says Unmute alerts)
    [P.notes]: { agents: { Chats: cc('sonnet', 'medium'), Tasks: ccf('opus', 'high'), Reviews: { agent: 'codex', model: 'gpt-6.2-sol', effort: 'high', fast: false, perm: null } }, review: false, reviewBoth: false, merge: 'decides', proof: true, alerts: 'Muted', own: ['alerts'] } },
  // SHEP-335: task settings are the repo's a task works in; root on vm sits on /, its tasks work in the acme shop
  repos: [
    { key: '/Users/sam/dev/shop', folder: '/Users/sam/dev/shop', machine: null, name: 'shop', spaces: [P.shop], tasks: 6, agents: { Chats: cc('sonnet', 'medium'), Tasks: cc('opus', 'xhigh'), Reviews: { agent: 'codex', model: 'gpt-6.2-sol', effort: 'high', fast: false, perm: null } }, review: true, reviewBoth: true, merge: 'checks', proof: true, rounds: 2, mustFix: 'blocker', reviewNotGreen: 'ask', askFirstFor: ['billing', 'public API'], banRisk: 'decides', banRiskSet: true, own: ['agents.Tasks', 'review', 'merge', 'must_fix', 'review_not_green', 'ask_first_for', 'ban_risk'] },
    { key: 'vm:/home/sam/clients/acme/shop', folder: '/home/sam/clients/acme/shop', machine: 'vm', name: 'shop', spaces: [P.vmShop], tasks: 1, agents: { Chats: cc('sonnet', 'medium'), Tasks: ccf('opus', 'high'), Reviews: { agent: 'codex', model: 'gpt-6.2-sol', effort: 'high', fast: false, perm: null } }, review: false, reviewBoth: false, merge: 'now', proof: true, own: ['merge'] },
    { key: 'vm:/home/sam/dev/garden-app', folder: '/home/sam/dev/garden-app', machine: 'vm', name: 'garden-app', spaces: [P.garden], tasks: 2, agents: { Chats: cc('sonnet', 'medium'), Tasks: ccf('opus', 'high'), Reviews: { agent: 'codex', model: 'gpt-6.2-sol', effort: 'high', fast: false, perm: null } }, review: false, reviewBoth: false, merge: 'decides', proof: true, own: [] },
    { key: '/Users/sam/dev/blog', folder: '/Users/sam/dev/blog', machine: null, name: 'blog', spaces: [P.blog], tasks: 1, agents: { Chats: cc('sonnet', 'medium'), Tasks: ccf('opus', 'high'), Reviews: { agent: 'codex', model: 'gpt-6.2-sol', effort: 'high', fast: false, perm: null } }, review: false, reviewBoth: false, merge: 'decides', proof: true, visionChanges: 'merge', banRisk: 'off', banRiskSet: true, own: ['vision_changes', 'ban_risk'] },  // fork #801: Ban risk Off, its own
    { key: '/Users/sam/notes', folder: '/Users/sam/notes', machine: null, name: 'notes', spaces: [P.notes], tasks: 1, agents: { Chats: cc('sonnet', 'medium'), Tasks: ccf('opus', 'high'), Reviews: { agent: 'codex', model: 'gpt-6.2-sol', effort: 'high', fast: false, perm: null } }, review: false, reviewBoth: false, merge: 'decides', proof: false, buildToLast: false, own: ['proof', 'build_to_last'] },  // #794: its own Build to last, off
    { key: 'vm:/', folder: '/', machine: 'vm', name: '/', spaces: [P.vmRoot], tasks: 0, agents: { Chats: cc('sonnet', 'medium'), Tasks: ccf('opus', 'high'), Reviews: { agent: 'codex', model: 'gpt-6.2-sol', effort: 'high', fast: false, perm: null } }, review: false, reviewBoth: false, merge: 'decides', proof: true, own: [] },
  ],
  secrets: [{ name: 'GITHUB_TOKEN', scope: 'all' }, { name: 'STRIPE_KEY', scope: P.shop }],
  plugins: [['tasks', 'Tasks', true], ['artifacts', 'Artifacts', true], ['terminal', 'Terminal', false], ['screens', 'Screens', false], ['voice', 'Voice', false], ['schedules', 'Schedules', false], ['reactions', 'Reactions', false], ['search', 'Search', true], ['alerts', 'Alerts', true], ['vision', 'Project vision', false, 'Gives your agents the project’s vision file, when it has one.']].map(([id, name, always, about]) => ({ id: id as string, name: name as string, on: true, ...(always ? { always: true } : {}), ...(about ? { about: about as string } : {}) }))
    // dmalis/shepherdr#597: the Stalls switch with its display limits, as service/next.ts PLUGINS says them
    .concat({ id: 'stalls', name: 'Stalls', on: true, about: 'Lists what holds work up. A stop shows at once; a waiting task, reviewer, held message or blocked schedule run after 5 minutes; a wait on another project’s task after 20. A working task shows after 20 minutes with nothing happening, or once it runs past its own estimate by as much again (at least 20 minutes). A space lists up to 50 waits of each kind, fewer if a machine’s list would pass 128 KB, and counts the overdue rest: shepherdr-task overdue lists every one. Quiet or late working tasks aren’t capped. Only the list: retries and alerts keep their own times.' } as never),
  plans: [{ name: 'ElevenLabs Creator', windows: [{ name: 'Characters', used: 76, resets: 'Resets Monday 9:00' }] }],
  addMachine: 'hc machine add <name>',
  desktops: ['mac-mini'],
  // Settings › Triage (fork #235): off in every repo here (?case=triage switches shop on)
  // Everywhere's defaults as the service's (Ask me before merging on: a fix waits for you until a repo trusts its fixes)
  triage: { all: { level: 'off', fix_from: 4, fixes_per_day: 3, ask_merge: true }, repos: Object.fromEntries(['/Users/sam/dev/shop', '/Users/sam/dev/blog', '/Users/sam/notes'].map((k) => [k, { level: 'off' as const, fix_from: 4, fixes_per_day: 3, ask_merge: true, own: [] }])) },
}

// dmalis/shepherdr#602, What applies here: each repo's rows from a fictional settings file's layers, as the service works
// them out (shop sets its own rounds, Must fix, Final check, Merge and its Tasks agent's effort)
const EVERYWHERE = { worker: { agent: 'claude', model: 'opus', effort: 'high', fast: true }, reviewer: { agent: 'codex', model: 'gpt-6.2-sol', effort: 'high' }, tasks: { merge: 'ask', proof: true } }
const OWN: Record<string, object> = { '/Users/sam/dev/shop': { worker: { effort: 'xhigh', fast: false }, tasks: { review_rounds: 2, must_fix: 'blocker', review_not_green: 'ask', ask_first_for: ['billing', 'public API'], merge: 'checks' } } }
for (const r of config.repos!) r.applies = repoApplies({ everywhere: EVERYWHERE, legacy: {}, project: OWN[r.key] ?? {} })

// what machine.py sends for each agent CLI it finds: where to see its plan usage, never a read
const noUsage: MachineLimits = {
  claude: { state: 'no-access', why: "Shepherdr doesn't read Claude plan usage. Open Claude Code and run /usage.", at: NOW },
  codex: { state: 'no-access', why: "Shepherdr doesn't read Codex plan usage. Open Codex and run /status.", at: NOW },
}

const R1 = ['regular']
const m =(id: string, name: string, speeds = R1, group?: string) => ({ id, name, speeds, ...(group ? { group } : {}) })
// fork #219: the context windows core/agents.js knows (Compact at offers sizes below them)
const win = (window: number, ms: ReturnType<typeof m>[]) => ms.map((x) => ({ ...x, window }))
export const catalog = (machine: string): Catalog => ({
  machine,
  agents: [
    { id: 'claude', name: 'Claude Code', installed: true, models: win(1000000, [m('fable', 'Fable 5.2', ['regular', 'fast']), m('opus', 'Opus 5.5', ['regular', 'fast']), m('opus1m', 'Opus 5.5 · 1M', ['regular', 'fast']), m('sonnet', 'Sonnet 5.5'), m('haiku', 'Haiku 5.5')]), efforts: ['low', 'medium', 'high', 'xhigh', 'max'], perms: [{ id: 'default', label: 'Default', about: 'Asks before edits and commands' }, { id: 'acceptEdits', label: 'Accept edits', about: 'Edits files without asking' }, { id: 'plan', label: 'Plan', about: 'Plans first and changes nothing' }, { id: 'auto', label: 'Auto', about: 'Decides by itself what is safe to run' }, { id: 'bypass', label: 'Bypass', about: 'Never asks' }], permDefault: 'default', defaultModel: 'sonnet', defaultEffort: 'medium' },
    { id: 'codex', name: 'Codex', installed: true, models: [...win(500000, [m('gpt-6.2-sol', 'GPT-6.2 Sol', ['regular', 'fast', 'ultrafast'])]), ...win(272000, [m('gpt-5.5', 'GPT-5.5', ['regular', 'fast']), m('gpt-5.5-mini', 'GPT-5.5 mini')])], efforts: ['low', 'medium', 'high', 'xhigh'], perms: [{ id: 'read-only', label: 'Read only', about: 'Reads, and asks before anything else' }, { id: 'auto', label: 'Auto', about: 'Can edit the workspace. Uses Shepherdr’s setting to ask when it needs more access.' }, { id: 'approve', label: 'Approve for me', about: 'Its own review allows safe steps, asks you about risky ones' }, { id: 'full', label: 'Full access', about: 'Runs outside the sandbox without asking. Matches danger-full-access with approvals off.' }], permDefault: 'auto', defaultModel: 'gpt-6.2-sol', defaultEffort: 'high' },
    { id: 'opencode', name: 'OpenCode', installed: true, models: [...['Fable 5.2', 'Opus 5.5', 'Sonnet 5.5', 'Haiku 5.5'].map((n) => m(`a-${n}`, n, R1, 'Anthropic')), ...['GPT-5.5', 'GPT-6.2 Sol', 'GPT-5.5 mini'].map((n) => m(`o-${n}`, n, R1, 'OpenAI')), ...['Gemini 3 Pro', 'Gemini 3 Flash'].map((n) => m(`g-${n}`, n, R1, 'Google')), ...['Grok 5', 'Grok 5 Fast'].map((n) => m(`x-${n}`, n, R1, 'xAI')), ...['DeepSeek V4', 'Kimi K3', 'Qwen 4 Coder', 'GLM 5', 'Mistral Large 3'].map((n) => m(`r-${n}`, n, R1, 'OpenRouter')), ...['Qwen Coder 32B', 'Llama 5 70B'].map((n) => m(`l-${n}`, n, R1, 'On this machine'))], efforts: [], perms: [{ id: 'ask', label: 'Ask', about: 'Asks before edits and commands' }, { id: 'all', label: 'Allow all', about: 'Never asks' }], permDefault: 'ask' },
    { id: 'pi', name: 'Pi', installed: true, models: [m('p-s', 'Sonnet 5.5', R1, 'Anthropic'), m('p-o', 'Opus 5.5', R1, 'Anthropic'), m('p-g', 'GPT-5.5', R1, 'OpenAI'), m('p-ge', 'Gemini 3 Pro', R1, 'Google')], efforts: ['low', 'medium', 'high'], perms: [] },
    ...['Aider', 'Amp', 'Cline', 'Copilot CLI', 'Crush', 'Cursor Agent', 'Droid', 'Gemini CLI', 'goose', 'Grok Build', 'Kilo Code', 'Kiro', 'Qwen Code'].map((name) => ({ id: name.toLowerCase().replace(/\s+/g, '-'), name, installed: false, models: [], efforts: [], perms: [] })),
  ],
})

// ?case=long: long names everywhere, for checking text gets its room and is cut only where the space ends
const LONG_NAMES: Record<string, string> = {
  'SHOP-15': 'Bigger checkout button on phones, and the same for the cart page and the one-page checkout',
  'SHOP-12': 'Faster product search: results as you type, with typo tolerance and the top sellers first',
  'BLOG-9': 'Dark mode for code blocks, matching the theme the reader picked in their system settings',
  // no break point in it (an identifier or a path pasted as a name): its line still wraps inside the chat (#898, fit-check.ts)
  'BLOG-10': 'AboutPageHeadingTypoFixAndTheTwoMoreFoundOnTheSamePageInsideTheFooterAndTheSidebarCopy',
}
// Settings › Secrets with fifteen made-up ones, in no order, long and short, every level (fork: Secrets: no overlap)
const v = (name: string, scope: 'everywhere' | 'machine' | 'space', at: string | null = null) => ({ name, at: NOW - 3 * day, scope, machine: scope === 'machine' ? at : null, space: scope === 'space' ? at : null, where: '' })
const LONG_SECRETS = [
  v('ACME_PAYMENTS_WEBHOOK_SECRET', 'everywhere'), v('GITHUB_TOKEN', 'everywhere'), v('SENTRY_AUTH_TOKEN', 'machine', 'vm'), v('OPENWEATHER_API_KEY', 'everywhere'),
  v('DEPLOY_KEY', 'machine', 'vm'), v('STRIPE_KEY', 'space', P.shop), v('SHOP_STOREFRONT_PREVIEW_DEPLOY_HOOK_URL', 'space', P.shop), v('NPM_TOKEN', 'everywhere'),
  v('POSTGRES_PASSWORD', 'machine'), v('CLOUDFLARE_R2_SECRET_ACCESS_KEY', 'everywhere'), v('MAILER_SMTP_PASSWORD', 'space', P.blog), v('S3_BUCKET_UPLOAD_SIGNING_SECRET', 'machine', 'vm'),
  v('GITHUB_TOKEN', 'space', P.shop), v('GOOGLE_MAPS_BROWSER_KEY', 'everywhere'), v('RELEASENOTESBOTTOKENFORTHECHANGELOG', 'everywhere'),
]
/** ?case=asks (Shepherdr's asks in Needs you): #notes' Shepherdr finished everything and ended its turn on a choice in
 *  plain words, with reply bubbles and no card; the portal space has nothing running and one task up next */
export const NOTES_CHAT = P.notes
export const NOTES_ASK = "Both quote fixes are merged and on GitHub, but the update isn't live yet: you need to run the deploy, since the " +
  "permission check blocks it for me."
// The quiet stall view (dmalis/shepherdr#488): the sync held a release 3 hours ago (its run, SHOP-16, opens on a tap),
// and SHOP-22 went quiet 25 minutes ago. Neither counts in Needs you.
// never-stalls 4a: and SHOP-15's reviewer waits on Codex's own rate-limit menu, 6 minutes now: red under Needs you
// (its card names who, what and the terminal), and one quiet line at the top of Tasks › Now
export const MENU_CARD = 'scr-t51-1'
// its task row's line, as the service writes it on the task's report too (service/compat.ts)
const MENU_ROW = "A reviewer waits on Codex's rate-limit menu"
const menuQ = (): Question => ({ id: MENU_CARD, title: 'A reviewer of Bigger checkout button on phones waits on Codex\'s rate-limit menu', kind: 'Question', to: '',
  screen: 'Codex asks whether to switch to a cheaper model as it nears its rate limit.\nOnly you answer it, in its terminal: Shepherdr and its agents never do.\nIt waits in the terminal shop-15-review.',
  choices: [{ label: 'Switch to gpt-6-luna · Uses fewer credits for upcoming turns' }, { label: 'Keep current model' }, { label: 'Keep current model (never show again) · Hide future rate limit reminders about switching models' }],
  press: true, noNote: true, terminalChat: 't:t51', menu: { id: 'rate-limit', cli: 'Codex', terminal: 'shop-15-review' } } as Question)
export const MENU_ASK: Message = { id: `ask:${MENU_CARD}`, who: 'agent', question: menuQ() }
// dmalis/shepherdr#597: and the overdue waits, oldest first, one of each kind, as the service sends them (past their
// limits): a dependency on another machine's task with no start time on record (since Shepherdr first saw it), a
// stopped task, a schedule's run held by its failed check, SHOP-22 gone quiet, a task on its checks, two requests
// from other spaces held for delivery to notes (task "Handoff rows say what": each by its subject, who asked and its
// step; one with no cause on record), a reviewer on its sign-in screen, a message held for an Assistant while the
// person writes to it
export const STALL_WAITS: StallWait[] = [
  { id: '|after:blog#9::vm:PORTAL-3', kind: 'after', what: 'Dark mode for code blocks', since: NOW - 2 * 60 * min, observed: true, cause: 'after “Shared button styles” on vm', task: 'BLOG-9', place: P.blog },
  { id: '|stopped:garden#4:1', kind: 'stopped', what: 'Photo upload', since: NOW - 52 * min, cause: "Out of allowance: its plan's limit", task: 'vm:GARDEN-4', place: P.garden },
  { id: 'vm|schedule:shop:3', kind: 'schedule', what: 'Nightly price export', since: NOW - 41 * min, cause: 'its check failed: the price feed did not answer', place: P.vmShop },
  { id: '|quiet:shop#22:1', kind: 'quiet', what: 'Share the review checklist', since: NOW - 25 * min, cause: null, task: 'SHOP-22', place: P.shop },
  { id: '|wait:5e1d2c3b4a596877', kind: 'waiting', what: 'Switch payment provider', since: NOW - 18 * min, cause: 'Checks failed on its pull request', task: 'SHOP-14', place: P.shop },
  { id: '|ask:5c2e9a7d10b4f386', kind: 'ask', what: 'Add a CSV export to the orders page', since: NOW - 13 * min, cause: null, place: P.notes,
    request: { from: 'shop', by: 'Monthly orders report', to: 'notes' } },
  { id: '|ask:81d0f3b6a2c4e957', kind: 'ask', what: 'Is the shared button style ready to use?', since: NOW - 12 * min, cause: 'its agent is busy', place: P.notes,
    request: { from: 'blog', to: 'notes' } },
  { id: '|reviewer:t52:1', kind: 'reviewer', what: 'The reviewer of Rewrite the setup guide', since: NOW - 9 * min, cause: 'Codex needs you to sign in', task: 'DOCS-3', place: P.docs },
  { id: '|held:t12:1:0', kind: 'held', what: 'A message for blog’s Assistant', since: NOW - 7 * min, cause: 'the person is writing to it', place: P.blog, more: 2 },
]
const stallsDay = (s: Snapshot): Snapshot => ({
  ...s,
  stalls: { held: [{ id: '12', what: 'v3.2.25 waits on patch #12: its tests fail on the new release', since: NOW - 3 * 60 * min, task: 'SHOP-16' }], waits: STALL_WAITS },
  needs: [...(s.needs ?? []), { id: MENU_CARD, chat: 'SHOP-15/worker', place: P.shop, task: 'SHOP-15', at: NOW - 6 * min, question: menuQ() }],
  tasks: s.tasks.map((t) => (t.id === 'SHOP-22' ? { ...t, stall: { words: 'Went quiet: nothing for 25 min', since: NOW - 25 * min } }
    : t.id === 'SHOP-15' ? { ...t, status: 'need' as const, state: 'need' as const, needsAt: NOW - 6 * min, sub: MENU_ROW, report: { ...t.report, msg: MENU_ROW, paused: true } } : t)),
})

// ?case=mainred (dmalis/shepherdr#730, When main breaks): shop's main went red at 14:05. SHOP-21 said ready, its own
// checks passed, and it waits for main, its card linking the failing run; SHOP-15 was in GitHub's merge queue, and
// GitHub refused to take it out, said on its row and card until it's out. SHOP-20 merged
// while main was red, on the person's own Accept, kept on its card. ?case=mainfix (#934): SHOP-21 is the fix for that
// red main, so the hold names your Accept: under Needs you, its card asking for it.
const MAIN_RED = { line: 'Waits: main is red since 14:05 (check)', base: 'main', state: 'red' as const, check: 'check', url: 'https://github.com/example/shop/actions/runs/4182', since: NOW - 25 * min }
const mainRedDay = (s: Snapshot, fix = false): Snapshot => ({
  ...s,
  tasks: s.tasks.map((t) => (t.id === 'SHOP-21' ? { ...t, checksWait: undefined, pr: { ...t.pr!, checks: 'passed' }, report: { msg: MAIN_RED.line, progress: 100 },
    baseWait: fix ? { ...MAIN_RED, accept: { head: '4c1d2e8f00', words: 'Merges while main is red, on your Accept: its own checks pass' } } : MAIN_RED }
    : t.id === 'SHOP-15' ? { ...t, baseWait: MAIN_RED, unqueueFailed: true, report: { msg: `Couldn’t leave the merge queue. ${MAIN_RED.line}`, progress: 100 } }
    : t.id === 'SHOP-20' ? { ...t, redMerge: { by: 'person' as const, base: 'main', state: 'red' as const, check: 'check', url: MAIN_RED.url, since: MAIN_RED.since } }
    : t)),
})

// ?case=law (dmalis/shepherdr#617, "Switches are law"): Everything lets Shepherdr add up to 2 review rounds, shop sets
// its own None. SHOP-21 used the round Shepherdr added (1 of 2) and one you added; at its next decision Shepherdr may add
// no more there, so the decision is yours, with its recommendation, and Add a review round runs on the card itself.
// SHOP-25's task agent asked to turn its Final check off: nothing changes until you say yes on its card.
const LAW_WAIT = 'w-shop21-law'
const lawDay = (s: Snapshot): Snapshot => {
  const c = s.config!
  const shop = '/Users/sam/dev/shop'
  const own: Record<string, object> = { ...OWN, [shop]: { ...OWN[shop], tasks: { ...(OWN[shop] as any).tasks, assistant_rounds: 0 } } }
  const everywhere = { ...EVERYWHERE, tasks: { ...EVERYWHERE.tasks, assistant_rounds: 2 } }
  return {
    ...s,
    config: { ...c, all: { ...c.all, review: true, rounds: 2 },
      repos: c.repos!.map((r) => ({ ...r,
        applies: repoApplies({ everywhere, legacy: {}, project: own[r.key] ?? {} }) })) },
    needs: [...(s.needs ?? []), { id: 'attention', chat: 'SHOP-21/worker', place: P.shop, task: 'SHOP-21', at: NOW - 3 * min, text: 'Review is used up', assistantFirst: true as const }],
    tasks: s.tasks.map((t) => t.id === 'SHOP-21' ? {
      ...t, status: 'need' as const, state: 'need' as const, needsAt: NOW - 3 * min, checksWait: undefined, pr: undefined,
      agent: { chat: 'SHOP-21/worker', role: 'worker', cli: 'claude', status: 'need', running: true, age: '', note: '' },
      report: { msg: 'Review is used up', progress: 95, paused: true },
      settings: { ...t.settings!, applies: own[shop] ? repoApplies({ everywhere, legacy: {}, project: own[shop] }) : undefined, set: { review_rounds: 2, merge: 'ask' }, holds: undefined,
        brief: { on: true, by: 'repo', rounds: 2, roundsBy: 'repo', finalCheck: true, finalCheckBy: 'repo' },
        roundsAdded: 2, roundGrants: [{ by: 'assistant', n: 1, of: 2 }, { by: 'person' }],
        overrides: { review_rounds: { by: 'person', how: 'direct' }, merge: { by: 'person', how: 'confirmed', asked: 'shepherdr' } } },
      wait: { id: LAW_WAIT, gen: 1, kind: 'reply', first: NOW - 3 * min, deadline: NOW + 2 * min,
        up: { at: NOW - 3 * min, lead: LAW_WAIT, what: 'Review is used up and Shepherdr may add no more rounds here: add one?',
          why: 'Shepherdr recommends: add a review round: the last fix changed how thumbnails are cached, and no reviewer read it.',
          choices: ['Add a review round', 'Move it to a follow-up issue', 'Turn Final check off for it'],
          acts: { 'Add a review round': 'review_more', 'Turn Final check off for it': 'final_check_off' } } },
    } : t.id === 'SHOP-25' ? {
      ...t, settings: { repo: shop, mode: 'worktree' as const, base: 'main', overrideAsks: [{ id: 'a1b2c3d4e5f6', field: 'final_check' as const, value: 'off', by: 'its worker', at: NOW - 2 * min }] },
    } : t),
  }
}

const asksDay = (s: Snapshot): Snapshot => ({
  ...s,
  last: { ...s.last, [P.notes]: 4 },
  read: { ...s.read, [P.notes]: 4 },
  // #1096: its ask as the service reads it off its log, with when it was said (serve.ts's message, 20 minutes ago)
  places: s.places.map((p) => (p.id === P.notes ? { ...p, asks: plainAskOf({ who: 'agent', text: NOTES_ASK, at: NOW - 20 * min }, 4)! } : p)),
  tasks: s.tasks.map((t) => (t.id === 'NOTES-4' || t.id === 'vm:PORTAL-2' ? { ...t, status: 'done' as const, state: 'done' as const } : t)),
})
const longDay = (s: Snapshot): Snapshot => ({
  ...s,
  settings: s.settings?.map((x) => (x.name === 'Secrets' ? { ...x, vault: LONG_SECRETS } : x)),
  places: s.places.map((p) => (p.id === P.shop ? { ...p, name: 'shop-storefront-and-checkout' } : p)),
  tasks: s.tasks.map((t) => ({ ...t, ...(LONG_NAMES[t.id] ? { name: LONG_NAMES[t.id] } : {}), ...(t.id === 'BLOG-9' ? { afterTitle: LONG_NAMES['SHOP-12'], afterMore: 5 } : {}) })),
  artifacts: s.artifacts.map((a: any, i: number) => (i === 0 ? { ...a, title: `${a.title}: the whole story, with every screenshot and the numbers behind it` } : a)),
})

// ?case=one and ?case=five (SHEP-438): the sidebar with one machine only, and with a fifth one to fold and drag
const pcts = (lo: number, hi: number, by: number) => Array.from({ length: (hi - lo) / by + 1 }, (_, i) => `${lo + i * by}%`)
const LIMIT_DEMO: [string, string, string[]][] = [['start_memory', '80%', pcts(10, 100, 5)], ['start_load', '100%', pcts(25, 400, 25)], ['start_disk', '90%', pcts(10, 100, 5)]]
/** a machine's start-limit rows as the service gives them (machine.<field>@<machine>); own: the ones it set itself */
const limitRows = (at: string, own: Record<string, string>) => LIMIT_DEMO.map(([f, d, steps]) => ({ label: f, key: `machine.${f}@${at}`, value: own[f] ?? d, steps, stepFrom: d, group: at, ...(f in own ? { inherits: { value: d, from: 'all machines' } } : { from: 'all machines' }) }))
// SHEP-565: a machine's memory by task, what a task kept running for you (Stop), and what was stopped after its task
const LEFTOVER_DEMO: SettingRow[] = [
  { label: 'Memory by task', key: 'machine.memtasks@vm', value: '', fixed: true, group: 'vm', hint: "Bigger checkout button on phones · 1.4 GB · working\nshop's browser · 820 MB\nGarden planner · 310 MB · ready" },
  { label: 'Shop preview', key: 'machine.stopkept.k18f2@vm', value: '', button: 'Stop', group: 'vm', hint: 'The checkout you try on your phone · 180 MB' },
  { label: 'Stopped after its task finished', key: 'machine.stopped@vm', value: '', fixed: true, group: 'vm', hint: 'node vite preview · 240 MB\npython3 -m http.server · 12 MB' },
]
const oneMachine = (s: Snapshot): Snapshot => ({ ...s, machines: s.machines.slice(0, 1), places: s.places.filter((p) => p.machine === s.host), warnings: [] })
const fiveMachines = (s: Snapshot): Snapshot => ({
  ...s,
  machines: [...s.machines, { id: 'm:laptop', machine: 'laptop', name: 'laptop', status: 'idle' }],
  places: [...s.places, { ...s.places.find((p) => p.machine === 'pi')!, id: 'p:laptop:home', chat: 'p:laptop:home', machine: 'laptop' }, { ...s.places.find((p) => p.machine === 'studio' && !p.home)!, id: 'p:laptop:notes', chat: 'p:laptop:notes', machine: 'laptop', name: 'notes' }],
})

// fork Needs you 6b, ?case=handup: one question Shepherdr handed up, holding two tasks, and a wait past its Ask me after
const LEVELS_UP = { at: NOW - 3 * min, what: 'Choose whether locked levels show', why: 'Both designs are ready and keep the save format.', choices: ['Show them greyed out', 'Hide them'], lead: 'w-ev13' }
// Triage (fork #235): ?case=triage switches it on for shop (its schedule hourly in #shop) and holds two cards for you in
// #shop's chat: a draft another space wrote part of, and an outside issue marked ready. Every other day has Triage off.
const TRI_REPO = 'example/shop'
const TRI_SCHEDULE = `|/Users/sam/dev/shop|SHOP-TRI`
export const triageView: TriageView = {
  destination: TRI_REPO,
  files: TRI_REPO,
  repos: {
    '/Users/sam/dev/shop': { repo: TRI_REPO, stopped: null, schedule: { id: TRI_SCHEDULE, paused: false, space: P.shop, by: null } },
    '/Users/sam/dev/blog': { repo: 'example/blog', stopped: null, schedule: null },
    '/Users/sam/notes': { repo: null, stopped: null, schedule: null },
  },
  cards: [
    { id: 'draft:f:t1c2', kind: 'draft', key: 't1c2', copy: false, rev: 2, repo: TRI_REPO, action: 'create', at: NOW - 35 * min, why: 'space', hash: 'a'.repeat(64),
      title: 'The cart badge keeps the old count after an item is removed',
      body: '## What happened\n\nRemoving an item from the cart leaves the badge in the header at the old count until the page is reloaded.\n\n## Expected\n\nThe badge shows the new count at once.\n\n## Suggested fix\n\nUpdate the badge from the cart’s own change event, not only on page load.' },
    { id: 'start:41', kind: 'start', issue: 41, repo: TRI_REPO, at: NOW - 12 * min, hash: 'b'.repeat(64),
      title: 'Coupon field accepts an expired code',
      body: 'Steps: add any item, enter SPRING24 at checkout. The discount applies although the code ended in May.' },
  ],
}

function triageDay(s: Snapshot): Snapshot {
  const c = s.config!
  return {
    ...s,
    config: { ...c, triage: { all: c.triage!.all, repos: { ...c.triage!.repos, '/Users/sam/dev/shop': { ...c.triage!.all, level: 'fix', own: ['level'] } } } },
    automations: { ...s.automations, [P.shop]: [...(s.automations[P.shop] ?? []), sched('SHOP-TRI', 'Triage', P.shop, 'Every hour', 'in 24 min', '10:00 · scored 3 issues', 'Score and label new issues in example/shop.', { id: TRI_SCHEDULE })] },
    triage: triageView,
  }
}

// ?case=drafts: Triage's day with a backlog of 150 in #shop, one card beside its start card: 85 passed the privacy
// check and go in its one batch Yes (by kind), 65 wait for their own answer (27 where it found something, 38 from
// other spaces)
const DRAFT_TOPICS = ['The cart badge keeps the old count', 'Checkout loses the chosen delivery slot', 'The size picker resets on back', 'Search shows sold-out items first', 'The wishlist heart flickers on scroll']
const BATCH_KINDS = ['bug', 'bug', 'confusing', 'workaround', 'miss', 'manual', null] as const
const BODY = '## What happened\n\nFound while working in another space.\n\n## Expected\n\nIt keeps what the person chose.'
const batchItems: TriageBatchItem[] = Array.from({ length: 85 }, (_, i) => ({
  key: `a${i + 1}`, copy: false, rev: 1, hash: (i + 1).toString(16).padStart(64, 'c'), kind: BATCH_KINDS[i % BATCH_KINDS.length]!,
  title: `${DRAFT_TOPICS[i % DRAFT_TOPICS.length]} (${i + 1})`, body: BODY, at: NOW - (6 * 24 * 60 - i * 40) * min,
}))
export const backlog: TriageView['cards'] = [
  { id: 'batch', kind: 'batch', repo: TRI_REPO, title: '85 findings, each a new issue', body: '', hash: 'f'.repeat(64), items: batchItems, at: batchItems[0]!.at },
  ...Array.from({ length: 65 }, (_, i) => ({
    id: `draft:f:b${i + 1}`, kind: 'draft' as const, key: `b${i + 1}`, copy: false, rev: 1, repo: TRI_REPO, action: 'create' as const, at: NOW - (5 * 24 * 60 - i * 40) * min,
    hash: (i + 1).toString(16).padStart(64, 'd'), title: `${DRAFT_TOPICS[i % DRAFT_TOPICS.length]} (${85 + i + 1})`, body: BODY,
    ...(i < 27 ? { why: 'private', found: ['a person’s name, line 3'] } : { why: 'space' }),
  })),
]
const draftsDay = (s: Snapshot): Snapshot => ({ ...s, triage: { ...s.triage!, cards: [...backlog, ...s.triage!.cards.filter((c) => c.kind === 'start')] } })

// ?case=cards (fork #279): many of each kind of card in #shop's chat: Triage's 150 drafts, 5 tasks waiting for a review
// and 4 stopped agents, each kind one card past 3
const MORE_READY = ['Gift cards at checkout', 'Order history export', 'Faster image upload', 'Address autocomplete']
const MORE_STOPPED = ['Stock alerts by email', 'Coupon page redesign', 'Shipping rates table', 'Returns form']
const cardsDay = (s: Snapshot): Snapshot => ({ ...s, tasks: [...s.tasks,
  ...MORE_READY.map((name, i) => task(`SHOP-4${i}`, name, P.shop, 'ready', { needsAt: NOW - (90 - i * 20) * min, repo: 'branch', summary: `${name}: done and checked.`, waitsWhy: 'Waits for you to merge it: in this repo, tasks merge only when you say so.' })),
  ...MORE_STOPPED.map((name, i) => task(`SHOP-5${i}`, name, P.shop, 'need', { needsAt: NOW - (70 - i * 15) * min, stopped: { by: 'error', why: 'its session ended' }, report: { msg: 'Working on it', progress: 40, paused: true } }))] })

// dmalis/shepherdr#730: ?case=more has a task On hold: handed in, its last fix not reviewed again, and its Assistant
// couldn't decide its landing. Working, its row says why; its card stays for the person's Accept or close
// (its card leads with the hold's first line, the rest under it, its choices the one the why recommends first; a
// second one, SHOP-27, recommends closing, so two hold cards can be told apart at a glance)
const HELD_WHY = 'Its last fix changes the refund rules, and the review didn’t check it.\nThe fix rounds a partial refund down to the cent, so a third of 10.00 refunds 3.33 three times and keeps a cent. I recommend one more review round.'
const heldFacts = (why: string) => ({ onHold: `On hold: ${why.split('\n')[0]!.replace(/[.\s]+$/, '')}`, onHoldWhy: why, onHoldNext: ON_HOLD_NEXT })
const ON_HOLD: Task = task('SHOP-26', 'Partial refunds', P.shop, 'work', { started: NOW - 70 * min, repo: 'branch', worktree: true,
  branch: 'task/partial-refunds', base: 'main', pr: { number: 219, url: 'https://github.com/example/shop/pull/219', checks: 'passed' },
  summary: 'Refunds can now cover part of an order: one item, or an amount you type.', agentIdle: true,
  report: { msg: heldFacts(HELD_WHY).onHold, progress: 100 },
  settings: { repo: '/Users/sam/dev/shop', mode: 'worktree', base: 'main', ...heldFacts(HELD_WHY) } })
const HELD_WHY_2 = 'The checkout rework already shows gift cards, so this one isn’t needed.\nMerging both would add a second gift card field to checkout. I recommend closing it.'
const ON_HOLD_2: Task = task('SHOP-27', 'Gift cards at checkout', P.shop, 'work', { started: NOW - 55 * min, repo: 'branch', worktree: true,
  branch: 'task/gift-cards-at-checkout', base: 'main', summary: 'Checkout takes a gift card code beside the coupon field.', agentIdle: true,
  report: { msg: heldFacts(HELD_WHY_2).onHold, progress: 100 },
  settings: { repo: '/Users/sam/dev/shop', mode: 'worktree', base: 'main', ...heldFacts(HELD_WHY_2) } })

const HANDUP: Record<string, Partial<Task>> = {
  'EV-13': { wait: { id: 'w-ev13', gen: 1, kind: 'reply', first: NOW - 20 * min, deadline: NOW - 15 * min, up: LEVELS_UP } },
  'EV-14': { status: 'need', state: 'need', needsAt: NOW - 6 * min, agent: { chat: 'EV-14/worker', role: 'worker', cli: 'claude', status: 'need', running: true, age: '', note: '' }, report: { msg: 'Should locked levels count in the cart?' },
    wait: { id: 'w-ev14', gen: 1, kind: 'reply', first: NOW - 6 * min, deadline: NOW - min, up: LEVELS_UP } },
  'SHOP-21': { status: 'need', state: 'need', needsAt: NOW - 9 * min, agent: { chat: 'SHOP-21/worker', role: 'worker', cli: 'claude', status: 'need', running: true, age: '', note: '' }, report: { msg: 'Checks fail on the image test' },
    wait: { id: 'w-shop21', gen: 1, kind: 'attention', first: NOW - 9 * min, deadline: NOW - 4 * min } },
}

// dmalis/shepherdr#731: ?case=handupsent, ?case=handup's day with answers that aren't confirmed: EV-13's hand-up (holding
// EV-14 too) was answered Hide them and that didn't go through, and SHOP-21's hand-up was taken back while its answer
// was going (a restart came between: not known if it went)
const handUpSentDay = (s: Snapshot): Snapshot => ({ ...s, handUpAnswers: [
  { lead: LEVELS_UP.lead, what: LEVELS_UP.what, choice: 'Hide them', tasks: ['EV-13', 'EV-14'], state: 'failed', error: 'Shepherdr didn’t start in this space.', at: NOW - 2 * min },
  { lead: 'w-shop21', what: 'Rerun the image test, or skip it for now?', choice: 'Skip it for now', tasks: ['SHOP-21'], state: 'unknown', at: NOW - 5 * min },
] })

// dmalis/shepherdr#592: ?case=pins, questions wait on you in #shop at once, each from another source: #shop's
// Shepherdr's own card, SHOP-14's question card and a hand-up holding SHOP-24 and SHOP-25. SHOP-21's typed ask
// (shepherdr-task ask) is past its Late after time: late, still its Shepherdr's (#883), so it is not one of them.
// ?case=pinstop: the same, with #shop's Shepherdr stopped, so SHOP-21's ask is yours too
export const PIN_OWN = 'q-ship'
export const PIN_PLACE = P.shop
const PIN_OWN_Q: Question = { id: PIN_OWN, title: 'Ship the checkout button today, or wait for the copy review?', kind: 'Question', choices: [{ label: 'Ship today' }, { label: 'Wait for the review' }], to: '' }
export const PIN_OWN_MSG: Message = { id: `ask:${PIN_OWN}`, who: 'agent', at: NOW - 30 * min, question: PIN_OWN_Q }
const PIN_PAY_Q: Question = { id: 'q-pay', title: 'Which provider should I switch to, Stripe or Adyen?', kind: 'Question', choices: [{ label: 'Stripe' }, { label: 'Adyen' }], other: true, to: '' }
export const PIN_TYPED = { id: 'w-shop21', q: 'Should the email templates keep the old image sizes?', choices: ['Keep the old sizes', 'Use the thumbnails'], first: NOW - 12 * min, deadline: NOW - 7 * min }
const PIN_UP = { at: NOW - 5 * min, what: 'Which search index should suggestions use?', why: 'The new one is faster but needs a rebuild tonight.', choices: ['The new index', 'Keep the old one'], lead: 'w-shop25' }
const pinWorker = (id: string) => ({ chat: `${id}/worker`, role: 'worker' as const, cli: 'claude' as const, status: 'need' as const, running: true, age: '', note: '' })
const PINS: Record<string, Partial<Task>> = {
  'SHOP-21': { status: 'need', state: 'need', needsAt: PIN_TYPED.first, agent: pinWorker('SHOP-21'), report: { msg: PIN_TYPED.q }, checksWait: undefined,
    wait: { id: PIN_TYPED.id, gen: 1, kind: 'reply', first: PIN_TYPED.first, deadline: PIN_TYPED.deadline }, typedAsk: PIN_TYPED } as Partial<Task>,
  'SHOP-25': { status: 'need', state: 'need', needsAt: NOW - 8 * min, agent: pinWorker('SHOP-25'), report: { msg: PIN_UP.what }, wait: { id: 'w-shop25', gen: 1, kind: 'reply', first: NOW - 8 * min, deadline: NOW - 3 * min, up: PIN_UP } },
  'SHOP-24': { status: 'need', state: 'need', needsAt: NOW - 6 * min, agentIdle: undefined, agent: pinWorker('SHOP-24'), report: { msg: 'Which index for the email search box?' }, wait: { id: 'w-shop24', gen: 1, kind: 'reply', first: NOW - 6 * min, deadline: NOW - min, up: PIN_UP } },
}
const pinsDay = (s: Snapshot, stopped: boolean): Snapshot => ({
  ...s,
  places: s.places.map((p) => (p.id === P.shop && stopped ? { ...p, shepherdr: 'stopped' as const } : p)),
  tasks: s.tasks.map((t) => (PINS[t.id] ? { ...t, ...PINS[t.id] } : t)),
  needs: [...s.needs,
    { id: PIN_OWN, chat: P.shop, place: P.shop, at: PIN_OWN_MSG.at!, question: PIN_OWN_Q },
    { id: 'q-pay', chat: 'SHOP-14/worker', place: P.shop, task: 'SHOP-14', at: NOW - 2 * hour, question: PIN_PAY_Q },
    ...['SHOP-21', 'SHOP-25', 'SHOP-24'].map((id) => ({ id: 'attention', chat: `${id}/worker`, place: P.shop, task: id, at: NOW - 6 * min, text: PINS[id]!.report!.msg, assistantFirst: true as const }))],
})

// dmalis/shepherdr#799, ?case=landing: SHOP-21's landing decision waits and #shop's Shepherdr isn't running, so it is the
// person's (#883: past its deadline alone it would stay Shepherdr's, late): its card in #shop's tray carries the choices
// its Assistant had, each answering the task's wait itself (#883: never a draft to the stopped Assistant).
// ?case=landingup: the same decision handed up (shepherdr-task alert) before #shop's Shepherdr stopped: its hand-up card
// answers it the same way
export const LANDING_TYPED = { id: 'w-shop21l', q: 'Thumbnails on the product list: review isn’t fully green on 4c1d2e8 (1 finding left: a stale comment). Decide its landing.', choices: ['Merge', 'Merge and file a follow-up', 'One targeted fix'], first: NOW - 12 * min, deadline: NOW - 2 * min, landing: true as const }
const landingDay = (s: Snapshot, up = false): Snapshot => ({
  ...s,
  places: s.places.map((p) => (p.id === P.shop ? { ...p, shepherdr: 'stopped' as const } : p)),
  tasks: s.tasks.map((t) => (t.id === 'SHOP-21' ? { ...t, ...PINS['SHOP-21'], report: { msg: LANDING_TYPED.q }, typedAsk: LANDING_TYPED,
    wait: { id: LANDING_TYPED.id, gen: 1, kind: 'reply', first: LANDING_TYPED.first, deadline: LANDING_TYPED.deadline,
      ...(up ? { up: { at: NOW - 4 * min, what: 'Thumbnails on the product list: land it as is, with a follow-up, or after one fix?', why: 'One finding is left (a stale comment); its checks pass.', lead: LANDING_TYPED.id, choices: ['Merge', 'Fix the comment first'] } } : {}) } } as Task : t)),
  needs: [...s.needs, { id: 'attention', chat: 'SHOP-21/worker', place: P.shop, task: 'SHOP-21', at: NOW - 6 * min, text: LANDING_TYPED.q, assistantFirst: true as const }],
})

// #883's follow-up, ?case=landinggroup: ?case=landingup, and SHOP-15 waits at its own permission prompt on its screen
// (Waiting at a prompt, no card) while its record holds the same question (one hand-up over both, its wait paused under the prompt: outcome person).
// Needs you shows SHOP-15 under its prompt, so the landing row names SHOP-21 only.
export const LANDING_SIBLING = { id: 'w-shop15p', gen: 1, kind: 'reply', first: NOW - 12 * min, deadline: NOW - 2 * min, outcome: { how: 'person', at: NOW - 3 * min },
  up: { at: NOW - 4 * min, what: 'Thumbnails on the product list: land it as is, with a follow-up, or after one fix?', lead: LANDING_TYPED.id } }
const landingGroup = (s: Snapshot): Snapshot => ({
  ...s,
  tasks: s.tasks.map((t) => (t.id === 'SHOP-15' ? { ...t, status: 'need' as const, state: 'need' as const, needsAt: NOW - 3 * min, blocked: 'prompt' as const, wait: LANDING_SIBLING } as Task : t)),
  needs: [...s.needs, { id: 'p-shop15', chat: 'SHOP-15/worker', place: P.shop, task: 'SHOP-15', at: NOW - 3 * min, text: 'Wants to run a command: npm install sharp' }],
})

// #883, ?case=late: SHOP-30's worker asked its Assistant a decision 14 minutes ago (shepherdr-task ask) and it is still
// open, past its Late after (5 minutes): late, Shepherdr's still, never under Needs you. Its row says "Waiting for
// Shepherdr since …" with the question, in amber, and the stall view lists it with its cause. ?case=latestop: the same
// with #shop's Shepherdr stopped: then it is yours, and its row says Shepherdr isn't running
export const LATE_ASK = { id: 'w-shop30', q: 'Gift wrap: on for everyone, or behind a setting?', choices: ['On for everyone', 'Behind a setting'], first: NOW - 14 * min, deadline: NOW - 9 * min }
const lateDay = (s: Snapshot, stopped: boolean): Snapshot => ({
  ...s,
  places: s.places.map((p) => (p.id === P.shop && stopped ? { ...p, shepherdr: 'stopped' as const } : p)),
  tasks: [...s.tasks, task('SHOP-30', 'Gift wrap at checkout', P.shop, 'need', { started: NOW - 40 * min, needsAt: LATE_ASK.first, repo: 'branch', worktree: true,
    branch: 'task/gift-wrap-at-checkout', base: 'main', report: { msg: LATE_ASK.q, progress: 60 },
    wait: { id: LATE_ASK.id, gen: 1, kind: 'reply', first: LATE_ASK.first, deadline: LATE_ASK.deadline }, typedAsk: LATE_ASK } as Partial<Task>)],
  needs: [...s.needs, { id: 'attention', chat: 'SHOP-30/worker', place: P.shop, task: 'SHOP-30', at: LATE_ASK.first, text: LATE_ASK.q, assistantFirst: true as const }],
  stalls: { held: [], waits: [{ id: `|wait:${LATE_ASK.id}`, kind: 'waiting', what: 'Gift wrap at checkout', since: LATE_ASK.first, cause: LATE_ASK.q, task: 'SHOP-30', place: P.shop }] },
})

// dmalis/shepherdr#756, ?case=personask: #shop's Assistant asked two things with shepherdr-task alert --ask and kept
// answering its tasks: which way to take the checkout (its recommendation first), and one to answer in its own words
export const PERSON_ASKS: PersonAsk[] = [
  { id: 'pa-ship', q: 'Ship the new checkout today, or wait for the payment review?', place: P.shop, at: NOW - 34 * min,
    why: 'Its checks pass. The review of the card form is still open, and Friday’s sale starts tomorrow.',
    choices: ['Ship today, the review follows', 'Wait for the review', 'Ship it behind a switch'] },
  { id: 'pa-sku', q: 'Should product search also match SKUs?', place: P.shop, at: NOW - 12 * min, why: 'Search results show in about 80 ms now, down from 400. Matching SKUs adds about 10.' },
  // layer 10d part 6 (Feedback ba8f231713): a card that offers a Ready task's Accept in one tap (alert --ask --accept)
  { id: 'pa-merge', q: 'Faster product search is ready: merge it now?', place: P.shop, at: NOW - 4 * min,
    why: 'Its checks pass and its review found nothing. Search drops from 400 ms to 80.', accepts: { title: 'Faster product search' } },
  // answered while the space's Assistant wasn't running: kept for it, a quiet card (review of #756)
  { id: 'pa-kept', q: 'Publish the spring post on Monday or Tuesday?', place: P.blog, at: NOW - 50 * min, sent: { at: NOW - 6 * min, text: 'Tuesday, after the newsletter' } },
]
const personAskDay = (s: Snapshot): Snapshot => ({ ...s, personAsks: PERSON_ASKS })

// #928, ?case=settingask: #shop's Assistant asks the developer to change one of shop's settings (alert --ask --setting):
// the card names it with its value now and the one recommended, under Needs you
export const SETTING_ASK: PersonAsk = { id: 'pa-rounds', q: 'Three review rounds for shop?', place: P.shop, at: NOW - 9 * min,
  why: 'Two rounds let a checkout bug through twice this week; the third round caught both on a rerun.',
  setting: { key: 'tasks.review_rounds', label: 'Review rounds', value: 3, was: 2, valueWords: '3', wasWords: '2', project: 'shop', repo: '/Users/sam/dev/shop' } }
const settingAskDay = (s: Snapshot): Snapshot => ({ ...s, personAsks: [SETTING_ASK] })

// dmalis/shepherdr#1185, ?case=stableyes: Stable's held run asks for the developer's yes: one card in #shop under Needs
// you, the build, what it brings and the gates it passed
export const STABLE_CARD = { id: 'stable:0123456789abcdef', rev: '0123456789abcdef', tag: 'insiders-3.2.31-7', what: 'Move Stable up to insiders-3.2.31-7?', since: NOW - 14 * min, run: 'SYNC-12', folder: '/Users/sam/dev/shop',
  gates: ['Insiders ran it 52.4 h (asked 48 h)', 'The end-to-end run passed on it', 'Going back from it is proven'],
  brings: [{ n: 1184, title: 'Landing decisions keep through rebase' }, { n: 1181, title: 'Waits stay quiet when parked' }, { n: 1182, title: 'Messages reach the right Assistant' }, { n: null, title: 'A commit without a pull request' }] }
const stableYesDay = (s: Snapshot): Snapshot => ({ ...s, stableCard: STABLE_CARD })

// layer 11c, ?case=held: two commands the guard held for the developer, pinned in the tray (never chat rows): SHOP-15's
// worker's, which Copy command runs in its own folder and session, and #shop's Assistant's, kept cut, so no copy
const HELD_BODY = 'Only you may stop, restart, update or reconfigure the live Shepherdr. Recommended: run it only if you asked for exactly this; otherwise leave it.'
const heldDay = (s: Snapshot): Snapshot => ({ ...s, alerts: [
  { id: 'prompt:t21:5e1c0a', at: NOW - 6 * min, title: 'Bigger checkout button on phones · Run `hc server restart` yourself?', what: 'Run `hc server restart` yourself?', body: HELD_BODY,
    task: 'SHOP-15', chat: 'SHOP-15/worker', notify: true, prompt: true, command: 'hc server restart', session: 'shepherdr', folder: '/Users/sam/.local/share/shepherdr/worktrees/shop/bigger-checkout-button' },
  { id: 'prompt:t2:9b04d7', at: NOW - 3 * min, title: 'Assistant · Run `shepherdr update --channel insiders …` yourself?', what: 'Run `shepherdr update --channel insiders …` yourself?', body: HELD_BODY,
    place: P.shop, notify: true, prompt: true, command: `shepherdr update --channel insiders --notes '${'Release notes. '.repeat(40)}'`, session: 'shepherdr', folder: '/Users/sam/dev/shop', cut: true },
] })

// #965, ?case=waitingon: the developer's screenshot, as it shows now. Nothing is under Needs you. SHOP-31 is done and
// waits on Shepherdr for its later steps (quiet, since when). SHOP-32's landing request went to its idle Shepherdr, was
// sent once more and still no answer: Stalled, with that cause. GARD-4's sits behind unsent words in #garden's
// Shepherdr's message box: Stalled, naming them, and #garden's chat says "Held since …"
const WAIT_OF = (id: string, first: number, o: Record<string, unknown> = {}) => ({ id, gen: 1, kind: 'reply' as const, first, deadline: first + 10 * min, ...o })
const waitingOnDay = (s: Snapshot): Snapshot => {
  const rows: [string, string, string, string, number, Record<string, unknown>][] = [
    ['SHOP-31', 'Access step 1: sign-in table', P.shop, 'Done; waiting for steps 2-4', NOW - 20 * min, { statement: true }],
    ['SHOP-32', 'Release the queued fixes', P.shop, "Waiting for Shepherdr's decision", NOW - 41 * min, { check: { found: 'typed', since: NOW - 30 * min, retry: NOW - 29 * min, resent: NOW - 29 * min } }],
    ['GARD-4', 'Amazon two owner days', P.garden, "Waiting for Shepherdr's decision", NOW - 57 * min, { check: { found: 'developer-typing', since: NOW - 46 * min } }],
  ]
  return {
    ...s,
    places: s.places.map((p) => (p.id === P.garden ? { ...p, held: NOW - 46 * min } : p)),
    tasks: [...s.tasks, ...rows.map(([id, name, place, msg, first, w]) => task(id, name, place, 'need', { started: first - 30 * min, needsAt: first, report: { msg, progress: 100 },
      wait: WAIT_OF(`w-${id.toLowerCase()}`, first, w) } as Partial<Task>))],
    needs: [...s.needs, ...rows.map(([id, , place, msg, first]) => ({ id: 'attention', chat: `${id}/worker`, place, task: id, at: first, text: msg, assistantFirst: true as const }))],
  }
}

// Tasks grouped by who's up, ?case=whosup: the developer's "Working · 7", as Tasks › Now (All) groups it now. Three wait
// their turn to land behind another task, one is parked on a token only the developer can make (its Assistant said so:
// answer --waits-on developer), one holds for a Shepherdr fix being installed (--waits-on shepherdr), one is queued
// after another task, one the developer parked on purpose (--waits-on parked); the rest of the normal day keeps its own groups
const ANSWERED = (id: string, first: number, on: WaitsOn) => ({ ...WAIT_OF(id, first, {}), up: { at: first + min, what: on.what, lead: id, settled: first + min }, on })
const whosUpDay = (s: Snapshot): Snapshot => {
  const landing = (id: string, name: string, place: string, n: number, after: string) => task(id, name, place, 'work', { started: NOW - (60 + n * 10) * min, repo: 'branch', worktree: true, branch: `task/${id.toLowerCase()}`, base: 'main',
    landsAfter: true, agentIdle: true, agentGone: true, report: { msg: `Waits its turn to land: ${['2nd', '3rd', '4th'][n]} in line, after ${after}`, progress: 100 } } as Partial<Task>)
  const parked = (id: string, name: string, place: string, msg: string, first: number, on: WaitsOn) => task(id, name, place, 'need', { started: first - 40 * min, needsAt: first, report: { msg, progress: 95, paused: true },
    wait: ANSWERED(`w-${id.toLowerCase()}`, first, on) } as Partial<Task>)
  const rows = [
    landing('SHOP-41', 'Order history filters', P.shop, 0, 'Thumbnails on the product list'),
    landing('SHOP-42', 'Gift card balance page', P.shop, 1, 'Order history filters'),
    landing('SHOP-43', 'Shorter checkout emails', P.shop, 2, 'Gift card balance page'),
    parked('GARD-7', 'Deploy check and rollback', P.garden, 'Parked: waits on owner', NOW - 6 * hour, { whose: 'developer', what: 'Make a new Cloudflare API token with DNS edit, then reply here', at: NOW - 6 * hour + 2 * min }),
    parked('GARD-8', 'Fix the uninstall call flood', P.garden, 'Holding for Shepherdr fix', NOW - 70 * min, { whose: 'shepherdr', what: 'the uninstall fix, installed with the next merge', at: NOW - 68 * min }),
    task('SHOP-44', 'Saved carts across devices', P.shop, 'queued', { afterTitle: 'Order history filters' } as Partial<Task>),
    // parked by the developer on purpose ("Park it for now"; --waits-on parked): Paused, with what resumes it
    parked('GARD-9', 'Price drop alerts', P.garden, 'Parked for now', NOW - 3 * hour, { whose: 'parked', what: 'resumes when you say go after the sale', at: NOW - 3 * hour + min }),
  ]
  return { ...s, tasks: [...s.tasks, ...rows],
    needs: [...s.needs, ...rows.filter((t) => t.status === 'need').map((t) => ({ id: 'attention', chat: `${t.id}/worker`, place: t.place, task: t.id, at: t.needsAt!, text: t.report!.msg, assistantFirst: true as const }))] }
}

export function snapshot(mode:'normal' | 'empty' | 'down' | 'more' | 'long' | 'one' | 'five' | 'post' | 'ship' | 'machines' | 'handup' | 'triage' | 'drafts' | 'cards' | 'asks' | 'stalls' | 'gate' | 'law' | 'pins' | 'pinstop' | 'saves' | 'personask' | 'handupsent' | 'mainred' | 'mainfix' | 'landing' | 'landingup' | 'landinggroup' | 'insiders' | 'late' | 'latestop' | 'waitingon' | 'whosup' | 'unsent' | 'marks' | 'settingask' | 'stableyes' | 'held' | 'stablemoves' | 'settings' = 'normal'): Snapshot {
  if (mode === 'settings') return settingsDay(snapshot('normal'))  // dmalis/shepherdr#995
  if (mode === 'marks') return marksDay(snapshot('normal'))  // core rebuild layer 12
  if (mode === 'late' || mode === 'latestop') return lateDay(snapshot('normal'), mode === 'latestop')  // #883
  if (mode === 'waitingon') return waitingOnDay(snapshot('normal'))  // #965
  if (mode === 'whosup') return whosUpDay(snapshot('normal'))  // Tasks grouped by who's up
  if (mode === 'insiders') return insidersDay(snapshot('normal'))  // dmalis/shepherdr#848
  // #848 phase 2: Stable with Insiders beside it, the developer having lowered the hours: Settings › About's two rows
  if (mode === 'stablemoves') return { ...snapshot('normal'), stableMoves: { hours: 24, hoursFrom: 'From Everywhere', e2e: true, e2eFrom: 'Default', card: true, cardFrom: 'Default' } }
  if (mode === 'landing' || mode === 'landingup') return landingDay(snapshot('normal'), mode === 'landingup')  // dmalis/shepherdr#799, #883
  if (mode === 'landinggroup') return landingGroup(landingDay(snapshot('normal'), true))  // #883's follow-up
  if (mode === 'personask') return personAskDay(snapshot('normal'))  // dmalis/shepherdr#756
  if (mode === 'settingask') return settingAskDay(snapshot('normal'))  // #928
  if (mode === 'stableyes') return stableYesDay(snapshot('normal'))  // dmalis/shepherdr#1185
  if (mode === 'held') return heldDay(snapshot('normal'))  // layer 11c
  if (mode === 'pins' || mode === 'pinstop') return pinsDay(snapshot('normal'), mode === 'pinstop')
  if (mode === 'asks') return asksDay(snapshot('normal'))
  if (mode === 'stalls') return stallsDay(snapshot('normal'))
  if (mode === 'law') return lawDay(snapshot('normal'))   // dmalis/shepherdr#617
  if (mode === 'mainred' || mode === 'mainfix') return mainRedDay(snapshot('normal'), mode === 'mainfix')   // dmalis/shepherdr#730, #934
  if (mode === 'triage') return triageDay(snapshot('normal'))
  if (mode === 'drafts') return draftsDay(snapshot('triage'))
  if (mode === 'cards') return cardsDay(snapshot('drafts'))
  if (mode === 'handupsent') return handUpSentDay(snapshot('handup'))   // dmalis/shepherdr#731
  if (mode === 'long') return longDay(snapshot('normal'))
  if (mode === 'one') return oneMachine(snapshot('normal'))
  if (mode === 'five') return fiveMachines(snapshot('normal'))
  const empty = mode === 'empty'
  const down = mode === 'down'
  return {
    demo: true,
    terminalTransport: 'core',
    name: 'Shepherdr',
    host: 'mac-mini',
    user: 'Sam',
    everything: EV,
    // two spaces called shop, in other folders on other machines, and one deep folder (SHEP-302); a space at the root (SHEP-316)
    places: [place(EV, 'home', 'mac-mini', at('/Users/sam', '~', { home: true })), place(P.shop, 'shop', 'mac-mini', at('/Users/sam/dev/shop', undefined, { git: 'main' })), place(P.blog, 'blog', 'mac-mini', at('/Users/sam/dev/blog')), place(P.notes, 'notes', 'mac-mini', at('/Users/sam/notes', undefined, { emoji: '📝' })), place(P.docs, 'docs', 'mac-mini', at('/Users/sam/dev/clients/northwind/website-redesign-2026/docs')), place(P.garden, 'garden-app', 'vm', at('/home/sam/dev/garden-app')), place(P.vmShop, 'shop', 'vm', at('/home/sam/clients/acme/shop')), place(P.vmRoot, 'root', 'vm', at('/')),
      // SHEP-342: an archived space for the machines' filter, a machine with one space and one with none
      place(P.oldSite, 'old-site', 'mac-mini', at('/Users/sam/dev/old-site', undefined, { archived: true })), place(P.studioSite, 'site', 'studio', at('/Users/sam/dev/site')),
      // SHEP-354: a space with a long name, for the Tasks filter's width
      place(P.vmPortal, 'customer-portal-and-billing-redesign', 'vm', at('/home/sam/clients/northwind/portal')),
      // SHEP-429: every other machine's home space, its first row as ~; pi has nothing else
      place('p:mac-mini:tilde', 'home', 'mac-mini', at('/Users/sam', '~', { home: true, unnamed: true })), place('p:vm:home', 'home', 'vm', at('/home/sam', '~', { home: true, unnamed: true })), place('p:studio:home', 'home', 'studio', at('/Users/sam', '~', { home: true, unnamed: true })), place('p:pi:home', 'home', 'pi', at('/home/sam', '~', { home: true, unnamed: true }))],
    // two groups and spaces in no group on one machine (fork patch #31: a loose space can be dragged above or between them)
    sections: [{ id: 's:store', name: 'Store', machine: 'mac-mini', spaces: [P.shop, P.blog] }, { id: 's:writing', name: 'Writing', machine: 'mac-mini', spaces: [P.docs] }],
    // #1560: blog's and garden-app's Assistants said something you haven't read: their rows are bold until opened
    last: empty ? {} : { [P.blog]: 3, [P.garden]: 2, [P.shop]: 5, [P.vmRoot]: 2 },
    read: empty ? {} : { [P.blog]: 2, [P.garden]: 1, [P.shop]: 5, [P.vmRoot]: 1 },
    machines: [
      { id: 'm:mac-mini', machine: 'mac-mini', name: 'mac-mini', status: 'idle', here: true, limits: noUsage, ...facts['mac-mini'], health: { meters: [{ name: 'CPU', pct: 34, detail: '', level: 'ok' }, { name: 'Memory', pct: 71, detail: '', level: 'ok' }, { name: 'Disk', pct: 58, detail: '', level: 'ok' }], herdr: true, working: 5, held: 0, at: '' } },
      { id: 'm:vm', machine: 'vm', name: 'vm', status: down ? 'off' : 'idle', ...(down ? { unreachableSince: '14:02' } : {}), limits: noUsage, ...(mode === 'machines' ? outOfFileSlots(facts.vm) : facts.vm), health: { meters: [{ name: 'CPU', pct: 12, detail: '', level: 'ok' }, { name: 'Memory', pct: 40, detail: '', level: 'ok' }, { name: 'Disk', pct: mode === 'machines' ? 100 : empty ? 40 : 91, detail: '', level: 'over' }], herdr: true, working: 2, held: 0, at: '' } },
      { id: 'm:studio', machine: 'studio', name: 'studio', status: 'idle', ...facts.studio, health: { meters: [{ name: 'CPU', pct: 18, detail: '', level: 'ok' }, { name: 'Memory', pct: 44, detail: '', level: 'ok' }, { name: 'Disk', pct: 4, detail: '', level: 'ok' }], herdr: true, working: 1, held: 0, at: '' } },
      // #107: pi can't be reached (Settings › Machines shows one of each: fine, needs attention, can't reach)
      { id: 'm:pi', machine: 'pi', name: 'pi', status: 'off', unreachableSince: 'Tue 9:12' },
    ],
    tasks: empty ? [] : tasks.map((t) => {
      const settings = t.agent && chats[t.agent.chat]?.agent
      // dmalis/shepherdr#132 slice 10: ?case=more has a second task in #shop waiting at a prompt, so the two fold into one banner
      if (mode === 'more' && t.id === 'SHOP-21') t = { ...t, blocked: 'prompt' }
      // dmalis/shepherdr#616: ?case=more has SHOP-12 held for a change to the vision file, its card showing the pair
      if (mode === 'more' && t.id === 'SHOP-12') t = { ...t, waitsWhy: 'Waits for your Accept: it changes the project’s vision file.', visionHeld: { head: '3f9c2a17d84b6e05c1a9f2d7b3e8064c5a1d9e72', base: 'b71e04d9c3a6f2580e4d1b9a7c3f6e2d08a5b417' } }
      // fork Needs you 6b: ?case=handup has Shepherdr's hand-up (EV-13, with choices, one question holding EV-14 too) and
      // a wait whose Ask me after time passed (SHOP-21)
      if (mode === 'handup' && HANDUP[t.id]) t = { ...t, ...HANDUP[t.id] }
      return t.agent && settings ? { ...t, agent: { ...t.agent, settings } } : t
    }).concat(mode === 'more' ? [ON_HOLD, ON_HOLD_2] : []),
    automations: empty ? {} : automations,
    artifacts: empty ? [] : artifacts,
    asks: {},
    // what waits on you with a card, as the service lists it (Needs you 1/6: a tap on a count scrolls to its card)
    needs: empty ? [] : [
      { id: 'q-docs', chat: 'DOCS-3/worker', place: P.docs, task: 'DOCS-3', at: NOW - 4 * min, question: docsQ().at(-1)!.question! },
      { id: 'q-spam', chat: 'studio:SITE-5/worker', place: P.studioSite, task: 'studio:SITE-5', at: NOW - 7 * min, question: spamQ().at(-1)!.question! },
      { id: 'q-labels', chat: 'vm:ACME-10/worker', place: P.vmShop, task: 'vm:ACME-10', at: NOW - 2 * min, question: labelsQ().at(-1)!.question! },
      // fork Needs you 5/6: EV-13 went quiet waiting for a reply: its space's Shepherdr answers first (With Shepherdr)
      { id: 'attention', chat: 'EV-13/worker', place: EV, task: 'EV-13', at: NOW - 20 * min, text: 'Should locked levels show?', assistantFirst: true },
      ...(mode === 'handup' ? [
        { id: 'attention', chat: 'EV-14/worker', place: EV, task: 'EV-14', at: NOW - 6 * min, text: 'Should locked levels count in the cart?', assistantFirst: true as const },
        { id: 'attention', chat: 'SHOP-21/worker', place: P.shop, task: 'SHOP-21', at: NOW - 9 * min, text: 'Checks fail on the image test', assistantFirst: true as const },
      ] : []),
    ],
    // #1547: each machine's start limits, as the service's Machines section keeps them
    settings: [{ name: 'Machines', rows: [...limitRows('local', {}), ...limitRows('vm', { start_memory: '70%', start_disk: 'Off' }), ...limitRows('studio', {}), ...LEFTOVER_DEMO] },
      // Settings › Secrets: every kept secret by name and where, a machine's own too (#1560)
      { name: 'Secrets', level: 'all', rows: [], vault: [
        { name: 'GITHUB_TOKEN', at: NOW - 9 * day, scope: 'everywhere', machine: null, space: null, where: 'Everywhere' },
        { name: 'DEPLOY_KEY', at: NOW - 3 * day, scope: 'machine', machine: 'vm', space: null, where: 'vm' },
        { name: 'STRIPE_KEY', at: NOW - 2 * day, scope: 'space', machine: null, space: P.shop, where: 'Space shop' },
      ] }],
    config,
    // the bell's list (fork #37): what the push alerts said this week, some read, some still waiting
    inbox: empty ? [] : inbox,
    feedback: empty ? { rows: [], found: 0, off: false } : mode === 'post' ? feedbackPost : mode === 'ship' ? feedbackShip : mode === 'machines' ? feedbackMachines : mode === 'gate' ? feedbackGate : feedback,
    // dmalis/shepherdr#599: ?case=saves, a save the service couldn't make, alone on the line
    warnings: empty ? [] : mode === 'saves' ? [{ id: 'save:settings:1', kind: 'save', text: 'Settings: not saved · last saved Mon 1:58pm' }] : down ? [{ id: 'm:vm', kind: 'machine', text: "Can't reach vm · last seen 14:02" }] : [{ id: 'u:elevenlabs', kind: 'usage', text: "You've used 76% of your ElevenLabs plan" }, { id: 'm:vm', kind: 'machine', text: 'vm: disk nearly full' }, ...(mode === 'more' ? [{ id: 'm:mini', kind: 'machine' as const, text: 'mac-mini: memory nearly full' }] : [])],
    screens: empty ? {} : {
      'task:SHOP-17': { b: { url: 'https://billing.example.com/login' }, d: { of: 'mac-mini', own: false, busy: 'Bigger checkout button on phones' }, active: true, driver: 'agent', hands: { what: 'Enter the sign-in code' } },
      'task:SHOP-15': { b: { url: 'http://localhost:3000/checkout' }, d: { of: 'mac-mini', own: false }, active: true, driver: 'agent' },
      'task:vm:GARDEN-3': { d: { of: 'vm', own: true }, active: true, driver: 'agent' },
      'machine:mac-mini': { d: { of: 'mac-mini', own: false, busy: 'Bigger checkout button on phones' } },
    },
    off: [...DEMO_OFF],
  }
}

let n = 0
const a = (text: string, x: Partial<Message> = {}): Message => ({ id: `m${++n}`, who: 'agent', text, ...x })
const me = (text: string, x: Partial<Message> = {}): Message => ({ id: `m${++n}`, who: 'you', text, ...x })
const did = (at: number, rows: [string, string, string][], summary?: string): Message => ({ id: `m${++n}`, who: 'agent', activity: { id: `a${n}`, at, end: at + 1000, steps: rows.length, ...(summary ? { summary } : {}), rows: rows.map(([kind, text, x], i) => ({ key: `${n}:${i}`, kind: kind as 'run', text, steps: ['s'], ...(x.startsWith('+') ? { added: Number(x.slice(1).split(' ')[0]), removed: Number((x.split('−')[1] ?? '0')) || undefined } : {}) })) } })
const ask = (id: string, title: string, by: { ref: string; title: string; chat: string } | undefined, choices: string[], x: Record<string, unknown> = {}): Message => ({ id: `ask:${id}`, who: 'agent', question: { id, title, kind: 'Question', choices: choices.map((label) => ({ label })), to: '', ...(by ? { by } : {}), ...x } })

// a task's brief, its chat's first message (SHEP-330): what the shop's Assistant wrote, its Settings folded away
const SETTINGS = ['Review: off', 'Merge: on its own when checks pass', 'Proof: before and after screenshots', 'Agent: claude, model opus, effort high']
const brief = (title: string, text: string, state: 'waiting' | 'sent' | 'read', at?: number): Message => ({ id: `m${++n}`, who: 'you', text, ...(at ? { at } : {}), taskBrief: { title, text, settings: SETTINGS, from: 'Assistant', state } })
const LONG_BRIEF = [
  "On phones the checkout button is small and sits right under the total, so people tap the total instead. Make it easy to hit.",
  '',
  "Sam's words: \"On my phone I keep missing the pay button. Make it big, the whole width, like other shops do.\"",
  '',
  'Do:',
  '- On screens under 640 px wide, the checkout button spans the full width, 48 px tall, with 16 px around it.',
  '- Keep it where it is on larger screens.',
  '- The button keeps its colour and its words ("Pay now").',
  '- Check the cart page and the one-page checkout; both use the same button.',
  '- Tests: the button is full width at 390 px and unchanged at 1280 px.',
  '- Proof: before and after screenshots on a phone and a laptop.',
  '',
  'Stay inside this change. Do not touch the payment code.',
].join('\n')

const byPay = { ref: 'SHOP-14', title: 'Switch payment provider', chat: 'SHOP-14/worker' }
const byPhoto = { ref: 'GARDEN-4', title: 'Photo upload', chat: 'vm:GARDEN-4/worker' }
/** a message between agents (SHEP-368): one quiet row, in the sender's chat ("to") and the receiver's ("from") */
const relay = (dir: 'to' | 'from', name: string, text: string, at: number, x: Partial<NonNullable<Message['relay']>> = {}): Message =>
  ({ id: `m${++n}`, who: dir === 'to' ? 'agent' : 'you', text, at, brief: { label: `Message ${dir} ${name}` }, relay: { dir, name, ...x } })
const LONG_NOTE = 'The supplier quotes are in. Short version: the second supplier is cheapest per unit but ships in six weeks; the first ships in one.\n\n' +
  'Before the checkout change merges, can you check whether the bigger button still fits the order summary on the smallest phones? The last change pushed the total below the fold on a 360 px screen, and people missed it.\n\n' +
  'Nothing else needs you today. I will tell you here when the quotes task is ready.'
/** an MCP Apps view in a task's chat: its call (web/demo/serve.ts serves it) */
/** the plugins the demo's service has off, as its snapshot and /api/me both say (the page reloads when the two differ,
 *  web/src/kernel.ts): the layer switches off by default (service/next.ts PLUGINS), settlement among them */
export const DEMO_OFF: readonly string[] = ['settlement']

export const VIEW_ID = 'abcdef0123456789abcd'
const chat = (key: string, messages: Message[], agent: Chat['agent'], x: Partial<Chat> = {}): Chat => ({ key, messages, cli: agent?.kind ?? 'claude', top: true, agent, ...x })
const sonnet = { kind: 'claude', model: 'sonnet', modelLabel: 'Sonnet 5.5', effort: 'medium' }
const opus = { kind: 'claude', model: 'opus', modelLabel: 'Opus 5.5', effort: 'high', speed: 'fast' }
// a newer Codex is out: the chat shows Update Codex (plugins/chat/update.tsx)
const gpt = { kind: 'codex', model: 'gpt-6.2-sol', modelLabel: 'GPT-6.2 Sol', effort: 'xhigh', speed: 'ultrafast', update: '0.172.0' }
const payQ = () => [a("Which provider should I switch to, Stripe or Adyen? I'd go with Stripe."), ask('q-pay', '', undefined, ['Stripe', 'Adyen'])]
const docsQ = () => [a('The install steps are rewritten for the new installer. Which install command should the guide show first?'), ask('q-docs', '', undefined, ['The one-line script', 'Homebrew'])]
const spamQ = () => [a('The filter needs a library that scores messages for spam.'), ask('q-spam', 'Run a command', undefined, ['Allow once', 'Decline'], { command: 'npm install spamscore' })]
const labelsQ = () => [a('Printing needs the label script to reach the printer.'), ask('q-labels', 'Run a command', undefined, ['Allow once', 'Decline'], { command: 'npm run labels:print' })]
const permQ = (by?: typeof byPhoto) => [a('I need an image library to resize the photos.'), ask('q-pil', 'Run a command', by, ['Allow once', 'Decline'], { command: 'pip install pillow' })]

export const chats: Record<string, Chat> = Object.fromEntries(
  [
    chat(EV, [
      a('Morning, Sam. Watering reminders is still in progress. Three things are ready for you:', { at: today(7, 30), suggests: ['Show me what needs me'] }),
      me('', { at: today(9, 11), file: { name: 'supplier-quotes-november.pdf', path: '/demo/supplier-quotes-november.pdf' } }),
      // #56: a picture you sent while it worked (one only in the agent's log), as itself; a tap opens it full size
      me('The checkout on my phone, the button is tiny', { at: today(9, 11) }),
      me('', { at: today(9, 11), file: { name: 'Image.png', path: '/demo/sent-checkout.jpg', alt: 'Image' } }),
      me('Nice. Add a task to make the checkout button bigger on phones.', { at: today(9, 12), reactions: [{ emoji: '👀', by: 'them' }] }),
      a('Added Bigger checkout button on phones to #shop and started it.', { at: today(9, 12), reactions: [{ emoji: '🎉', by: 'me' }] }),
      did(today(9, 12), [['run', 'shepherdr-task add', '"Bigger checkout button on phones"'], ['run', 'shepherdr-task start', '"Bigger checkout button on phones"']]),
      a("I'll tell you here when it's ready.", { at: today(9, 13), reactions: [{ emoji: '👍', by: 'me' }] }),
      // a heads-up its CLI wrote, and a recap when you came back (Recaps)
      { id: `m${++n}`, who: 'agent', at: today(9, 13), recap: 'heads', text: 'Compacted while idle, before the prompt cache expired' },
      { id: `m${++n}`, who: 'agent', at: today(9, 13), recap: 'recap', text: 'The bigger checkout button is being built in #shop and the watering reminders are still in progress. Two tasks wait on you: pick Stripe or Adyen, and allow the photo library.' },
      relay('to', '#root on vm', 'Can you check the disk on the vm? A task there said it is nearly full.', today(9, 14), { how: 'assistant', state: 'delivered' }),
      // "Chat: say what each thing is": a schedule's run whose title reads like news, its news row, a picked mention and the agent's link to it
      { id: `m${++n}`, who: 'agent', at: today(9, 15), news: { task: 'EV-21', ref: 'EV-21', mark: 'other', what: 'installed', text: 'the newest main is live; its health check passed.' } },
      me('What did [@Install merged](task:EV-21) put on?', { at: today(9, 16) }),
      a('[@Install merged](task:EV-21) installed the newest main: the merged Trust card tip is live.', { at: today(9, 16) }),
      me('Did it check the payment one too?', { at: today(9, 17), reply: { text: 'Install merged', task: 'EV-21' } }),
      relay('from', '#shop', LONG_NOTE, today(9, 20), { files: ['supplier-quotes-november.pdf'] }),
      relay('to', '#garden-app on vm', 'The photo task waits on a library. Pillow is fine to install.', today(9, 22), { how: 'assistant', state: 'waiting', why: 'the person is writing to it' }),
      relay('to', 'Assistant on studio', 'Is the site build green again?', today(9, 23), { how: 'assistant', state: 'failed', why: "studio can't be reached" }),
      // dmalis/shepherdr#114: a wait the Assistant handles is the quiet grey tier; only a question card or a permission says Needs you
      { id: `m${++n}`, who: 'agent', news: { task: 'EV-13', ref: 'EV-13', event: 'waiting', needs: 'reply', mark: 'needs', what: 'waiting', text: 'Should locked levels show?' } },
      // dmalis/shepherdr#799: a long ask the Assistant settles is one line with its gist; its words and choices open under it
      { id: `m${++n}`, who: 'agent', news: { task: 'SHOP-25', ref: 'SHOP-25', event: 'waiting', needs: 'reply', mark: 'needs', what: 'waiting', text: '"Search suggestions as you type": review isn\'t fully green on 4c1d2e8 (2 findings left: a test name, a stale comment). Decide its landing: merge, merge and file a follow-up, or one targeted fix. · Choices: Merge / Merge and file a follow-up / One targeted fix' } },
      { id: `m${++n}`, who: 'agent', news: { task: 'SHOP-14', ref: 'SHOP-14', event: 'needs-you', needs: 'asks', mark: 'needs', what: 'needs the person', text: "Which provider should I switch to, Stripe or Adyen? I'd go with Stripe." } },
      ask('q-pay', '', byPay, ['Stripe', 'Adyen'], { other: true }),
      { id: `m${++n}`, who: 'agent', news: { task: 'vm:GARDEN-4', ref: 'GARDEN-4', event: 'needs-you', needs: 'asks', mark: 'needs', what: 'needs the person', text: 'I need an image library to resize the photos.' } },
      ask('q-pil', 'Run a command', byPhoto, ['Allow once', 'Decline'], { command: 'pip install pillow' }),
      // a working task's row with its time left, then how its asks closed: the same line twice shows once
      { id: `m${++n}`, who: 'agent', news: { task: 'SHOP-15', ref: 'SHOP-15', mark: 'other', what: 'blocked', text: 'Waiting at a prompt' } },
      { id: `m${++n}`, who: 'agent', ended: 'Task · Bigger checkout button on phones · Run: npm test · Allowed in the chat' },
      { id: `m${++n}`, who: 'agent', ended: 'Task · Bigger checkout button on phones · Run: npm test · Allowed in the chat' },
      a('Dependency check started on its schedule in #shop. It found 3 packages behind and is updating them.', { id: 'm-dep' }),
      me('And the sale plan, APP/?artifact=a-plan, still good?'),
      // #1560: pictures the chat can't show here, and an artifact on its way
      a('', { images: 3 }),
      // #56: a picture still in its CLI's queue: no picture there yet, and the line says when it shows
      me('And this one', { waiting: true, waitsFor: 'queue' }),
      me('', { images: 1, waiting: true, waitsFor: 'queue' }),
      a('', { publishing: true }),
      // a reply that quotes a long message, with a short answer: the quote truncates inside the bubble (SHEP-353)
      me('Use /ui to fix', { reply: { id: 'm-dep', text: 'Dependency check started on its schedule in #shop. It found 3 packages behind and is updating them. Supercalifragilisticexpialidociouslylongwordwithoutanybreaks', who: 'agent' }, reactions: [{ emoji: '👍', by: 'them' }] }),
      me('Pinned to https://example.com/releases/2026/november/checkout-redesign-final-final-v2-with-the-bigger-button and Pneumonoultramicroscopicsilicovolcanoconiosis too', { reactions: [{ emoji: '🎉', by: 'both' }] }),
      a('Noted: https://example.com/releases/2026/november/checkout-redesign-final-final-v2-with-the-bigger-button is the one, and Pneumonoultramicroscopicsilicovolcanoconiosis stays.', { reactions: [{ emoji: '👍', by: 'me' }] }),
      // a wide table (#1442): readable columns that scroll sideways in their box on a phone, never one letter wide
      a('The broken links I found:\n\n| # | Page | Old link | New link | Status | Redirect | Last edited | Owner | Next step |\n|---|---|---|---|---|---|---|---|---|\n| 1 | November recipes roundup | `/2025/11/recipes` | `/archive/2025/november-recipes` | Broken (404) | Missing | 3 weeks ago | Sam | Add a permanent redirect and update the sidebar link |\n| 2 | Shop | `/shop/old` | `/shop` | Moved | 301 | today | Alex | None |'),
      // a report with its own shape (UI 12): headings that step down, code at the chat's code size with a Copy, a table that fits
      a('# Archive links fixed\n\n## What changed\n\nThe archive link now reads the month from the post, so `/archive/undefined` is gone.\n\n### Where\n\n```ts\nexport const archiveLink = (d: Date) => `/archive/${d.getFullYear()}/${String(d.getMonth() + 1).padStart(2, \'0\')}`\n```\n\n#### Checked\n\n| Test | Result |\n|---|---|\n| archive | 3 pass |\n| links | 12 pass |'),
      // links to the app itself, as `shepherdr-artifact link` prints them: they open in the app (SHEP-339)
      a('The quotes are compared: [Supplier quotes compared](APP/?artifact=a-quotes). Its task: [Compare supplier quotes](APP/?task=NOTES-4). The [shop space](APP/?place=p:mac-mini:shop). The suppliers\' own site: [example.com](https://example.com/), the sheet: [`quotes/compare.csv`](https://example.com/compare.csv).', { suggests: ['Show me what needs me', 'Start the Adyen paperwork anyway, just in case', 'status?'] }),
    ], sonnet),
    chat(P.shop, [relay('from', 'Everything', LONG_NOTE, today(9, 20) - 2 * min), relay('to', 'Everything', LONG_NOTE, today(9, 20), { how: 'assistant', state: 'delivered' }),
      relay('to', 'Bigger checkout button on phones', 'Keep the total above the fold on a 360 px screen too.', today(9, 25), { how: 'reply', state: 'delivered' }),
      relay('from', 'Bigger checkout button on phones', 'Done: the total stays above the fold at 360 px. Screenshot in my chat.', today(9, 40)),
      relay('to', 'Faster product search', 'Fix what keeps its pull request from merging.', today(9, 41), { how: 'fix', state: 'waiting', why: 'its agent stopped; it goes to its next one' }),
      // a question you answered and one withdrawn: each settled to its quiet line (the decision card, slice 1)
      ask('q-name', 'Call the button “Pay now” or “Checkout”?', undefined, ['Pay now', 'Checkout'], { sent: 0 }), ask('q-coupon', 'Keep the old coupon field?', undefined, ['Keep it', 'Remove it'], { closed: 'Withdrawn: its agent found the answer in the design notes' }),
      a('I made a mock-up of the new checkout. Have a look.'), { id: `m${++n}`, who: 'agent', artifact: { id: 'a-mock', v: 2 } }, a('Started SHOP-15, added from Everything.'), { id: `m${++n}`, who: 'agent', news: { task: 'SHOP-14', ref: 'SHOP-14', event: 'needs-you', needs: 'asks', mark: 'needs', what: 'needs the person', text: "Which provider should I switch to, Stripe or Adyen? I'd go with Stripe." } }, ask('q-pay', '', byPay, ['Stripe', 'Adyen']), a('SHOP-16 started on its schedule in #shop. It found 3 packages behind and is updating them.', { suggest: 'How is the checkout button going?' })], sonnet),
    // working, nothing written yet: the working sign alone (SHEP-313)
    chat(P.blog, [a('To see it yourself, run this in the blog folder:\n\n```\nbun run dev\n```'), me('!git status --short', { command: { state: 'done', out: ' M web/src/archive.ts\n?? drafts/november.md' } }), me('!bun test archive', { command: { state: 'failed', out: 'archive.test.ts:\n✗ links to every month [4.21ms]\n  Expected: "/archive/2026/11"\n  Received: "/archive/undefined"\n\n 0 pass\n 1 fail' } }), me('The link to the archive is broken too. Can you fix it?', { reactions: [{ emoji: '👍', by: 'both' }] })], sonnet, { working: true, doing: "Running python3 - <<'EOF' p='web/src/archive.ts'" }),
    // dmalis/shepherdr#670: #notes' Shepherdr asked the day before and nobody answered in the app for 24 hours, so
    // Claude Code took it back to its terminal: the card opens it, and its one line says why
    chat(P.notes, [ask('scr-t60-1', 'Claude Code is waiting for an answer', undefined, ['Sort by topic (Recommended) · One folder per topic, the newest notes first', 'Sort by month · One folder per month, as the files were written', 'Leave them as they are'], {
      press: true, noNote: true, screen: "Last year's notes are 412 files in one folder. How should I sort them?",
      onlyTerminal: 'This waited 24 hours for an answer in the app, so now only its terminal can answer it.' })], sonnet),
    // dmalis/shepherdr#51: bubbles that point at a list a few messages up show which message they answer, and a tapped
    // one goes as a reply to it
    chat(P.docs, [
      a("Here's what I'd change in the docs:\n\n1. Add the Everything hint to Getting started\n2. Shorten the install page\n3. Fix the broken links in the FAQ\n4. Rewrite the Settings page\n\nThe first three are quick. The fourth is a bigger job.", { at: today(10, 2) }),
      me('What would the Everything hint say?', { at: today(10, 4) }),
      a('One line under the sidebar\'s Everything row: "Your chats with every space, in one place." Should I start on them?', { at: today(10, 5), suggests: ['Yes, do those three', 'Do all four', 'status?'] }),
    ], sonnet),
    chat(P.garden, [a('GARDEN-3 is in progress, about 20 minutes left.'), { id: `m${++n}`, who: 'agent', news: { task: 'vm:GARDEN-4', ref: 'GARDEN-4', event: 'needs-you', needs: 'asks', mark: 'needs', what: 'needs the person', text: 'I need an image library to resize the photos.' } }, ask('q-pil', 'Run a command', byPhoto, ['Allow once', 'Decline'], { command: 'pip install pillow' })], gpt),
    chat('SHOP-14/worker', [a('I compared both for the shop. Stripe is already used for your invoices. Adyen gets cheaper above 50k a month but needs two weeks of paperwork.'), ...payQ().map((x, i) => (i ? x : { ...x, suggests: ['Go with Stripe', 'Compare the fees again'] }))], opus),
    // dmalis/shepherdr#730: ?case=more's On hold task, after its hand-in
    chat('SHOP-26/worker', [a('Partial refunds are in: one item, or an amount you type. The reviewer passed round 1; my fix for its note about rounding wasn’t reviewed again.', { at: NOW - 12 * min })], opus),
    // said after it handed in (#1475): its Ready card still comes last
    // dmalis/shepherdr#42: its hand-in, read as the service reads it, and its two reviewers that finished
    chat('SHOP-21/worker', [a('Starting on the thumbnails.', { at: NOW - 50 * min }), ((h) => a(h?.text ?? SHOP21_HANDIN, { at: NOW - 10 * min, ...(h ? { suggests: h.suggests } : {}) }))(plainSuggests(SHOP21_HANDIN))], opus, {
      jobs: [
        { id: 'c:shop-21-review', kind: 'child', title: 'Reviewer · Codex', at: NOW - 30 * min, ended: NOW - 22 * min, status: 'done', role: 'reviewer', cli: 'codex' },
        { id: 'c:shop-21-review-2', kind: 'child', title: 'Reviewer · Codex', at: NOW - 18 * min, ended: NOW - 12 * min, status: 'done', role: 'reviewer', cli: 'codex' },
      ] }),
    chat('SHOP-12/worker', [a('Search is done. I added an index and cached the top queries.', { at: NOW - 8 * hour - min }), { id: `m${++n}`, who: 'agent', at: NOW - 8 * hour, app: { id: VIEW_ID, server: process.env.SHEPHERDR_DEMO_VIEW_SERVER ?? 'workbench', tool: 'show' } }, me('Does it still find misspelled names?', { at: NOW - hour }), a('Yes: the fuzzy match runs before the cache. I added a test for it.', { at: NOW - hour + 2 * min, suggests: ['Looks good, merge it', 'Show me the diff', 'status?'] })], opus),
    // never-stalls 2(b): its reviewer, the worker's child, asks: the card names it by the reviewer's own labels and
    // opens the reviewer's terminal
    chat('BLOG-12/worker', [ask('scr-t43-1', 'A reviewer of Add an RSS feed asks to trust this folder', undefined, ['Yes, I trust this folder', 'No, exit'], { press: true, noNote: true, terminalChat: 't:t43',
      onlyTerminal: 'Only you can trust a folder, in its terminal: Shepherdr never does it for you.',
      // its task folder is a worktree of the blog repo: the card's tip trusts the repo once (service/trust-tip.ts)
      trust: { cli: 'Claude Code', folder: '/Users/sam/.local/share/shepherdr/worktrees/blog/add-an-rss-feed', matched: '/Users/sam/.local/share/shepherdr/worktrees/blog/add-an-rss-feed', waits: "Claude Code won't start in /Users/sam/.local/share/shepherdr/worktrees/blog/add-an-rss-feed until you trust this folder.", allows: "Trusting it lets the folder's project settings and hooks run.",
        tip: { key: 'mac-mini:claude:/Users/sam/dev/blog', machine: 'mac-mini', folder: '/Users/sam/dev/blog', lead: "Trust this repo once, so its next tasks don't ask:", command: 'cd /Users/sam/dev/blog && claude', then: 'answer “Yes, I trust this folder”, then type /exit.', covers: 'Its task folders are worktrees of it, so trusting it covers them.' } } })], opus, {
      jobs: [{ id: 'c:blog-12-review', kind: 'child', title: 'Reviewer · Claude Code', at: NOW - 3 * min, chat: 't:t43', status: 'needs', role: 'reviewer', cli: 'claude' }] }),
    chat('BLOG-10/worker', [a('Fixed it straight in the blog folder, as this space is set up.')], opus),
    chat('NOTES-4/worker', [a('I read the three quotes in your notes folder and wrote up a comparison.')], opus),
    chat('DOCS-3/worker', docsQ(), opus),
    chat('studio:SITE-5/worker', spamQ(), opus),
    chat('vm:ACME-10/worker', labelsQ(), gpt),
    chat('studio:SITE-6/worker', [a('The banner is one short line now, with Accept and Refuse side by side.')], opus),
    chat('vm:ROOT-3/worker', [a('The export writes a CSV per day. One test failed on the date format; fixing it.')], opus),
    chat(P.vmRoot, [a('Started Order export as CSV.'), a('Its checks failed on one test. It is fixing it, nothing for you yet.')], sonnet),
    chat('vm:GARDEN-4/worker',permQ().map((x, i) => (i ? x : { ...x, suggests: ['Allow it once'] })), opus),
    chat('SHOP-17/worker', [a("I'm downloading October's invoices. The billing portal sent a sign-in code to your phone, so I need you for this one step.")], opus),
    chat('SHOP-15/worker', [brief('Bigger checkout button on phones', LONG_BRIEF, 'read', NOW - 10 * min), a('Started. Making the checkout button full width on phones.'), relay('from', 'Assistant', 'Keep the total above the fold on a 360 px screen too.', NOW - 9 * min), did(NOW - 8 * min, [['read', 'Read checkout.css', ''], ['edit', 'Edit checkout.css', '+6 −2'], ['run', 'Run bun test', 'passed'], ['edit', 'Edit checkout.test.ts', '+12']], 'Ran 4 commands · edited 2 files'), relay('to', 'Assistant', 'Done: the total stays above the fold at 360 px. Screenshot in my chat.', NOW - 2 * min, { how: 'hc', state: 'delivered' }), a('Changing the button now. About 10 minutes left.', { suggest: 'Show me a screenshot when it is done' })], opus, { working: true, doing: "Running python3 - <<'EOF' p='web/checkout.css'", live: { id: 'live', at: NOW, rows: [], steps: 0 },
      // what it left running in the background, over its box (chat/jobs.tsx)
      jobs: [
        { id: 'b:dev', kind: 'shell', title: 'Dev server for the checkout page', at: NOW - 23 * min, command: 'bun run dev --port 5173', stop: true, more: 'output' },
        { id: 'b:watch', kind: 'monitor', title: 'Watch the checkout tests', at: NOW - 6 * min, command: 'bun test --watch checkout', stop: true, more: 'output' },
        { id: 'c:shop-15-review', kind: 'child', title: 'shop-15-review', at: NOW - 4 * min, chat: 'SHOP-16/worker', status: 'working', role: 'reviewer', cli: 'claude' },
      ] }),
    // its agent just started: the brief sent, not taken in yet, and words for it starting
    chat('SHOP-19/worker', [brief('Product page reviews', 'Show the three newest reviews under each product, with their stars. A product with none says "No reviews yet."', 'sent', NOW - min)], opus),
    // queued: no agent yet, its brief waits to be sent
    chat('BLOG-9/worker', [brief('Dark mode for code blocks', 'Adds a dark theme to the code blocks on the blog. It follows the reader\'s system setting; no switch on the page.', 'waiting')], undefined),
    chat('SHOP-16/worker', [a('Updating three packages. None are breaking changes.')], opus, { working: true, live: { id: 'live', at: NOW, rows: [], steps: 0 }, doing: 'Updating 3 packages' }),
    chat('vm:GARDEN-3/worker', [a('Reminders are built. Writing the tests now, about 20 minutes left.')], gpt, { working: true, live: { id: 'live', at: NOW, rows: [], steps: 0 }, doing: 'Writing tests' }),
  ].map((c) => [c.key, c]),
)
void byPay
void byPhoto

// New space's folder list: each machine's home, recent folders and folders (/api/newspace, /api/folders). A folder
// marked * is a git repo; one not listed has no subfolders. On ?case=down the vm can't be reached.
const HOMES: Record<string, string> = { 'mac-mini': '/Users/sam', vm: '/home/sam', studio: '/Users/sam', pi: '/home/sam' }
const TREES: Record<string, Record<string, string[]>> = {
  'mac-mini': {
    '/': ['Applications', 'Library', 'Users', 'opt'],
    '/Users': ['sam', 'Shared'],
    '/Users/sam': ['Desktop', 'dev', 'Documents', 'Downloads', 'notes', 'Pictures'],
    '/Users/sam/dev': ['blog*', 'docs*', 'landing-page*', 'old-site*', 'portfolio*', 'recipes*', 'shop*', 'shop-admin*', 'shipping-labels', 'sketches'],
    '/Users/sam/dev/shop': ['api', 'design', 'scripts', 'web'],
    '/Users/sam/Documents': ['Invoices', 'Taxes 2026'],
  },
  vm: {
    '/': ['etc', 'home', 'srv', 'var'],
    '/home/sam': ['clients', 'dev', 'backups'],
    '/home/sam/dev': ['garden-app*', 'scrapers', 'tools*'],
    '/home/sam/clients': ['acme'],
    '/home/sam/clients/acme': ['shop*', 'customer-portal-and-billing-redesign*'],
  },
}
// shop, blog, notes and the vm's shop and garden-app have their spaces already, so they aren't offered
const RECENT: Record<string, string[]> = { 'mac-mini': ['/Users/sam/dev/shop', '/Users/sam/dev/recipes', '/Users/sam/dev/blog', '/Users/sam/dev/portfolio', '/Users/sam/notes'], vm: ['/home/sam/dev/garden-app', '/home/sam/clients/acme/customer-portal-and-billing-redesign', '/home/sam/clients/acme/shop'] }

/** what /api/newspace answers for a machine; null: it can't be reached */
export function newSpaceInfo(machine: string, down = false) {
  const home = HOMES[machine]
  if (!home || (down && machine === 'vm')) return null
  return { home, recent: RECENT[machine] ?? [], start: home }
}

/** what /api/folders answers for a folder on a machine (its subfolders from home as ~) */
export function foldersOf(machine: string, path: string) {
  const home = HOMES[machine] ?? '/home/sam'
  // as typed ("~/dev/shop/"): no trailing /, and a relative one from home
  const full = path === '~' ? home : path.startsWith('~/') ? home + path.slice(1) : path.startsWith('/') ? path : `${home}/${path}`
  const abs = full.replace(/\/+$/, '') || '/'
  const tilde = (p: string) => (p === home ? '~' : p.startsWith(home + '/') ? `~${p.slice(home.length)}` : p)
  const tree = TREES[machine] ?? {}
  const there = abs in tree || Object.entries(tree).some(([d, ks]) => ks.some((k) => `${d === '/' ? '' : d}/${k.replace(/\*$/, '')}` === abs))
  const kids = there ? tree[abs] ?? [] : null
  const entries = (kids ?? []).map((k) => { const name = k.replace(/\*$/, ''); return { name, path: tilde(`${abs === '/' ? '' : abs}/${name}`), repo: k.endsWith('*') } })
  // the git repo it is in: the nearest folder up from it marked *
  let repo: string | null = null
  for (let d = abs; d !== '/' && !repo; d = d.replace(/\/[^/]+$/, '') || '/') {
    const up = d.replace(/\/[^/]+$/, '') || '/', name = d.slice(d.lastIndexOf('/') + 1)
    if (tree[up]?.includes(`${name}*`)) repo = tilde(d)
  }
  return { path: tilde(abs), exists: !!kids, dir: !!kids, repo, entries }
}

/** dmalis/shepherdr#848, `?case=insiders`: the day as Shepherdr Insiders shows it: its chip, its name, and #shop (a
 *  project that runs on Stable) with "This project runs on Stable" in its message box's place */
function insidersDay(snap: Snapshot): Snapshot {
  return { ...snap, channel: { name: 'insiders', label: 'Insiders' }, places: snap.places.map((p) => (p.id === P.shop ? { ...p, elsewhere: 'Stable' } : p)) }
}
