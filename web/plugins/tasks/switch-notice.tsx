// A switch that didn't take effect on this task (dmalis/shepherdr#601, VISION.md promise 8: shown, not skipped): one
// amber line with the warning icon under the task page's status, while it works and after, in its own words (the
// switch, what was asked, what runs instead and why: shepherdr-task's brief_reviewer_fallback, the service's
// reviewerNotice). As GitHub's merge box warns inline under a pull request and links to the details, a tap opens What
// applies here, whose Reviewer row says it again beside the value. Today only the Reviewer can fail to apply; the ready
// card says it too. Nothing moves, so the Motion setting has nothing to turn off.
import { I } from '@client/ui.tsx'
import { openApplies } from '@client/applies-open.tsx'
import type { Task } from '@shared/types.ts'
import './switch-notice.css'

export function SwitchNotice({ t }: { t: Pick<Task, 'id' | 'reviewerNotice'> }) {
  if (!t.reviewerNotice) return null
  return (
    <button type="button" className="swn" aria-haspopup="dialog" onClick={() => openApplies({ task: t.id })}>
      <I n="warn" />
      {/* the icon is hidden from screen readers: they hear the word (the app's .vh) */}
      <span><span className="vh">Warning: </span>{t.reviewerNotice}</span>
    </button>
  )
}
