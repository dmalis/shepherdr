// The yes from a card (docs/specs/channels.md, "The yes from a card", dmalis/shepherdr#1185): the held Stable run's one
// card under Needs you: the build, what it brings (the merged PRs since Stable's commit), the gates it passed, and
// Approve / Not now. The tap sends only the request's revision and the answer; the service takes it only through the
// tailnet door and promote.py writes the yes. A refusal comes back as words and names the terminal command.
import { attempt } from '@client/kernel.ts'
import { useCardActs } from '@client/ui.tsx'
import { DecisionCard, type DecisionOption } from '@client/decision-card.tsx'
import type { Snapshot, StableCard } from '@shared/types.ts'

/** the card's key, in Needs you and as its data-card: one per request, new for another commit or run */
export const stableKey = (c: Pick<StableCard, 'rev'>) => `stable:${c.rev}`

/** the action a tap sends: the request's revision and the answer, nothing of the tag (promote.py binds that) */
export const stableYesOf = (c: Pick<StableCard, 'rev'>, answer: 'approve' | 'later') => ({ type: 'stable-yes', rev: c.rev, answer })

export function StableYesCard({ c }: { c: StableCard }) {
  const acts = useCardActs(stableKey(c), c.rev)
  // approved but the held run didn't start (the service said why): the same tap again starts it with the same yes
  const options: DecisionOption[] = c.approved ? [
    { id: 'approve', label: 'Start the run', recommended: true, busy: 'Starting…',
      changes: `Your yes for ${c.tag} is saved. This starts the held run again; nothing new is approved.`,
      run: () => attempt(stableYesOf(c, 'approve')) },
  ] : [
    { id: 'approve', label: `Approve ${c.tag}`, recommended: true, busy: 'Approving…',
      changes: 'Stable moves up to this build, once, for this run. Its install and health check follow as for any install.',
      run: () => attempt(stableYesOf(c, 'approve')) },
    { id: 'later', label: 'Not now', changes: 'Stable stays where it is and the run stays held. The terminal command still works.',
      run: () => attempt(stableYesOf(c, 'later')) },
  ]
  return (
    <DecisionCard id={stableKey(c)} kind="proposal" who="Stable" since={c.since} title={c.approved ? `Stable's yes for ${c.tag} is saved` : `Move Stable up to ${c.tag}?`} acts={acts}
      data={{ 'data-stable-yes': '' }} why={c.approved ? "The held run didn't start yet." : "Only you can say yes to this: Stable moves up when you approve."} options={options} own={null}>
      <div className="sy">
        {c.gates.length > 0 && <ul className="sy-gates">{c.gates.map((g) => <li key={g}>{g}</li>)}</ul>}
        <p className="sy-head">{c.brings.length ? `Brings ${c.brings.length} ${c.brings.length === 1 ? 'change' : 'changes'}:` : 'Brings no merged change.'}</p>
        {c.brings.length > 0 && <ul className="sy-brings">{c.brings.map((b, i) => <li key={`${b.n ?? 'x'}:${i}`}>{b.title}{b.n ? <span className="sy-n"> #{b.n}</span> : null}</li>)}</ul>}
      </div>
    </DecisionCard>
  )
}

/** the card in the held run's own space chat, where Needs you opens it */
export function stableCards(snap: Snapshot, thread: { place: string; task?: unknown }) {
  const c = snap.stableCard
  if (!c || thread.task) return []
  const place = snap.places.find((p) => p.id === snapPlace(snap))
  if (!place || place.id !== thread.place) return []
  return [{ key: stableKey(c), at: c.since, after: () => true, node: <StableYesCard c={c} /> }]
}

/** the space the card shows in: the held run's task's, else the space whose folder the run held in */
export function snapPlace(snap: Pick<Snapshot, 'places' | 'tasks' | 'stableCard'>): string | null {
  const c = snap.stableCard
  if (!c) return null
  const t = c.task ? snap.tasks.find((x) => x.id === c.task) : null
  return t?.place ?? snap.places.find((p) => p.folder === c.folder)?.id ?? null
}
