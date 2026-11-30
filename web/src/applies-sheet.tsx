// dmalis/shepherdr#602, What applies here: a read-only sheet of each value that shapes a project's tasks, or one task,
// with where it comes from (as VS Code's settings say User, Workspace or Default beside a value) and when it reaches a
// task, and for a task what holds it now beside the chosen value (as GitHub's merge box lists the requirements still
// open under the merge button). The rows come from web/shared/applies.ts; nothing here sets anything: each value is
// changed where it lives (Settings › Tasks, a task's own Edit).
import type { AppliesRow, RepoConfig, Snapshot, Task } from '@shared/types.ts'
import { BUILT_IN, FROM_WORDS, KEPT_WORDS, WHEN_WORDS, taskApplies } from '@shared/applies.ts'
import { attentionOf, holds } from '@shared/attention.ts'
import { useStore } from './kernel.ts'
import { openDialog } from './overlay.tsx'
import { PickerHead } from './picker.tsx'
import { tilde } from './applies-to.tsx'
import { I, Row } from './ui.tsx'
import './applies-sheet.css'

const GROUPS: [string, AppliesRow['id'][]][] = [
  ['Review', ['review', 'rounds', 'must_fix', 'final_check', 'reviewer']],
  ['Finishing', ['merge', 'proof']],
  ['Questions', ['decides', 'ask_after']],
  ['Agent and checkout', ['agent', 'checkout', 'base']],
]

/** Open What applies here for a repo (its Config.repos key) or a task (its id). */
export function openApplies(o: { repo: string } | { task: string }) {
  openDialog((close) => <AppliesSheet {...o} close={close} />, { wide: true, label: 'What applies here' })
}

function AppliesSheet(o: { repo?: string; task?: string; close: () => void }) {
  const snap = useStore((s) => s.snap) as Snapshot | null
  const task = o.task ? snap?.tasks.find((t) => t.id === o.task) : undefined
  const key = o.repo ?? task?.settings?.repo
  const repo = key ? snap?.config?.repos?.find((r) => r.key === key) : undefined
  // its open wait as Needs you counts it: the one projection decides whose it is (attention.ts)
  const wait = task && snap ? attentionOf(snap).actions.find((a) => a.kind === 'wait' && holds(a, task.id)) : undefined
  const rows = !repo?.applies ? null : task?.settings ? taskApplies(repo.applies, task.settings, task, wait ? { owner: wait.owner === 'you' ? 'you' : 'shepherdr', up: wait.up, deadline: wait.deadline } : null) : task ? null : repo.applies
  return (
    <div className="ap">
      <PickerHead title="What applies here" close={o.close} />
      <p className="ap-sub">{task ? <>{task.name} <span className="ap-in">in {repo?.name ?? 'its folder'}</span></> : repo ? <>{repo.name} <span className="ap-in">{tilde(repo.folder)}</span></> : null}</p>
      {!rows ? (
        <p className="ap-none">{task ? 'This task’s settings aren’t known yet. They show once its machine’s task list is read.' : 'This folder’s settings aren’t known yet.'}</p>
      ) : (
        <>
          <p className="ap-lead">{task ? 'What this task runs with, where each value comes from and when it took hold.' : 'What a task here gets, where each value comes from and when it reaches the task.'} Change a value in Settings › Tasks{task ? ' or the task’s own Edit' : ''}.</p>
          {GROUPS.map(([name, ids]) => {
            const list = ids.map((id) => rows.find((r) => r.id === id)).filter((r): r is AppliesRow => !!r)
            if (!list.length) return null
            return (
              <section key={name} className="ap-grp" aria-label={name}>
                <h3>{name}</h3>
                <dl>{list.map((r) => <AppliesItem key={r.id} r={r} task={!!task} />)}</dl>
              </section>
            )
          })}
          <BuiltIn />
        </>
      )}
    </div>
  )
}

function AppliesItem({ r, task }: { r: AppliesRow; task: boolean }) {
  const when = task && r.kept ? KEPT_WORDS[r.when] ?? WHEN_WORDS[r.when] : WHEN_WORDS[r.when]
  return (
    <div className="ap-row">
      <dt>{r.label}</dt>
      <dd className="ap-v">{r.value}</dd>
      <dd className="ap-m">
        <span className="ap-from" data-from={r.from}>{FROM_WORDS[r.from]}</span>
        <span className="ap-when">{when}</span>
      </dd>
      {r.usual && <dd className="ap-x">This project now: {r.usual}</dd>}
      {r.note && <dd className="ap-x">{r.note}</dd>}
      {r.pending && <dd className="ap-x ap-pend">{r.pending}</dd>}
      {r.hold && <dd className="ap-hold"><I n="clock" />{r.hold}</dd>}
    </div>
  )
}

function BuiltIn() {
  return (
    <section className="ap-grp ap-built" aria-label="Built in">
      <h3>Built in</h3>
      <p className="ap-lead">What Shepherdr does by itself, with no setting.</p>
      <dl>
        {BUILT_IN.map((b) => (
          <div key={b.label} className="ap-row">
            <dt>{b.label}</dt>
            <dd className="ap-x ap-wide">{b.words}{b.issue ? ` (#${b.issue})` : null}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

/** the Tasks settings page's row for a repo, as a space's page lists its repos: one row that opens the sheet */
export function AppliesRowButton({ repo }: { repo: RepoConfig }) {
  return <Row icon="layers" label="What applies here" sub="Where each value comes from, and when" end={<I n="right" c="s16" />} onClick={() => openApplies({ repo: repo.key })} />
}

/** the task menu's row */
export const appliesMenuRow = (t: Task) => ({ icon: 'layers' as const, label: 'What applies here', run: () => openApplies({ task: t.id }) })
