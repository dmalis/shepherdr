// "Trust task folders" (dmalis/shepherdr#784) on Settings › Agents, for Everything or one space: Codex treats a task's
// own worktree as trusted for that task's run only, so its "Trust this folder?" screen doesn't stop a worker or a
// reviewer. Off by default. shepherdr-task's codex_trust.py reads it; service/codex-trust.ts writes it. A switch with
// what it does under the label, as Proof and Review beside it (iOS's and Slack's settings rows).
import { useId } from 'react'
import type { Snapshot } from '@shared/types.ts'
import { tryAct } from './kernel.ts'
import { SRow } from './settings-rows.tsx'
import { Own } from './settings-source.tsx'
import { Tgl } from './ui.tsx'

export const CODEX_TRUST_KEY = 'agents.codex_trust_tasks'
const LABEL = 'Trust task folders'
const ABOUT = 'Codex treats a task’s own folder as trusted, for that task’s run only.'

/** the row at `place` ('all' or a space's id); a repo's tasks follow their space's */
export function CodexTrustRow({ snap, place }: { snap: Snapshot; place: string }) {
  const id = useId()
  const t = snap.config?.codexTrust
  if (!t || place.startsWith('repo:')) return null
  const own = place !== 'all' && typeof t.spaces[place] === 'boolean'
  const on = own ? t.spaces[place]! : t.all
  return (
    <SRow label={<>{LABEL}<Own place={place} own={own} k={CODEX_TRUST_KEY} /><small id={id}>{ABOUT}</small></>}>
      <Tgl label={LABEL} on={on} describedBy={id} onChange={(v) => void tryAct({ type: 'config', place, key: CODEX_TRUST_KEY, value: v })} />
    </SRow>
  )
}
