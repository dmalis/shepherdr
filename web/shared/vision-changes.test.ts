import { expect, test } from 'bun:test'
import { mergeHold, repoApplies, taskApplies } from './applies.ts'
import { VISION_HOLD_WORDS, visionChangesAbout, visionChangesOf } from './vision-changes.ts'

// dmalis/shepherdr#616: Changes to the vision file in What applies here: a project's value and source, a task's own
// override (who set it isn't recorded), and the hold beside it while its merge waits.
const byId = (rows: { id: string }[]) => Object.fromEntries(rows.map((r) => [r.id, r])) as any
const layers = (project: object = {}, everywhere: object = {}) => ({ everywhere, legacy: {}, project })
const t0 = { status: 'work' as const }

test('the file read as shepherdr-task reads it, and the words under the row', () => {
  expect(['accept', ' Merge ', 'x', null, 1].map(visionChangesOf)).toEqual(['accept', 'merge', null, null, null])
  expect(visionChangesAbout('accept')).toContain('never merges on its own')
  expect(visionChangesAbout('merge')).toContain('as Merge says')
})

test('a project row: its value and source; a value it can’t mean is the default', () => {
  // #603: Like any other change (Prototype's) is Shepherdr's default
  expect(byId(repoApplies(layers())).vision_changes).toMatchObject({ value: 'Like any other change', from: 'default' })
  expect(byId(repoApplies(layers({ tasks: { vision_changes: 'accept' } }))).vision_changes).toMatchObject({ value: 'Wait for my Accept', from: 'project' })
  expect(byId(repoApplies(layers({}, { tasks: { vision_changes: 'accept' } }))).vision_changes).toMatchObject({ from: 'everywhere' })
  expect(byId(repoApplies(layers({ tasks: { vision_changes: 'sometimes' } }))).vision_changes).toMatchObject({ value: 'Like any other change', from: 'default' })
})

test('a task’s own override shows as This task, beside the project’s, who set it not recorded; the hold beside it', () => {
  const project = repoApplies(layers({ tasks: { vision_changes: 'accept', merge: 'auto' } }))
  const own = byId(taskApplies(project, { repo: '/r', set: { vision_changes: 'merge' } }, t0)).vision_changes
  expect(own).toMatchObject({ value: 'Like any other change', from: 'task', usual: 'Wait for my Accept' })
  expect(own.note).toContain('who set it isn’t recorded')
  const held = byId(taskApplies(project, { repo: '/r', mode: 'worktree', holds: { vision: VISION_HOLD_WORDS } }, { status: 'ready' as const }))
  expect(held.vision_changes).toMatchObject({ value: 'Wait for my Accept', hold: VISION_HOLD_WORDS })
  expect(held.merge.hold).toBe(VISION_HOLD_WORDS)
  expect(mergeHold({ repo: '/r', holds: { vision: VISION_HOLD_WORDS } }, { status: 'done' })).toBeUndefined()
  // nothing set or held: the project's row, as it is
  expect(byId(taskApplies(project, { repo: '/r' }, t0)).vision_changes).toMatchObject({ value: 'Wait for my Accept', from: 'project' })
})
