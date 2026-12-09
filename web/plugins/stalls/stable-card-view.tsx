// The card's view, fetched when a card first shows (web/src/later.tsx): the first screen only knows its key, its answer
// and where it goes (stable-card.tsx).
import { attempt } from '@client/kernel.ts'
import { useCardActs } from '@client/ui.tsx'
import { DecisionCard, type DecisionOption } from '@client/decision-card.tsx'
import type { StableCard } from '@shared/types.ts'

/** the action a tap sends: the request's revision and the answer, nothing of the tag (promote.py binds that) */
export const stableYesOf = (c: Pick<StableCard, 'rev'>, answer: 'approve' | 'later') => ({ type: 'stable-yes', rev: c.rev, answer })

export function StableYesCard({ c }: { c: StableCard }) {
  const acts = useCardActs(c.id, c.rev)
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
    <DecisionCard id={c.id} kind="proposal" who="Stable" since={c.since} title={c.approved ? `Stable's yes for ${c.tag} is saved` : `Move Stable up to ${c.tag}?`} acts={acts}
      data={{ 'data-stable-yes': '' }} why={c.approved ? "The held run didn't start yet." : "Only you can say yes to this: Stable moves up when you approve."} options={options} own={null}>
      <div className="sy">
        {c.gates.length > 0 && <ul className="sy-gates">{c.gates.map((g) => <li key={g}>{g}</li>)}</ul>}
        <p className="sy-head">{c.brings.length ? `Brings ${c.brings.length} ${c.brings.length === 1 ? 'change' : 'changes'}:` : 'Brings no merged change.'}</p>
        {c.brings.length > 0 && <ul className="sy-brings">{c.brings.map((b, i) => <li key={`${b.n ?? 'x'}:${i}`}>{b.title}{b.n ? <span className="sy-n"> #{b.n}</span> : null}</li>)}</ul>}
      </div>
    </DecisionCard>
  )
}
