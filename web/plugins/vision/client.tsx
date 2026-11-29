// The Project vision plugin (dmalis/shepherdr#581): a project's vision file reaches every agent that works on it, from
// Shepherdr itself. herdr-task does the work (mods/tasks/bin/herdr_task/vision.py: read once from a task's own checkout
// as it starts, given to its worker, its reviewer and the space's Shepherdr, and asked of its hand-in); this page is
// only Settings › Project vision, where the person picks the file and sees its state. Switched off in Settings ›
// Plugins, the page is gone and herdr-task reads nothing.
import { definePlugin } from '@client/kernel.ts'
import { laterView } from '@client/later.tsx'
import './vision.css'

export const PAGE = 'Project vision'
/** Settings › Project vision (settings.tsx): its code comes when Settings first shows it */
const VisionSettings = laterView(() => import('./settings.tsx').then((m) => m.VisionSettings), undefined, 'vision')

export default definePlugin({
  name: 'vision',
  setup(reg) {
    reg.settings.push({ name: PAGE, icon: 'doc', order: 33, scope: 'all', View: VisionSettings })
  },
})
