// The Project vision plugin (dmalis/shepherdr#581): a project's vision file reaches every agent that works on it, from
// Shepherdr itself. shepherdr-task does the work (mods/tasks/bin/shepherdr_task/vision.py: read once from a task's own checkout
// as it starts, given to its worker, its reviewer and the space's Shepherdr, and asked of its hand-in). Its setting is
// a row on Settings › Tasks (web/src/vision-row.tsx), so it can say "off" while the plugin is. This file is its part of
// a task's page: one quiet line where the task started, "Vision: VISION.md (as it was when the task started)" with Read,
// only when the task used one (as GitHub's quiet timeline events sit among a pull request's comments). Switched off in
// Settings › Plugins, the service sends no vision on a task, so the line is gone too. The file's reader (vision-row.tsx,
// with Settings' row) is a later part (later.tsx): it comes on Read, or while the page is idle after the first screen.
import { definePlugin, type Thread } from '@client/kernel.ts'
import { later, openLater } from '@client/later.tsx'
import { Btn, I } from '@client/ui.tsx'
import type { Snapshot, Task } from '@shared/types.ts'
import './vision.css'

const reader = later(() => import('@client/vision-row.tsx'), 'vision')
// one reader while its code comes, however often Read is tapped
const openReader = openLater(reader, (m, task: string, path: string) => m.openVision({ task }, `Vision: ${path}`))

export function VisionLine({ t }: { t: Task & { vision: NonNullable<Task['vision']> } }) {
  const read = () => void openReader(t.id, t.vision.path)
  return (
    <div className="vis-task" data-card={`vision:${t.id}`}>
      <I n="doc" c="s16" />
      <span>Vision: <b translate="no">{t.vision.path}</b> <span className="vis-when">(as it was when the task started)</span></span>
      <Btn small onClick={read} aria-label={`Read ${t.vision.path} as it was when the task started`}>Read</Btn>
    </div>
  )
}

function visionCards(_snap: Snapshot, thread: Thread) {
  const t = thread.task
  if (!t?.vision) return []
  const v = t as Task & { vision: NonNullable<Task['vision']> }
  return [{ key: `vision:${t.id}`, at: t.vision.at ?? t.started, past: true, node: <VisionLine t={v} /> }]
}

export default definePlugin({
  name: 'vision',
  setup(reg) {
    reg.chatCards.push({ order: 10, cards: visionCards })
  },
})
