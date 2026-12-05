// "Shepherdr may install and restart itself" (layer 11f, docs/specs/layers/11-guards-and-prompts.md) on Settings ›
// Agents, for one space only: its chat runs Shepherdr's install, its undo and its service's restart on this machine
// itself, never herdr-core's or Insiders'. Off by default. The guard's one decision reads it; service/may-install.ts
// writes it. A switch with what it does under the label, as Trust task folders beside it (iOS's and Slack's settings
// rows), and the space's last run under that, so a run is never hidden.
import { useId } from 'react'
import type { Snapshot } from '@shared/types.ts'
import { tryAct } from './kernel.ts'
import { SRow } from './settings-rows.tsx'
import { Tgl } from './ui.tsx'

export const MAY_INSTALL_KEY = 'agents.may_install'
const LABEL = 'Shepherdr may install and restart itself'
const ABOUT = 'This space’s chat installs Shepherdr on this machine, undoes an install and restarts its service without asking you. herdr-core and Shepherdr Insiders stay yours.'

/** the row on a space's page; Everything's and a repo's have none (each space says yes on its own) */
export function MayInstallRow({ snap, place }: { snap: Snapshot; place: string }) {
  const id = useId()
  const m = snap.config?.mayInstall
  if (!m || place === 'all' || place.startsWith('repo:')) return null
  const on = m.spaces[place] === true
  const last = m.last[place]
  return (
    <SRow label={<>{LABEL}<small id={id}>{ABOUT}{last ? <> Last run: {last}.</> : null}</small></>}>
      <Tgl label={LABEL} on={on} describedBy={id} onChange={(v) => void tryAct({ type: 'config', place, key: MAY_INSTALL_KEY, value: v || null })} />
    </SRow>
  )
}
