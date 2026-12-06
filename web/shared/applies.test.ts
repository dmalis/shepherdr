import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { BUILT_IN, SLOW_NONE_MIN, SLOW_OVER_MIN, argvPick, assistantLands, mergeDecides, mergeHold, repoApplies, taskApplies } from './applies.ts'
import { ASK_AFTER_DEFAULT } from './ask-after.ts'
import { GROUP_ROWS } from './task-groups.ts'
import type { TaskSettingFacts } from './types.ts'

// dmalis/shepherdr#602, What applies here: the rows' sources, timings and holds, and the seams they rely on. A failure in
// the last two tests means upstream moved something the view reads.
const root = join(import.meta.dir, '../..')
const read = (p: string) => readFileSync(join(root, p), 'utf8')
const byId = (rows: { id: string }[]) => Object.fromEntries(rows.map((r) => [r.id, r])) as any
const layers = (project: object = {}, everywhere: object = {}, legacy: object = {}) => ({ everywhere, legacy, project })
const t0 = { status: 'work' as const }

test('a project row: the most specific level, a default value set by hand keeps its source, null inherits', () => {
  const r = byId(repoApplies(layers({ tasks: { merge: null, review_rounds: 0, decides: 'person' } }, { tasks: { merge: 'checks', review_rounds: 2, ask_after: 5 } })))
  expect([r.merge.value, r.merge.from]).toEqual(['On its own when checks pass', 'everywhere'])
  expect([r.review.value, r.review.from]).toEqual(['Off', 'project'])
  // values set on purpose: still theirs (#603: Approvals' Ask me, once the default)
  expect([r.decides.value, r.decides.from, r.ask_after.value, r.ask_after.from]).toEqual(['Ask me', 'project', '5 minutes', 'everywhere'])
  // nothing set anywhere
  expect([r.must_fix.value, r.must_fix.from, r.agent.value, r.agent.from, r.base.from]).toEqual(['Major and up', 'default', 'Claude Code', 'default', 'default'])
})

test('#730 slice 4: Reviewers comes from the more specific of its two keys, One as much as Two', () => {
  const two = { tasks: { review_rounds: 1 }, reviewer: { agents: ['claude', 'codex'] } }
  const one = byId(repoApplies(layers({ reviewer: { agents: [] } }, two)))
  expect([one.review.value, one.review.from]).toEqual(['One', 'project'])
  const both = byId(repoApplies(layers({}, two)))
  expect([both.review.value, both.review.from]).toEqual(['Two side by side', 'everywhere'])
  const off = byId(repoApplies(layers({ tasks: { review_rounds: 0 } }, two)))
  expect([off.review.value, off.review.from]).toEqual(['Off', 'project'])
})

test('rounds: a cap its brief set, one set by hand, one kept from the project, and added ones', () => {
  const project = repoApplies(layers({ tasks: { review_rounds: 2 } }))
  const capped = byId(taskApplies(project, { repo: '/r', set: { review_rounds: 7 }, briefRounds: 7, brief: { on: true, by: 'task', rounds: 7, roundsBy: 'task' } }, t0))
  expect(capped.rounds).toMatchObject({ value: '7 rounds', from: 'task', kept: true, when: 'brief', usual: '2 rounds', note: 'Its brief set it, before settings decided' })
  const byHand = byId(taskApplies(project, { repo: '/r', set: { review_rounds: 7 }, brief: { on: true, by: 'repo', rounds: 2, roundsBy: 'repo' } }, t0))
  expect(byHand.rounds).toMatchObject({ value: '7 rounds', from: 'task', when: 'round', usual: '2 rounds' })
  expect(byHand.rounds.kept).toBeUndefined()
  const added = byId(taskApplies(project, { repo: '/r', brief: { on: true, by: 'repo', rounds: 2, roundsBy: 'repo' }, roundsAdded: 1 }, t0))
  expect(added.rounds).toMatchObject({ value: '3 rounds', from: 'project', kept: true, note: '1 added before Shepherdr kept who added it' })
})

test('the task agent: a restart reuses its launch unless its pick was edited after it; a queued one keeps its choice', () => {
  const project = repoApplies(layers({ worker: { agent: 'codex', model: 'gpt-5' } }))
  const launched = { agent: 'claude', model: 'opus', effort: 'high' }
  const same = byId(taskApplies(project, { repo: '/r', launched, launchedAt: 100, mode: 'worktree' }, t0))
  expect(same.agent).toMatchObject({ value: 'Claude Code · opus · high', from: 'unknown', kept: true, usual: 'Codex · gpt-5', note: 'A restart starts it the same way' })
  expect(same.agent.pending).toBeUndefined()
  // an own pick edited after its start: the next start takes it, never credited to the running agent
  const edited = byId(taskApplies(project, { repo: '/r', launched, launchedAt: 100, ownAgent: { effort: 'low' }, pickAt: 200 }, t0))
  expect(edited.agent).toMatchObject({ value: 'Claude Code · opus · high', from: 'unknown', pending: 'Next start: Codex · gpt-5 · low' })
  const queued = byId(taskApplies(project, { repo: '/r', queued: { agent: 'claude' } }, t0))
  expect(queued.agent).toMatchObject({ value: 'Claude Code', from: 'unknown', kept: true, when: 'queued', usual: 'Codex · gpt-5' })
  expect(queued.agent.pending).toBeUndefined()
})

test('the reviewer its brief kept runs every round; its own later pick waits for its next brief', () => {
  const project = repoApplies(layers({ tasks: { review_rounds: 1 }, reviewer: { agent: 'codex' } }))
  const r = byId(taskApplies(project, { repo: '/r', reviewerKept: { agent: 'claude', model: 'opus' }, reviewer: { agent: 'codex' } }, t0))
  expect(r.reviewer).toMatchObject({ value: 'Claude Code · opus', from: 'unknown', kept: true, pending: 'Its own pick, from its next brief: Codex' })
})

test('dmalis/shepherdr#601: a Reviewer its brief couldn’t apply says so in its row, kept, own or the project’s', () => {
  const project = repoApplies(layers({ tasks: { review_rounds: 1 }, reviewer: { agent: 'codex' } }))
  const said = 'Reviewer: asked for Codex, runs on Claude Code instead, because Codex isn’t signed in here.'
  const t = { ...t0, reviewerNotice: said }
  const kept = byId(taskApplies(project, { repo: '/r', reviewerKept: { agent: 'claude' } }, t))
  expect(kept.reviewer).toMatchObject({ value: 'Claude Code', kept: true, notApplied: said })
  expect(byId(taskApplies(project, { repo: '/r', reviewer: { agent: 'codex' } }, t)).reviewer).toMatchObject({ from: 'task', notApplied: said })
  expect(byId(taskApplies(project, { repo: '/r' }, t)).reviewer).toMatchObject({ value: 'Codex', from: 'project', notApplied: said })
  // it applied: nothing said; review off: no Reviewer row at all
  expect(byId(taskApplies(project, { repo: '/r', reviewerKept: { agent: 'codex' } }, t0)).reviewer.notApplied).toBeUndefined()
  expect(byId(taskApplies(project, { repo: '/r', set: { review: 'off' } }, t)).reviewer).toBeUndefined()
})

test('Final check, a task started before #730 only: off outside its own worktree or without reviewer records; an older stamp', () => {
  const project = repoApplies(layers({ tasks: { review_rounds: 1, final_check: true } }))
  // a project has no Final check row any more: its tasks go by the landing switches
  expect(byId(project).final_check).toBeUndefined()
  const brief = { on: true, by: 'repo', finalCheck: true, finalCheckBy: 'repo' }
  const here = byId(taskApplies(project, { repo: '/r', mode: 'here', brief }, t0))
  expect(here.final_check).toMatchObject({ label: 'Final check', value: 'Off', note: 'Set to On, but it needs a task in its own worktree' })
  const off = byId(taskApplies(project, { repo: '/r', mode: 'worktree', records: false, brief }, t0))
  expect(off.final_check).toMatchObject({ value: 'Off', note: 'Set to On. It needs reviewer records, which are off for it' })
  const on = byId(taskApplies(project, { repo: '/r', mode: 'worktree', brief }, t0))
  expect(on.final_check).toMatchObject({ value: 'On', from: 'project', kept: true })
  const old = byId(taskApplies(project, { repo: '/r', mode: 'worktree', finalKept: { on: false } }, t0))
  expect(old.final_check).toMatchObject({ value: 'Off', from: 'unknown', kept: true })
  // a new task: no Final check, its kept landing switches instead
  const kept = { notGreen: 'ask' as const, notGreenBy: 'repo', askFirst: ['billing'], askFirstBy: 'all' }
  const fresh = byId(taskApplies(project, { repo: '/r', mode: 'worktree', brief: { on: true, by: 'repo' }, landingKept: kept }, t0))
  expect(fresh.final_check).toBeUndefined()
  expect(fresh.not_green).toMatchObject({ value: 'Ask me', from: 'project', kept: true })
  expect(fresh.ask_first).toMatchObject({ value: 'billing, and ban risk', from: 'everywhere', kept: true })
})

test('#730: Ban risk, a project’s and what a task kept; while the Assistant decides it, Ask me first for leaves it out', () => {
  const none = byId(repoApplies(layers({ tasks: { review_rounds: 1, ask_first_for: ['billing'] } })))
  // #603: My Assistant decides (Prototype's) is the default
  expect(none.ban_risk).toMatchObject({ label: 'Ban risk', value: 'My Assistant decides', from: 'default', when: 'brief' })
  expect(none.ask_first.value).toBe('billing')
  const ask = byId(repoApplies(layers({ tasks: { review_rounds: 1, ban_risk: 'ask', ask_first_for: ['billing'] } })))
  expect(ask.ban_risk).toMatchObject({ label: 'Ban risk', value: 'Ask me', from: 'project', when: 'brief' })
  expect(ask.ask_first.value).toBe('billing, and ban risk')
  const set = repoApplies(layers({ tasks: { review_rounds: 1, ban_risk: 'decides', ask_first_for: ['billing'] } }))
  expect(byId(set).ban_risk).toMatchObject({ value: 'My Assistant decides', from: 'project' })
  expect(byId(set).ask_first.value).toBe('billing')
  expect(byId(repoApplies(layers({ tasks: { ban_risk: 'decides' } }))).ask_first.value).toBe('Nothing')
  expect(byId(repoApplies(layers({ tasks: { ban_risk: 'sometimes' } }))).ban_risk.from).toBe('default')
  // a task keeps its brief's; a brief from before the switch keeps Ask me, as landing.ban_risk does (#801)
  const kept = { notGreen: 'decides' as const, askFirst: ['billing'], banRisk: 'ask' as const, banRiskBy: 'all' }
  const k = byId(taskApplies(set, { repo: '/r', brief: { on: true }, landingKept: kept }, t0))
  expect(k.ban_risk).toMatchObject({ value: 'Ask me', from: 'everywhere', kept: true, usual: 'My Assistant decides' })
  expect(k.ask_first.value).toBe('billing, and ban risk')
  const older = byId(taskApplies(set, { repo: '/r', brief: { on: true }, landingKept: { notGreen: 'decides', askFirst: [] } }, t0))
  expect(older.ban_risk).toMatchObject({ value: 'Ask me', from: 'default', kept: true })
  expect(older.ask_first.value).toBe('Only ban risk')
  expect(GROUP_ROWS.find(([g]) => g === 'landing')![1]).toEqual(['merge', 'main_breaks', 'land_up_to_date', 'ask_first', 'ban_risk', 'vision_changes'])
})

test('#801: Ban risk Off, a project’s and what a task kept: Ask me first for lists only the person’s items', () => {
  const set = repoApplies(layers({ tasks: { review_rounds: 1, ban_risk: 'off', ask_first_for: ['billing'] } }))
  expect(byId(set).ban_risk).toMatchObject({ value: 'Off', from: 'project' })
  expect(byId(set).ask_first.value).toBe('billing')
  expect(byId(repoApplies(layers({ tasks: { ban_risk: 'off' } }))).ask_first.value).toBe('Nothing')
  // a task kept Off at its brief; a brief from before the switch still waits on ban risk (Ask me), whatever the
  // project says now, and says so
  const k = byId(taskApplies(repoApplies(layers({ tasks: {} })), { repo: '/r', brief: { on: true }, landingKept: { notGreen: 'decides', askFirst: ['billing'], banRisk: 'off', banRiskBy: 'repo' } }, t0))
  expect(k.ban_risk).toMatchObject({ value: 'Off', from: 'project', kept: true })
  expect(k.ask_first.value).toBe('billing')
  const older = byId(taskApplies(set, { repo: '/r', brief: { on: true }, landingKept: { notGreen: 'decides', askFirst: [] } }, t0))
  expect(older.ban_risk).toMatchObject({ value: 'Ask me', from: 'default', kept: true })
  expect(older.ask_first.value).toBe('Only ban risk')
})

test('#730: the landing switches, a project’s and what a task kept; a task started before has no Ask me first', () => {
  const none = byId(repoApplies(layers({ tasks: { review_rounds: 1 } })))
  expect(none.not_green).toMatchObject({ value: 'Shepherdr decides', from: 'default', when: 'brief' })
  expect(none.ask_first).toMatchObject({ value: 'Nothing', from: 'default' })   // #603: Ban risk's default is My Assistant decides
  const set = repoApplies(layers({ tasks: { review_rounds: 1, review_not_green: 'merge', ban_risk: 'ask', ask_first_for: ['billing', 'Billing', ' public  API '] } }))
  expect(byId(set).not_green).toMatchObject({ value: 'Merge anyway', from: 'project' })
  expect(byId(set).ask_first).toMatchObject({ value: 'billing, public API, and ban risk', from: 'project' })
  // a value it doesn't know is the default's
  expect(byId(repoApplies(layers({ tasks: { review_not_green: 'sometimes' } }))).not_green.from).toBe('default')
  // not briefed yet: the project's; started before: no Ask me first row
  expect(byId(taskApplies(set, { repo: '/r' }, t0)).ask_first.value).toBe('billing, public API, and ban risk')
  expect(byId(taskApplies(set, { repo: '/r', brief: { on: true, finalCheck: false } }, t0)).ask_first).toBeUndefined()
  // On hold: what holds its merge
  expect(mergeHold({ repo: '/r', onHold: 'On hold: its Assistant couldn’t decide its landing' }, t0)).toBe('On hold: its Assistant couldn’t decide its landing')
})

test('what history doesn’t say stays not recorded: Who decides, checkout, a base a setting gave', () => {
  const project = repoApplies(layers({ tasks: { review_rounds: 1, decides: 'assistant', base: 'dev' } }))
  const old = byId(taskApplies(project, { repo: '/r', launched: { agent: 'claude' }, mode: 'worktree', base: 'dev', baseSet: true, baseBy: 'space' }, t0))
  expect(old.decides).toMatchObject({ value: 'Ask me', from: 'unknown', kept: true })   // its brief said you, whatever the default is now
  expect(old.checkout).toMatchObject({ value: 'Its own worktree', from: 'unknown', kept: true })
  expect(old.base).toMatchObject({ value: 'dev', from: 'unknown', kept: true, when: 'added' })
  const kept = byId(taskApplies(project, { repo: '/r', decidesKept: { value: 'assistant', by: 'repo' } }, t0))
  expect(kept.decides).toMatchObject({ value: 'Auto', from: 'project', kept: true })
  // a base no one set: the folder's branch when its worktree was made
  const unpinned = byId(taskApplies(repoApplies(layers()), { repo: '/r', mode: 'worktree', base: 'main' }, t0))
  expect(unpinned.base).toMatchObject({ value: 'main, the folder’s branch then', from: 'default', kept: true, when: 'worktree' })
})

test('Merge: its choice kept from ready beside what holds it; the chosen value beside proof; a cause not recorded', () => {
  const project = repoApplies(layers({ tasks: { merge: 'auto' } }))
  expect(byId(taskApplies(project, { repo: '/r', mode: 'worktree', holds: { proof: true } }, t0)).merge).toMatchObject({ value: 'On its own when checks pass', from: 'project', hold: 'Waiting for proof' })
  const ready = byId(taskApplies(project, { repo: '/r', mode: 'worktree', autoMerge: 'checks', mergeWait: 'In GitHub’s merge queue' }, t0))
  // its saved source isn't recorded, so today's is named (dmalis/shepherdr#640)
  expect(ready.merge).toMatchObject({ value: 'On its own when checks pass', from: 'unknown', kept: true, usual: 'On its own when checks pass, from This project', hold: 'In GitHub’s merge queue' })
  expect(mergeHold({ repo: '/r', holds: { risk: true } }, t0)).toContain('risky')
  expect(mergeHold({ repo: '/r' }, { ...t0, checksWait: { line: 'Waiting for GitHub’s checks' } as any })).toBe('Waiting for GitHub’s checks')
  // merging by itself with nothing recorded about why it still waits (an issue line GitHub doesn't show yet, say)
  expect(mergeHold({ repo: '/r', mergeWait: 'Merges once its checks pass' }, t0)).toBe('Waiting to merge by itself; what it waits on isn’t recorded')
  expect(mergeHold({ repo: '/r', holds: { proof: true } }, { status: 'done' })).toBeUndefined()
})

test('Late after: an open wait keeps its own time; whose it is, as Needs you projects it (late is never yours: #883)', () => {
  const project = repoApplies(layers({ tasks: { ask_after: 15 } }))
  const first = new Date(2026, 10, 30, 9, 0).getTime(), deadline = first + 5 * 60_000
  const wait = { id: 'w', gen: 1, kind: 'reply' as const, first, deadline }
  const open = byId(taskApplies(project, { repo: '/r' }, { ...t0, wait }, { owner: 'shepherdr', deadline }, first + 60_000)).ask_after
  expect(open).toMatchObject({ value: '5 minutes', from: 'unknown', kept: true, usual: '15 minutes' })
  const hhmm = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' }).format(deadline)
  expect(open.hold).toBe(`Late at ${hhmm} if Shepherdr hasn't settled it`)
  expect(open.note).toBe("It's yours only when Shepherdr hands it to you or isn't running.")
  // past it: late, still Shepherdr's
  expect(byId(taskApplies(project, { repo: '/r' }, { ...t0, wait }, { owner: 'shepherdr', deadline, late: true }, deadline + 60_000)).ask_after.hold).toBe(`Late since ${hhmm}`)
  // the projection's owner wins over the record's deadline: no Shepherdr in its space makes it yours at once
  expect(byId(taskApplies(project, { repo: '/r' }, { ...t0, wait }, { owner: 'you', up: 'no-shepherdr', deadline }, first + 60_000)).ask_after.hold).toBe('Yours now: no Shepherdr runs in its space')
  const up = { at: first, what: 'x', lead: 'w' } as any
  expect(byId(taskApplies(project, { repo: '/r' }, { ...t0, wait: { ...wait, up } }, { owner: 'you', up: 'asked' }, first)).ask_after.hold).toBe('Shepherdr handed it to you')
  const settled = byId(taskApplies(project, { repo: '/r' }, { ...t0, wait: { ...wait, up: { ...up, settled: first } } }, { owner: 'shepherdr' }, deadline + 1)).ask_after
  expect([settled.hold, settled.note]).toEqual([undefined, 'Answered, so its time no longer counts'])
  expect(byId(taskApplies(project, { repo: '/r' }, { ...t0, wait: { ...wait, statement: true } }, { owner: 'shepherdr' }, deadline + 1)).ask_after.hold).toBeUndefined()
  // and it is the sheet's: the wait action that holds this task, from the snapshot's projection
  const sheet = read('web/src/applies-sheet.tsx')
  expect(sheet).toContain("attentionOf(snap).actions.find((a) => a.kind === 'wait' && holds(a, task.id))")
})

test('review round 2: what shepherdr-task resolves, where the sheet once guessed', () => {
  // an explicit 0 rounds sets its brief's cap aside: the project's count (settings.py show)
  const two = repoApplies(layers({ tasks: { review_rounds: 2 } }))
  const zero = byId(taskApplies(two, { repo: '/r', set: { review: 'on', review_rounds: 0 }, brief: { on: true, by: 'task', rounds: 7, roundsBy: 'task' } }, t0))
  expect(zero.rounds.value).toBe('2 rounds')
  // an older start command, set aside by its own model (worker_argv); kept with none of its own
  const old = repoApplies(layers({}, { worker: { argv: ['codex', '-m', 'gpt-5'] } }))
  expect(byId(taskApplies(old, { repo: '/r', ownAgent: { model: 'sonnet' } }, t0)).agent).toMatchObject({ value: 'Claude Code · sonnet', from: 'task' })
  expect(byId(taskApplies(old, { repo: '/r', ownAgent: { speedOrPerm: true } }, t0)).agent.value).toBe('Claude Code')
  expect(byId(taskApplies(old, { repo: '/r' }, t0)).agent.value).toBe('Codex · gpt-5')
  // a reviewer model of its own keeps the project's CLI and effort (reviewer_pick), before and after its brief
  const rvp = repoApplies(layers({ tasks: { review_rounds: 2 }, reviewer: { agent: 'codex', model: 'gpt-5', effort: 'high' } }))
  expect(byId(taskApplies(rvp, { repo: '/r', reviewer: { model: 'gpt-5.5' } }, t0)).reviewer.value).toBe('Codex · gpt-5.5 · high')
  expect(byId(taskApplies(rvp, { repo: '/r', reviewer: { model: 'gpt-5.5' }, reviewerKept: { agent: 'codex', model: 'gpt-5', effort: 'high' } }, t0)).reviewer.pending)
    .toBe('Its own pick, from its next brief: Codex · gpt-5.5 · high')
  // ready and the person's: its saved line, not today's setting
  const now = repoApplies(layers({ tasks: { merge: 'auto' } }))
  const ask = byId(taskApplies(now, { repo: '/r', mode: 'worktree', handedIn: true }, { status: 'ready', waitsWhy: 'Waits for you to merge it: in this repo, tasks merge only when you say so.' })).merge
  expect(ask).toMatchObject({ value: 'Ask the developer first', from: 'project', kept: true, usual: 'On its own when checks pass' })
  const proof = byId(taskApplies(now, { repo: '/r', mode: 'worktree', handedIn: true, holds: { proof: true } }, { status: 'ready', waitsWhy: 'x' })).merge
  expect(proof).toMatchObject({ value: 'On its own when checks pass', from: 'unknown', hold: 'Waiting for proof' })
  const local = byId(taskApplies(now, { repo: '/r', mode: 'worktree', handedIn: true }, { status: 'ready', waitsWhy: 'Waits for you to close it.' })).merge
  expect(local).toMatchObject({ value: 'Waits for you', note: 'What it was set to when it said ready isn’t recorded' })
  expect(mergeHold({ repo: '/r', needsApproval: true }, { status: 'ready' })).toBe('Needs an approval on GitHub')
  expect(mergeHold({ repo: '/r', backWhy: 'its pull request doesn’t name its issue on GitHub yet' }, t0)).toBe('Back at work: its pull request doesn’t name its issue on GitHub yet')
  // a base moved since: not "when it was added"
  const wt = byId(taskApplies(two, { repo: '/r', mode: 'worktree', base: 'main', baseSet: true, baseMoved: true }, t0))
  expect([wt.base.when, wt.base.from]).toEqual(['moved', 'unknown'])
  // a folder its task list says has no git: in the folder itself, no base
  const plain = byId(repoApplies(layers(), { plain: true }))
  expect([plain.checkout.value, plain.base]).toEqual(['In the folder itself', undefined])
})

test('final check: the source a saved line names, its own speed, and timings the record can’t tell', () => {
  // the saved line names where its Merge came from; today's value beside it, Herdr's default after a Reset too
  const ready = { status: 'ready' as const }
  const said = (line: string, project = repoApplies(layers({ tasks: { merge: 'auto' } }))) =>
    byId(taskApplies(project, { repo: '/r', mode: 'worktree', handedIn: true }, { ...ready, waitsWhy: line })).merge
  expect(said('Waits for you to merge it: in every space, tasks merge only when you say so.')).toMatchObject({ value: 'Ask the developer first', from: 'everywhere', usual: 'On its own when checks pass, from This project' })
  expect(said('Waits for you to merge it: on this machine, tasks merge only when you say so.').from).toBe('legacy')
  // dmalis/shepherdr#882: waiting on its Assistant's landing decision (landing.py MERGE_UNBOUND) is Your Assistant decides
  const unbound = said("Waits for its Assistant's landing decision: Merge is Your Assistant decides, and no decision of its speaks for this commit and its base.", repoApplies(layers()))
  expect([unbound.value, unbound.from, unbound.kept]).toEqual(['Your Assistant decides', 'unknown', true])
  // a ban-risk flag its Assistant decides (landing.py BAN_UNBOUND, "Fix the uninstall call flood"): its Assistant's
  // wait, never the developer's Accept, and it says nothing of Merge, which stays as it was set
  const ban = "Waits for its Assistant's landing decision: its reviewer flagged a possible ban risk (Ban risk: My Assistant decides), and no decision of its speaks for this commit."
  expect([assistantLands(ban), mergeDecides(ban), mergeDecides("Waits for its Assistant's landing decision: Merge is Your Assistant decides, and no decision of its speaks for this commit and its base.")]).toEqual([true, false, true])
  // whom it waits on, Shepherdr: never "Waits for you", nor Merge's Your Assistant decides it wasn't set to
  expect(said(ban, repoApplies(layers())).value).toBe('Waiting on Shepherdr')
  // and waiting for its checks first (landing.py WAITING_FOR_CHECKS)
  expect(said('Waiting for checks: its Assistant decides its landing once they finish.', repoApplies(layers())).value).toBe('Your Assistant decides')
  expect(said('Waits for you to merge it: this task was set to merge only when you say so.').from).toBe('task')
  expect(said('Waits for you to close it: it has nothing to merge, and by default tasks finish only when you say so.').from).toBe('default')
  const reset = said('Waits for you to merge it: in this repo, tasks merge only when you say so.', repoApplies(layers({ tasks: { merge: null } }, { tasks: { merge: 'checks' } })))
  expect([reset.from, reset.usual]).toEqual(['project', 'On its own when checks pass, from Everywhere'])
  // a Reset to Herdr's own default: the same value, its source beside it; a kept on-its-own merge with today's default
  // #603: Shepherdr's Merge default is On its own when checks pass
  const toDefault = said('Waits for you to merge it: in this repo, tasks merge only when you say so.', repoApplies(layers()))
  expect([toDefault.value, toDefault.usual]).toEqual(['Ask the developer first', 'On its own when checks pass, from Default'])
  const checks = byId(taskApplies(repoApplies(layers()), { repo: '/r', mode: 'worktree', autoMerge: 'checks' }, t0)).merge
  expect([checks.value, checks.usual]).toEqual(['On its own when checks pass', 'On its own when checks pass, from Default'])   // #603: the same value as today's default, its source beside it
  // handed in under When all checks pass (Proof held it), then the project Reset: today's default beside it
  const heldThenReset = byId(taskApplies(repoApplies(layers()), { repo: '/r', mode: 'worktree', handedIn: true, holds: { proof: true } }, ready)).merge
  expect([heldThenReset.value, heldThenReset.usual]).toEqual(['On its own when checks pass', 'On its own when checks pass, from Default'])   // #603
  // a Fast launch whose own speed went back to Standard after it: its restart starts Standard (argv_speed)
  const fastLaunch = { repo: '/r', launched: argvPick(['claude', '--model', 'opus', '--settings', '{"fastMode": true}'])!, launchedAt: 1, pickAt: 2 }
  expect(fastLaunch.launched.fast).toBe(true)
  const slower = byId(taskApplies(repoApplies(layers({ worker: { agent: 'claude', model: 'opus' } })), { ...fastLaunch, ownAgent: { speed: 'regular', speedOrPerm: true } }, t0)).agent
  expect([slower.value, slower.pending]).toEqual(['Claude Code · opus · Fast', 'Next start: Claude Code · opus · Standard'])
  expect(argvPick(['codex', '-c', 'service_tier="priority"'])?.fast).toBe(true)
  expect(argvPick(['codex', '-c', 'service_tier="default"'])?.fast).toBe(false)
  // the --flag=value form too, as argv_speed splits it
  expect(argvPick(['claude', '--settings={"fastMode":true}'])?.fast).toBe(true)
  expect(argvPick(['claude', '--settings={"fastMode":false}'])?.fast).toBe(false)
  expect(argvPick(['codex', '--config=service_tier=ultrafast'])?.fast).toBe('ultrafast')
  expect(argvPick(['claude', '--model', 'opus'])?.fast).toBeUndefined()
  // an older start command and a configured Fast, set aside by its own Regular (worker_argv, SPEEDS): no command note
  const old = repoApplies(layers({}, { worker: { argv: ['codex', '-m', 'gpt-5'], fast: true } }))
  const regular = byId(taskApplies(old, { repo: '/r', ownAgent: { speed: 'regular', speedOrPerm: true } }, t0)).agent
  expect([regular.value, regular.from, regular.note]).toEqual(['Claude Code', 'task', undefined])
  // checkout (an edit --here before it starts) and its own base (set at add or by an edit since): timing not recorded
  const wt = byId(taskApplies(repoApplies(layers()), { repo: '/r', mode: 'here' }, t0))
  expect([wt.checkout.when, wt.checkout.from]).toEqual(['unrecorded', 'unknown'])
  const own = byId(taskApplies(repoApplies(layers()), { repo: '/r', mode: 'worktree', base: 'release', baseSet: true }, t0)).base
  expect([own.when, own.from]).toEqual(['unrecorded', 'task'])
  const fromSetting = byId(taskApplies(repoApplies(layers()), { repo: '/r', mode: 'worktree', base: 'release', baseSet: true, baseBy: 'space' }, t0)).base
  expect(fromSetting.when).toBe('added')
})

test('#602 seam: the final check’s rules are shepherdr-task’s own', () => {
  const w = read('mods/tasks/bin/shepherdr_task/waits.py')
  expect(w).toContain('MERGE_WHERE = {"repo": "in this repo", "space": "in this space", "machine": "on this machine",\n               "Everywhere": "in every space", "default": "by default",\n')
  expect(read('mods/tasks/bin/shepherdr_task/settings.py')).toContain('SPEEDS = {"regular": False, "fast": True, "ultrafast": "ultrafast"}')
  // an edit sets checkout before it starts; a base set at add or edit keeps the same fields; a setting's only at add
  const gate = read('mods/tasks/bin/shepherdr_task/start_gate.py')
  expect(gate).toContain('if (args.here or args.worktree) and not adopt:')
  const merge = read('mods/tasks/bin/shepherdr_task/merge_gate.py')
  expect(merge).toContain('t["base"], t["base_set"], t["base_by"] = own, True, "space"')
  expect(merge).toContain('own = space_base(s, space) if new and t.get("mode") == "worktree" else ""')
})

test('#602 seam: round 2’s rules are shepherdr-task’s own', () => {
  const st = read('mods/tasks/bin/shepherdr_task/settings.py')
  expect(st).toContain('kept_rounds = brief if brief and "review_rounds" not in sets and brief.get("rounds") else None')
  expect(st).toContain('if pick.get("argv") and not any(task.get(k) for k in ("model", "effort", "speed", "perm")):')
  expect(st).toContain('        if t.get("reviewer") and t["reviewer"] != rv.get("agent"):\n            rv = {"agent": t["reviewer"]}')  // 3.2.26: inside reviewer_picks
  expect(st).toContain('sp = spaces.get(bare(space)) if space else None\n    pick = sp if isinstance(sp, dict) and sp.get("folder") == folder else (mine[0] if mine else {})')
  expect(read('mods/tasks/bin/shepherdr_task/waits.py')).toContain('f"{MERGE_WHERE.get(by, \'here\')}{\'\' if close else \',\'} tasks {verb} only when you say so")')
  expect(read('mods/tasks/bin/shepherdr_task/waits.py')).toContain('(f"this task was set to {verb} only when you say so" if by == "task" else')
  expect(read('mods/tasks/bin/shepherdr_task/hand_in.py')).toContain('back_to_work(s, t, "its pull request doesn\'t name its issue on GitHub yet", "Fixing: its issue link")')
  expect(read('mods/tasks/bin/shepherdr_task/agent_state.py')).toContain('t["back"] = {"at": now(), "why": why,')
  expect(read('mods/tasks/bin/shepherdr_task/stack.py')).toContain('t["base_was"] = {"base": old, "at": now()')
  expect(read('web/shared/attention.ts')).toContain("ask ? 'asked' : noShepherdr(snap, t.place) ? 'no-shepherdr'")
  expect(read('service/compat.ts')).toContain('repo: r.kind === "repo"')
  expect(read('service/settings.ts')).toContain('.filter(([id]) => id.startsWith(`${m}/`)).map(([id, v]) => [id.split("/").pop(), v])')
})

test('#602 seam: the built-in timings are shepherdr-task’s own', () => {
  expect(read('mods/tasks/bin/shepherdr_task/wait_record.py')).toContain(`ASK_AFTER_MIN = ${ASK_AFTER_DEFAULT} `)
  const cw = read('mods/tasks/bin/shepherdr_task/checkwait.py')
  expect(cw).toContain(`SLOW_OVER = ${SLOW_OVER_MIN} * MIN`)
  expect(cw).toContain(`SLOW_NONE = ${SLOW_NONE_MIN} * MIN`)
  expect(read('mods/tasks/bin/shepherdr_task/settings.py')).toMatch(/"review_rounds": 0, "must_fix": "major"/)
  expect(read('mods/tasks/bin/shepherdr_task/waits.py')).toContain('return (bool(t.get("nothing_to_merge")) and t.get("mode") == "worktree" and not t.get("left_files")')
  expect(BUILT_IN.map((b) => b.label)).toEqual(['Late after', 'Slow checks', 'Review rounds', 'Proof', 'Ban risk', 'Nothing to merge', 'Open questions', 'Extra review rounds', 'Landing record', 'Changes to a task', 'Triage’s fixes', 'Unconfirmed sends'])
  expect(BUILT_IN.find((b) => b.label === 'Unconfirmed sends')?.issue).toBe(598)
  // #639: what shepherdr-task does with a worker's open question (ask_closed.py): Herdr's notices never close it, and a
  // close before its answer is told to both
  expect(BUILT_IN.find((b) => b.label === 'Open questions')?.issue).toBe(639)
  const ac = read('mods/tasks/bin/shepherdr_task/ask_closed.py')
  expect(ac).toContain('def notice(build):')
  // #653: a mark counts by Herdr's record of where it delivered each notice; without one, the question stays open
  expect(ac).toContain('return True  # dropped, or its write failed: unknown, so the ask stays open')
  expect(ac).toContain('return _for(e, agents) and ("log" not in e or [e["log"], e["ms"]] == [log, ms])')
  expect(BUILT_IN.find((b) => b.label === 'Open questions')?.words).toContain('except where Herdr can’t tell it from that delivery')
  expect(ac).toContain('TOLD = "ask_closed_told"')
  expect(ac).toContain('return x.get("event") != EVENT or front(k) != "shell"')
  expect(ac).toContain('ASSISTANT_WHY = {"moved-on": "a message reached its worker after it asked", "replaced": "its worker asked a newer question",')
  // what main's outbox does with one (#598): a reload keeps it however old (prune keeps unsure past KEEP_OUT, the 24
  // hours other sends get), and only its own answer, on the page that sent it, confirms it
  const ob = read('web/src/outbox.ts')
  expect(ob).toContain("const next = out.filter((o) => (now - o.at < KEEP_OUT || o.state === 'failed' || o.state === 'unsure' || !!o.waiting) && (!exists || exists(o.chat)))")
  expect(read('web/src/send.ts')).toContain("const mineNow = (x: Outgoing) => x.cid === cid && (x.state === 'sending' || x.state === 'unsure') && x.dispatch === 'maybe'")
  expect(BUILT_IN.find((b) => b.label === 'Unconfirmed sends')?.words).toContain('after a reload it stays, however old, until you remove it or its chat is gone')
})

test('dmalis/shepherdr#640: a saved Merge with no source names today’s, even when its value is the same', () => {
  // When all checks pass at the project and Everywhere, handed in, then the project Reset: the same value, from Everywhere now
  const reset = repoApplies(layers({ tasks: { merge: null } }, { tasks: { merge: 'checks' } }))
  const m = byId(taskApplies(reset, { repo: '/r', mode: 'worktree', autoMerge: 'checks' }, t0)).merge
  expect(m).toMatchObject({ value: 'On its own when checks pass', from: 'unknown', kept: true, usual: 'On its own when checks pass, from Everywhere' })
  // a task's own Merge, the same value as the project's today: where today's comes from beside it
  const own = repoApplies(layers({ tasks: { merge: 'checks' } }))
  expect(byId(taskApplies(own, { repo: '/r', mode: 'worktree', autoMerge: 'checks', set: { merge: 'checks' } }, t0)).merge).toMatchObject({ from: 'task', usual: 'On its own when checks pass, from This project' })
  // the older machine layer is one of the sheet's sources too
  const older = repoApplies(layers({}, {}, { tasks: { merge: 'checks' } }))
  expect(byId(older).merge).toMatchObject({ value: 'On its own when checks pass', from: 'legacy' })
})

test('dmalis/shepherdr#643: Project vision: its path and source, off by false or an off word, the plugin off', () => {
  const r = (project: object, everywhere: object = {}, legacy: object = {}) => byId(repoApplies(layers(project, everywhere, legacy))).vision
  expect(r({})).toMatchObject({ label: 'Project vision', value: 'VISION.md', from: 'default', when: 'brief' })
  expect(r({ tasks: { vision: 'docs/vision.md' } })).toMatchObject({ value: 'docs/vision.md', from: 'project' })
  expect(r({ tasks: { vision: null } }, { tasks: { vision: 'docs/all.md' } })).toMatchObject({ value: 'docs/all.md', from: 'everywhere' })
  expect(r({}, {}, { tasks: { vision: 'old.md' } })).toMatchObject({ value: 'old.md', from: 'legacy' })
  expect(r({ tasks: { vision: false } }, { tasks: { vision: 'docs/all.md' } })).toMatchObject({ value: 'Off', from: 'project' })
  for (const w of ['off', 'FALSE', ' none ']) expect(r({ tasks: { vision: w } }).value).toBe('Off')
  // a path is shown untranslated; Off is a word
  expect([r({}).path, r({ tasks: { vision: false } }).path]).toEqual([true, undefined])
  // a hand-edited value that isn't a path inside the project, or an empty one: shepherdr-task's default
  for (const bad of ['/etc/passwd', '../x.md', '']) expect(r({ tasks: { vision: bad } })).toMatchObject({ value: 'VISION.md', from: 'default' })
  // the plugin's switch is Everywhere's, and says so; Changes to the vision file notes it too
  const off = byId(repoApplies(layers({ tasks: { vision: 'docs/vision.md' } }, { plugins_off: ['vision'] })))
  expect(off.vision).toMatchObject({ value: 'Off', from: 'everywhere', note: 'The Project vision plugin is off in Settings › Plugins' })
  expect(off.vision_changes.note).toBe('Project vision is off here, so nothing is held')
})

test('dmalis/shepherdr#643: a task’s Project vision: the copy it kept, its own before it starts, none kept is not recorded', () => {
  const project = repoApplies(layers({ tasks: { vision: 'docs/vision.md' } }))
  const launched = { agent: 'claude' }
  // kept at its start from the project's setting: no difference, nothing beside it
  const same = byId(taskApplies(project, { repo: '/r', launched, visionKept: { path: 'docs/vision.md', by: 'repo', state: 'used' } }, t0)).vision
  expect(same).toMatchObject({ value: 'docs/vision.md', from: 'project', kept: true, when: 'brief' })
  expect([same.usual, same.note]).toEqual([undefined, undefined])
  // kept Herdr's default (take keeps no "by"), the project set another since: today's beside it, with its source
  const dflt = byId(taskApplies(project, { repo: '/r', launched, visionKept: { path: 'VISION.md', by: null, state: 'missing' } }, t0)).vision
  expect(dflt).toMatchObject({ value: 'VISION.md', from: 'default', kept: true, usual: 'docs/vision.md, from This project', note: 'The file was missing when it started' })
  // its own path, kept, then the plugin went off
  const offNow = repoApplies(layers({}, { plugins_off: ['vision'] }))
  const own = byId(taskApplies(offNow, { repo: '/r', launched, visionKept: { path: 'mine.md', by: 'task', state: 'used' } }, t0)).vision
  expect(own).toMatchObject({ value: 'mine.md', from: 'task', usual: 'Off, from Everywhere', note: 'The Project vision plugin is off in Settings › Plugins' })
  // started before the setting, or with it off: nothing kept, never a guess
  const none = byId(taskApplies(project, { repo: '/r', launched }, t0)).vision
  expect(none).toMatchObject({ value: 'None kept', from: 'unknown', kept: true, usual: 'docs/vision.md, from This project', note: 'It started before this setting, or with Project vision off' })
  expect(none.path).toBeUndefined()
  // an older record with a start time and no launch command kept: still started, never today's path as its own
  expect(byId(taskApplies(project, { repo: '/r' }, { ...t0, started: 5 })).vision).toMatchObject({ value: 'None kept', from: 'unknown', usual: 'docs/vision.md, from This project' })
  // not started: its own --set over the project's (false or an off word: Off); the project's with none
  expect(byId(taskApplies(project, { repo: '/r', set: { vision: 'part/VISION.md' } }, t0)).vision).toMatchObject({ value: 'part/VISION.md', from: 'task', usual: 'docs/vision.md' })
  expect(byId(taskApplies(project, { repo: '/r', set: { vision: false } }, t0)).vision).toMatchObject({ value: 'Off', from: 'task' })
  expect(byId(taskApplies(project, { repo: '/r' }, t0)).vision).toMatchObject({ value: 'docs/vision.md', from: 'project' })
  // the plugin off: none is read, whatever its own says
  expect(byId(taskApplies(offNow, { repo: '/r', set: { vision: 'part/VISION.md' } }, t0)).vision).toMatchObject({ value: 'Off', from: 'everywhere' })
  // the sheet shows it beside Changes to the vision file
  expect(read('web/shared/task-groups.ts')).toContain("['landing', ['merge', 'main_breaks', 'land_up_to_date', 'ask_first', 'ban_risk', 'vision_changes']]")
})

test('#602 seam: the facts shepherdr-task keeps and the rules it starts by, and the two places the sheet opens from', () => {
  const py = read('mods/tasks/bin/shepherdr_task/settings.py')
  expect(py).toContain('t["brief_review"] = {"on": bool(rev["value"]), "by": rev["by"]}')
  expect(py).toContain('rounds_by=rounds["by"]')
  expect(py).toContain('if pick.get("argv") and not any(task.get(k) for k in ("model", "effort", "speed", "perm")):')
  // dmalis/shepherdr#617: a brief's words set no rounds now; a task whose brief set them before keeps them as its brief's
  expect(read('mods/tasks/bin/shepherdr_task/overrides.py')).toContain('t.get("brief_rounds") == (t.get("set") or {}).get(field)')
  expect(read('mods/tasks/bin/shepherdr_task/who_decides.py')).toContain('t["brief_decides"] = {"value": v')
  expect(read('mods/tasks/bin/shepherdr_task/proof_hold.py')).toContain('t["proof_held"] = True')
  expect(read('mods/tasks/bin/shepherdr_task/review_risk.py')).toContain('t["risk_held"] = {')
  const rr = read('mods/tasks/bin/shepherdr_task/review_records.py')
  expect(rr).toContain('t["review_reviewer"] = {"agent": rv.get("agent")')
  expect(rr).toContain('rv = t.get("review_reviewer") or reviewer_row(s, t)')
  expect(rr).toContain('if not (ENABLED and t.get("mode") == "worktree" and covered):')
  expect(rr).toContain('kept = t.get("brief_final_check")')
  expect(read('mods/tasks/bin/shepherdr_task/start_gate.py')).toContain('keep = prev and prev.get("argv") and (t.get("pick_at") or 0) <= (prev.get("at") or 0)')
  expect(read('mods/tasks/bin/shepherdr_task/merge_gate.py')).toContain('t["base"], t["base_set"], t["base_by"] = own, True, "space"')
  expect(read('mods/tasks/bin/shepherdr_task/tick.py')).toContain('argv = q.get("argv") or worker_argv(s, t, sp)')
  expect(read('web/shared/attention.ts')).toContain('const timed = !!rec && !rec.up?.settled && !rec.statement')
  expect(read('core/tasks.js')).toContain('export function readyWait(task, live = []) {')
  // the service's incremental read keeps a brief's review
  expect(read('core/tasklists.js')).toContain('export const CHANGES_DROP = ["agents_md", "pr_note"];')
  expect(read('web/src/settings.tsx')).toContain("{repo && part === 'Tasks' && <AppliesRowButton repo={repo} />}")
  expect(read('web/plugins/tasks/client.tsx')).toContain('...(th && t.settings ? [appliesMenuRow(t)] : []),')
  // the sheet comes when opened, not with the first screen (web/first-screen.ts's budget): only applies-open.tsx
  // reaches it, by import()
  expect(read('web/src/applies-open.tsx')).toContain("later(() => import('./applies-sheet.tsx'))")
  for (const f of ['web/src/settings.tsx', 'web/plugins/tasks/client.tsx'])
    expect(read(f)).not.toMatch(/from '(\.\/|@client\/)applies-sheet\.tsx'/)
  expect(read('service/model.ts')).toContain('settings: taskFacts(task, refOf(list, task)) },')   // #598: its ref, for the cut marker
  // dmalis/shepherdr#640: the editor's level and the sheet's rows from the same layers
  expect(read('service/next.ts')).toContain('const l = layersFor(f, r.machine, repoOwnAt(f, r.key, r.folder, r.machine, null, REPO_SECTIONS));')
  expect(read('service/next.ts')).toContain('return { ...r, ...repoLevel(l, all), applies: repoApplies(l, { plain }) };')
  // dmalis/shepherdr#643: what vision.take keeps on a task, and path_of's sources and off words
  const vision = read('mods/tasks/bin/shepherdr_task/vision.py')
  expect(vision).toContain('snap = {"state": got["state"], "path": rel, "at": now(), **({"by": by} if by else {}),')
  expect(vision).toContain('OFF_WORDS = ("off", "false", "none")')
  expect(vision).toContain('return v, by_layer(s, space, "tasks", KEY, v, DEFAULT)')
  expect(read('service/next.ts')).toContain('settings: { repo: repo602, ...(x.settings ?? {}), ...(rows602 ? { applies: rows602 } : {}) },')
})
