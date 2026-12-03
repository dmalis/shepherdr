// What other parts use of the settings window without opening it (fork #163): its page names and a row. The first
// screen imports this file, so it holds only that: the window itself (settings.tsx) comes when first opened
// (later.tsx), and a row's source line is settings-source.tsx's.
import type { ReactNode } from 'react'
import type { IconName } from './icons.ts'
import { cx } from './ui.tsx'

/** dmalis/shepherdr#995: how work goes first (Tasks, Review, Merge and landing share a project's scope; Settings opens
 *  on Tasks), then this device and you, then what Shepherdr runs on; a plugin's own sections go before About */
export const ALL: [string, IconName][] = [['Tasks', 'tasks'], ['Review', 'checks'], ['Merge and landing', 'merged'], ['Agents and models', 'agent'], ['General', 'gear'], ['Notifications', 'bell'], ['Secrets', 'key'], ['Machines', 'server'], ['Usage', 'gauge'], ['Plugins', 'plug'], ['About', 'info']]

/** a settings row: a label and a control */
export function SRow({ label, wrap, children }: { label: ReactNode; wrap?: boolean; children?: ReactNode }) {
  return (
    <div className={cx('srow', wrap && 'wrap')}>
      <span className="n">{label}</span>
      {children}
    </div>
  )
}
