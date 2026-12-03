// What other parts use of the settings window without opening it (fork #163): its page names and a row. The first
// screen imports this file, so it holds only that: the window itself (settings.tsx) comes when first opened
// (later.tsx), and a row's source line is settings-source.tsx's.
import type { ReactNode } from 'react'
import type { IconName } from './icons.ts'
import { cx } from './ui.tsx'

export const ALL: [string, IconName][] = [['General', 'gear'], ['Notifications', 'bell'], ['Agents', 'agent'], ['Tasks', 'tasks'], ['Secrets', 'key'], ['Machines', 'server'], ['Usage', 'gauge'], ['Plugins', 'plug'], ['About', 'info']]

/** a settings row: a label and a control */
export function SRow({ label, wrap, children }: { label: ReactNode; wrap?: boolean; children?: ReactNode }) {
  return (
    <div className={cx('srow', wrap && 'wrap')}>
      <span className="n">{label}</span>
      {children}
    </div>
  )
}
