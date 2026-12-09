// The yes from a card (docs/specs/channels.md, "The yes from a card", dmalis/shepherdr#1185): the held Stable run's one
// card under Needs you: the build, what it brings (the merged PRs since Stable's commit), the gates it passed, and
// Approve / Not now. The tap sends only the request's revision and the answer; the service takes it only through the
// tailnet door and promote.py writes the yes. A refusal comes back as words and names the terminal command.
import type { FC } from 'react'
import { laterView } from '@client/later.tsx'
import { stablePlace } from '@shared/attention.ts'
import type { Snapshot, StableCard } from '@shared/types.ts'

/** the card itself: its code comes when a card first shows */
export const StableYesCard = laterView(() => import('./stable-card-view.tsx').then((m) => m.StableYesCard as FC<{ c: StableCard }>), undefined, 'stalls')

/** the card in the held run's own space chat, where Needs you opens it */
export function stableCards(snap: Snapshot, thread: { place: string; task?: unknown }) {
  const c = snap.stableCard
  if (!c || thread.task) return []
  if (stablePlace(snap)?.id !== thread.place) return []
  return [{ key: c.id, node: <StableYesCard c={c} /> }]
}
