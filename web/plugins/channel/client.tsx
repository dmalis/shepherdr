// dmalis/shepherdr#848 (docs/specs/channels.md, "The app says which one you're in"): which Shepherdr this is. A
// channel other than Stable (snap.channel) shows its name as a neutral chip at the top of whatever is on screen: a
// chat's or a task's header, on a phone too. Not the list's top row: at its narrowest (240 px) the name, the bell and
// Search leave 44 px, and the chip needs 56 without cutting the name. It names the install, it isn't a state: no
// status colour, nothing to press. Settings › About has its Channel row, Settings › Channels Stable's moves up, and a space
// whose project runs on another channel says so in its message box's place. The tab's name is the alerts plugin's
// (appName); the installed app's is the service's (static.ts).
import { definePlugin, useSnap } from '@client/kernel.ts'
import { SRow } from '@client/settings-rows.tsx'
import type { Thread } from '@client/kernel.ts'
import type { Snapshot } from '@shared/types.ts'
import { placeOf } from '@shared/view.ts'
import { elsewhereWords } from '@shared/channel.ts'
import './channel.css'

/** the chip: the channel's name, a label (not a button) */
export function Chip({ label }: { label: string | undefined }) {
  if (!label) return null
  return (
    <span className="chn" translate="no">
      {label}
    </span>
  )
}

/** in a chat's or a task's header, first of its buttons */
function HeaderChip() {
  return <Chip label={useSnap()?.channel?.label} />
}

/** Settings › About: "Channel: Insiders" */
export function ChannelRow({ label }: { label: string | undefined }) {
  if (!label) return null
  return (
    <SRow label="Channel">
      <span className="val" translate="no">
        {label}
      </span>
    </SRow>
  )
}

function AboutRow() {
  return <ChannelRow label={useSnap()?.channel?.label} />
}

type Moves = NonNullable<Snapshot['stableMoves']>

/** phase 2, Settings › Channels on Stable with Insiders beside it (#995: its own page, out of About): what Stable waits for before it moves up to an
 *  Insiders tag (the install step's promote gates), each with where its value comes from. Read only: the developer
 *  changes them by asking their Assistant (channels.promote_hours, channels.promote_e2e) */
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
    </>
  )
}

function ChannelsPage() {
  return <MovesRows moves={useSnap()?.stableMoves} />
}

/** the other channel's label when the thread's space runs there */
export const elsewhereOf = (snap: Snapshot | null, thread: Thread) => (snap ? placeOf(snap, thread.place)?.elsewhere : undefined)

/** in the message box's place: "This project runs on Stable" */
export function Elsewhere({ label }: { label: string | undefined }) {
  const words = elsewhereWords(label)
  if (!words) return null
  return (
    <p className="chn-else" role="status">
      {words}
    </p>
  )
}

function ElsewhereBox({ thread }: { thread: Thread }) {
  return <Elsewhere label={elsewhereOf(useSnap(), thread)} />
}

/** phase 2 part 3: the hold's words while the thread's space's project moves to the other channel */
export const movingOf = (snap: Snapshot | null, thread: Thread) => (snap ? placeOf(snap, thread.place)?.moving : undefined)

/** in the message box's place while the project moves: why nothing can be sent, in the service's words */
export function Moving({ words }: { words: string | undefined }) {
  if (!words) return null
  return (
    <p className="chn-else" role="status">
      {words}
    </p>
  )
}

function MovingBox({ thread }: { thread: Thread }) {
  return <Moving words={movingOf(useSnap(), thread)} />
}

export default definePlugin({
  name: 'channel',
  setup(reg) {
    reg.header.push({ order: 0, phone: true, View: HeaderChip })
    reg.taskHeader.push({ order: 0, View: HeaderChip })
    reg.aboutRows.push(AboutRow)
    // listed after Usage while Insiders runs beside Stable (settingsSections); its rows for Settings' search
    reg.settings.push({ name: 'Channels', icon: 'branch', order: 5, scope: 'all', View: ChannelsPage, rows: [{ label: 'Stable moves up after', words: 'insiders promote hours' }, { label: 'End-to-end run first', words: 'insiders e2e promote' }] })
    // a project moving says so first: the box comes back once the move is done (on this channel or the other)
    reg.boxInstead.push({ when: movingOf, View: MovingBox })
    reg.boxInstead.push({ when: elsewhereOf, View: ElsewhereBox })
  },
})
