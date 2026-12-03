// Needs, step 1's adapter (docs/specs/deep-modules.md, "Built in this order" step 1: "A test compares its counts with
// today's and lists each difference as a known fix"). It sets today's answer (projectAttention's actions as the red
// count and the Tasks panel's Needs you group read them) beside Needs' (web/shared/needs.ts) for one snapshot, and
// names the fix behind each place they differ. A difference with no name is a silent change: its test fails.
// Nothing in the app reads this; step 2 moves the readers once the two agree but for these fixes (compareOwners is the
// readers' shadow behind the switch settlement: layer 10c, part 2).
import { assistantLands } from './applies.ts'
import { attentionOf, taskAlerts, withActions, yours, type Owner } from './attention.ts'
import { needsYou, ownedByNeeds, tasksNeedingYou, type Scope } from './needs.ts'
import type { Snapshot } from './types.ts'
import { isEverything, nowGroups, taskInSpace } from './view.ts'

/** each place Needs answers differently from today, on purpose, and why */
export const FIXES = {
  'words-raise-nothing': "An Assistant's plain words raise no need and no red dot; its question card does (Feedback d712b176f6)",
  'task-row-follows-its-need': 'A task a need of yours holds is under Needs you, whatever else leads its row (Feedback 9376c683d3)',
  'one-cause-counts-once': 'One hand-up over several tasks counts once, not once per task (deep-modules.md, decision 9)',
  'landing-is-the-assistants': "A Ready branch waiting on its Assistant's landing decision is the Assistant's until handed up, never Needs you (#883)",
  'each-hold-its-own-need': "Each hold on a task waiting for the person's Accept is its own need: a vision hold and a proof hold on one head are two (deep-modules.md, \"The record\")",
} as const
export type Fix = keyof typeof FIXES

export interface Difference {
  /** a red count's unit (an id) or a task in the Needs you group */
  kind: 'count' | 'task'
  /** the need's id, or the task's */
  key: string
  /** how often today counts it (a task: 1 when in the group) */
  today: number
  needs: number
  /** the named fix behind it; null: a difference nobody named */
  fix: Fix | null
}

export interface Comparison {
  today: { count: number; tasks: string[] }
  needs: { count: number; tasks: string[] }
  differences: Difference[]
}

type CompareSnap = Snapshot

const tally = (ids: string[]) => ids.reduce((m, id) => m.set(id, (m.get(id) ?? 0) + 1), new Map<string, number>())

/** today's answer and Needs' for one space (none, or Everything: everywhere), and each difference with its fix */
export function compareWithToday(snap: CompareSnap, scope: Pick<Scope, 'place'> = {}, now = Date.now()): Comparison {
  const att = attentionOf(snap, now)
  const place = scope.place && !isEverything(snap, scope.place) ? scope.place : undefined
  // today: the red count's units (web/shared/view.ts needsCount) and the Needs you group's tasks, as the Tasks panel
  // groups them (web/plugins/tasks/client.tsx: nowGroups over each task's lead action, with its standing alerts)
  const todayUnits = yours(snap, place, now)
  const listed = withActions(snap, att).tasks.filter((t) => !place || taskInSpace(t, place))
  const todayTasks = nowGroups(listed, taskAlerts(snap, now)).find((g) => g.name === 'Needs you')!.tasks.map((t) => t.id)
  const mine = needsYou(snap, { place }, now)
  const needsTasks = [...tasksNeedingYou(snap, { place }, now)]

  const differences: Difference[] = [], lands = (id?: string) => assistantLands(snap.tasks.find((x) => x.id === id)?.waitsWhy)
  // a task's Accept holds are one unit today (its review action) and a need each in Needs: pair them by the record's
  // task, so the count compares unit for unit
  const reviewOf = new Map(att.actions.filter((a) => a.kind === 'review' && a.task).map((a) => [a.task!, a.id]))
  const ACCEPT = new Set(['vision', 'proof', 'ban-risk', 'merge-accept', 'on-hold'])
  const unit = (x: (typeof mine)[number]) => (x.source === 'hold' && x.task && ACCEPT.has(x.hold!) && reviewOf.has(x.task) ? reviewOf.get(x.task)! : x.id)
  const t = tally(todayUnits.map((a) => a.id)), n = tally(mine.map(unit))
  for (const key of new Set([...t.keys(), ...n.keys()])) {
    const today = t.get(key) ?? 0, needs = n.get(key) ?? 0
    if (today === needs) continue
    const a = att.actions.find((x) => x.id === key)
    const fix: Fix | null = a?.kind === 'chat' && a.plain && needs === 0 ? 'words-raise-nothing'
      : (a?.tasks?.length ?? 0) > 1 && today === a!.tasks!.filter((id) => !place || snap.tasks.some((x) => x.id === id && taskInSpace(x, place))).length && needs === 1 ? 'one-cause-counts-once'
      : a?.kind === 'review' ? (today === 1 && needs > 1 ? 'each-hold-its-own-need' : needs === 0 && lands(a.task) ? 'landing-is-the-assistants' : null) : null
    differences.push({ kind: 'count', key, today, needs, fix })
  }
  const inToday = new Set(todayTasks), inNeeds = new Set(needsTasks)
  for (const key of new Set([...inToday, ...inNeeds])) {
    if (inToday.has(key) === inNeeds.has(key)) continue
    // today hides a task an action of the person's holds, because a quiet wait or Paused leads its row
    const held = att.actions.some((a) => a.owner === 'you' && (a.task === key || a.tasks?.includes(key)))
    differences.push({ kind: 'task', key, today: Number(inToday.has(key)), needs: Number(inNeeds.has(key)), fix: !inToday.has(key) && held ? 'task-row-follows-its-need' : !inNeeds.has(key) && lands(key) ? 'landing-is-the-assistants' : null })
  }
  return { today: { count: todayUnits.length, tasks: todayTasks }, needs: { count: mine.length, tasks: needsTasks }, differences }
}

const PERSON: Owner = 'you', SHEPHERDR: Owner = 'shepherdr'

/** one action whose owner Needs reads differently from today: what moves in the readers behind the switch */
export interface OwnerDifference {
  /** the action's id */
  key: string
  today: Owner
  needs: Owner
  /** the named fix behind it; null: a difference nobody named */
  fix: Fix | null
}

/** The readers' shadow (layer 10c, part 2): every action whose owner the readers' door (needs.ts attentionNow) reads
 *  differently with the switch on than today, each with its fix. Read whatever the switch says. The tray, voice and
 *  Radar differ from today only in the items of these actions (web/shared/needs-readers.test.ts) */
export function compareOwners(snap: CompareSnap, now = Date.now()): OwnerDifference[] {
  // the person's actions either way: today's (attention.ts yours) and Needs' (the same, on Needs' owners)
  const mineToday = new Set(yours(snap, undefined, now).map((a) => a.id))
  const mineByNeeds = new Set(yours({ ...snap, attention: ownedByNeeds(snap, now) }, undefined, now).map((a) => a.id))
  const out: OwnerDifference[] = []
  for (const a of attentionOf(snap, now).actions) {
    const was = mineToday.has(a.id), is = mineByNeeds.has(a.id)
    if (was === is) continue
    // what leaves the developer: an Assistant's plain words (a chat's ask read off them), or a Ready card its
    // Assistant's landing decision holds (its review action, `review:<task>:…`)
    const fix: Fix | null = was && a.plain ? 'words-raise-nothing'
      : was && a.id.startsWith(`review:${a.task}:`) && assistantLands(snap.tasks.find((x) => x.id === a.task)?.waitsWhy) ? 'landing-is-the-assistants' : null
    out.push({ key: a.id, today: a.owner, needs: is ? PERSON : SHEPHERDR, fix })
  }
  return out
}
