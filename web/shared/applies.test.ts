import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { BUILT_IN, SLOW_NONE_MIN, SLOW_OVER_MIN, mergeHold, repoApplies, taskApplies } from './applies.ts'
import { ASK_AFTER_DEFAULT } from './ask-after.ts'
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
  expect([r.merge.value, r.merge.from]).toEqual(['When all checks pass', 'everywhere'])
  expect([r.review.value, r.review.from]).toEqual(['Off', 'project'])
  // the shipped defaults, set on purpose: still theirs
  expect([r.decides.value, r.decides.from, r.ask_after.value, r.ask_after.from]).toEqual(['Me', 'project', '5 minutes', 'everywhere'])
  // nothing set anywhere
  expect([r.must_fix.value, r.must_fix.from, r.agent.value, r.agent.from, r.base.from]).toEqual(['Major and up', 'default', 'Claude Code', 'default', 'default'])
})

test('a task: its own seven rounds beside the project, a kept brief, a changed agent for its next start', () => {
  const project = repoApplies(layers({ tasks: { review_rounds: 2 }, worker: { agent: 'codex', model: 'gpt-5' } }))
  const f: TaskSettingFacts = { repo: '/r', set: { review_rounds: 7 }, brief: { on: true, by: 'task', rounds: 7, roundsBy: 'task' }, launched: { agent: 'claude', model: 'opus', effort: 'high' }, mode: 'worktree', base: 'main' }
  const r = byId(taskApplies(project, f, t0))
  expect(r.rounds).toMatchObject({ value: '7 rounds', from: 'task', usual: '2 rounds' })
  expect(r.agent).toMatchObject({ value: 'Claude Code · opus · high', from: 'unknown', kept: true, pending: 'Next start: Codex · gpt-5' })
  expect(r.base).toMatchObject({ value: 'main, the folder’s branch then', from: 'default', kept: true })
  expect(r.base.usual).toBeUndefined()
  // rounds Shepherdr added on top of its brief's count
  const added = byId(taskApplies(project, { repo: '/r', brief: { on: true, by: 'repo', rounds: 2, roundsBy: 'repo' }, roundsAdded: 1 }, t0))
  expect(added.rounds).toMatchObject({ value: '3 rounds', from: 'project', kept: true, note: '1 added by Shepherdr' })
})

test('a task: what history doesn’t say stays unknown; Final check needs its own worktree', () => {
  const project = repoApplies(layers({ tasks: { review_rounds: 1, final_check: true, decides: 'assistant' } }))
  const old = byId(taskApplies(project, { repo: '/r', brief: { on: true, by: 'repo', rounds: 1, roundsBy: 'repo' }, launched: { agent: 'claude' }, mode: 'here' }, t0))
  expect(old.decides).toMatchObject({ value: 'Me', from: 'unknown', kept: true })
  expect(old.final_check).toMatchObject({ value: 'Off', note: 'Only for a task in its own worktree' })
  expect(old.merge).toMatchObject({ value: 'Nothing to merge' })
  const kept = byId(taskApplies(project, { repo: '/r', decidesKept: { value: 'assistant', by: 'repo' } }, t0))
  expect(kept.decides).toMatchObject({ value: 'Shepherdr', from: 'project', kept: true })
})

test('Merge keeps its chosen value beside what holds it now; Ask me after says when the open wait is yours', () => {
  const project = repoApplies(layers({ tasks: { merge: 'auto' } }))
  const f: TaskSettingFacts = { repo: '/r', mode: 'worktree', holds: { proof: true } }
  expect(byId(taskApplies(project, f, t0)).merge).toMatchObject({ value: 'Right away', from: 'project', hold: 'Waiting for proof' })
  expect(mergeHold({ repo: '/r', holds: { risk: true } }, t0)).toContain('risky')
  expect(mergeHold({ repo: '/r' }, { ...t0, checksWait: { line: 'Waiting for GitHub’s checks' } as any })).toBe('Waiting for GitHub’s checks')
  expect(mergeHold({ repo: '/r', holds: { proof: true } }, { status: 'done' })).toBeUndefined()
  const at = new Date(2026, 10, 30, 9, 5).getTime()
  const w = byId(taskApplies(project, { repo: '/r' }, { ...t0, wait: { deadline: at, statement: false } as any }, at - 60_000))
  expect(w.ask_after.hold).toBe('This wait is yours at 9:05')
})

test('#602 seam: the built-in timings are herdr-task’s own', () => {
  expect(read('mods/tasks/bin/herdr_task/wait_record.py')).toContain(`ASK_AFTER_MIN = ${ASK_AFTER_DEFAULT} `)
  const cw = read('mods/tasks/bin/herdr_task/checkwait.py')
  expect(cw).toContain(`SLOW_OVER = ${SLOW_OVER_MIN} * MIN`)
  expect(cw).toContain(`SLOW_NONE = ${SLOW_NONE_MIN} * MIN`)
  expect(read('mods/tasks/bin/herdr_task/settings.py')).toMatch(/"review_rounds": 0, "must_fix": "major"/)
  expect(BUILT_IN.map((b) => b.label)).toEqual(['Ask me after', 'Slow checks', 'Review rounds', 'Proof', 'Risky changes', 'Nothing to merge'])
})

test('#602 seam: the facts herdr-task keeps, and the two places the sheet opens from', () => {
  const py = read('mods/tasks/bin/herdr_task/settings.py')
  expect(py).toContain('t["brief_review"] = {"on": bool(rev["value"]), "by": rev["by"]}')
  expect(py).toContain('rounds_by=rounds["by"]')
  expect(read('mods/tasks/bin/herdr_task/who_decides.py')).toContain('t["brief_decides"] = {"value": v')
  expect(read('mods/tasks/bin/herdr_task/proof_hold.py')).toContain('t["proof_held"] = True')
  expect(read('mods/tasks/bin/herdr_task/review_risk.py')).toContain('t["risk_held"] = {')
  expect(read('mods/tasks/bin/herdr_task/review_records.py')).toContain('t["review_reviewer"] = {"agent": rv.get("agent")')
  // the service's incremental read keeps a brief's review
  expect(read('core/tasklists.js')).toContain('export const CHANGES_DROP = ["agents_md", "pr_note"];')
  expect(read('web/src/settings.tsx')).toContain('{repo && <AppliesRowButton repo={repo} />}')
  expect(read('web/plugins/tasks/client.tsx')).toContain('...(th && t.settings ? [appliesMenuRow(t)] : []),')
  expect(read('service/model.ts')).toContain('settings: taskFacts(task) },')
  expect(read('service/next.ts')).toContain('applies: repoApplies(layersFor(f, r.machine, mine))')
})
