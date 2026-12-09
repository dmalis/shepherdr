// Settings › Channels' rows (dmalis/shepherdr#848, #1185): its code comes when the page first opens (web/src/later.tsx).
import { useSnap } from '@client/kernel.ts'
import { SRow } from '@client/settings-rows.tsx'
import type { Snapshot } from '@shared/types.ts'

type Moves = NonNullable<Snapshot['stableMoves']>

/** phase 2, Settings › Channels on Stable with Insiders beside it (#995: its own page, out of About): what Stable waits for before it moves up to an
 *  Insiders tag (the install step's promote gates), each with where its value comes from. Read only: the developer
 *  changes them by asking their Assistant (channels.promote_hours, channels.promote_e2e, channels.promote_card) */
export function MovesRows({ moves }: { moves: Moves | undefined }) {
  if (!moves) return null
  return (
    <>
      <SRow label={<>Stable moves up after<small>{moves.hoursFrom}</small></>} wrap>
        <span className="val">{moves.hours === 1 ? '1 healthy hour' : `${moves.hours} healthy hours`} on Insiders</span>
      </SRow>
      <SRow label={<>End-to-end run first<small>{moves.e2eFrom}</small></>}>
        <span className="val">{moves.e2e ? 'On' : 'Off'}</span>
      </SRow>
      <SRow label={<>Approve Stable from a card<small>{moves.cardFrom}</small></>}>
        <span className="val">{moves.card ? 'On' : 'Off'}</span>
      </SRow>
    </>
  )
}

export function ChannelsPage() {
  return <MovesRows moves={useSnap()?.stableMoves} />
}

