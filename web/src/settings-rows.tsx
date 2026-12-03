// What other parts use of the settings window without opening it (fork #163): its page names and a row. The first
// screen imports this file, so it holds only that: the window itself (settings.tsx) comes when first opened
// (later.tsx), and a row's source line is settings-source.tsx's.
import type { ReactNode } from 'react'
import type { Snapshot } from '@shared/types.ts'
import type { IconName } from './icons.ts'
import { registry } from './kernel.ts'
import { cx } from './ui.tsx'

/** dmalis/shepherdr#995: how work goes first (Tasks, Review, Merge and landing share a project's scope; Settings opens
 *  on Tasks), then this device and you, then what Shepherdr runs on; a plugin's own sections go before About */
export const ALL: [string, IconName][] = [['Tasks', 'tasks'], ['Review', 'checks'], ['Merge and landing', 'merged'], ['Agents and models', 'agent'], ['General', 'gear'], ['Notifications', 'bell'], ['Secrets', 'key'], ['Machines', 'server'], ['Usage', 'gauge'], ['Plugins', 'plug'], ['About', 'info']]
/** a space's own window: its four pages (SHEP-335), then a plugin's for spaces */
const SPACE: [string, IconName][] = [['Space', 'hash'], ['Agents', 'agent'], ['Tasks', 'tasks'], ['Secrets', 'key']]
const CHANNELS = 'Channels'

/** The sections the window lists, in its order: the one list the window, the app's search and voice read (#995). For
 *  Everything: ALL, with Channels (the channel plugin's page, while Insiders runs beside Stable) after Usage, with what
 *  Shepherdr runs on, and every other plugin's page after Plugins, before About. For a space: its four, then a
 *  plugin's for spaces. */
export function settingsSections(snap: Snapshot | null | undefined, space = false): [string, IconName][] {
  const own = registry.settings.filter((x) => (space ? x.scope !== 'all' : x.scope !== 'space')).map((x) => [x.name, x.icon] as [string, IconName])
  if (space) return [...SPACE, ...own]
  const at = ALL.findIndex(([x]) => x === 'Usage') + 1
  const channels = own.filter(([n]) => n === CHANNELS && snap?.stableMoves)
  return [...ALL.slice(0, at), ...channels, ...ALL.slice(at, -1), ...own.filter(([n]) => n !== CHANNELS), ALL.at(-1)!]
}

/** a settings row: a label and a control */
export function SRow({ label, wrap, children }: { label: ReactNode; wrap?: boolean; children?: ReactNode }) {
  return (
    <div className={cx('srow', wrap && 'wrap')}>
      <span className="n">{label}</span>
      {children}
    </div>
  )
}
