// dmalis/shepherdr#602, What applies here: the rows that open the sheet (Settings › Tasks, a task's menu). The sheet
// itself (applies-sheet.tsx, with web/shared/applies.ts) is a later part (later.tsx): not in the first screen's script,
// fetched while the page is idle after it, as every later part is, or on its first open if that comes sooner.
import type { RepoConfig, Task } from '@shared/types.ts'
import { later, laterFailed } from './later.tsx'
import { I, Row } from './ui.tsx'

const sheet = later(() => import('./applies-sheet.tsx'))

/** Open What applies here for a repo (its Config.repos key) or a task (its id). */
export function openApplies(o: { repo: string } | { task: string }) {
  void sheet.load().then((m) => m.openApplies(o), laterFailed)
}

/** the Tasks settings page's row for a repo, as a space's page lists its repos: one row that opens the sheet */
export function AppliesRowButton({ repo }: { repo: RepoConfig }) {
  return <Row icon="layers" label="What applies here" sub="Where each value comes from, and when" end={<I n="right" c="s16" />} onClick={() => openApplies({ repo: repo.key })} />
}

/** the task menu's row */
export const appliesMenuRow = (t: Task) => ({ icon: 'layers' as const, label: 'What applies here', run: () => openApplies({ task: t.id }) })
