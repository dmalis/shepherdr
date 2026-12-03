// Space alerts' row on Settings › Space. Apart from space.tsx, whose menu row the first screen needs: this one comes
// with Settings (docs/design.md, Performance).
import { Choice } from '@client/choice.tsx'
import { Own } from '@client/settings-source.tsx'
import { SPACE_ALERTS, spaceAlertsOf, WORDS, type SpaceAlerts } from '@shared/reach.ts'
import type { Snapshot } from '@shared/types.ts'
import { KEY, setSpaceAlerts } from './space.tsx'

/** Settings › Space's row: On or Muted, with Same as Everything or Set here · Reset */
export function SpaceAlertsRow({ snap, place }: { snap: Snapshot; place: string }) {
  if (!snap.config) return null
  const v = spaceAlertsOf(snap, place)
  const own = !!snap.config.spaces[place]?.own.includes(KEY)
  return (
    <div className="srow">
      <span className="n">
        {WORDS.spaceAlerts}
        <small>{v === 'Muted' ? WORDS.spaceMuted : WORDS.spaceOn}</small>
        <Own place={place} own={own} k={KEY} />
      </span>
      <Choice<SpaceAlerts> label={WORDS.spaceAlerts} values={SPACE_ALERTS} value={v} onChange={(x) => void setSpaceAlerts(place, x)} />
    </div>
  )
}
