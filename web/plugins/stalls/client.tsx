// The quiet stall view (plugin stalls, dmalis/shepherdr#488; docs/specs/never-stalls.md, "What we build now", step 3).
// First an install the sync recorded as held: a quiet line at the top of Tasks › Now with what holds it and for how
// long, and a tap opens the run that held it. Then each Working task that went quiet or is far past its time says so
// in its own row and header, "With Shepherdr · …" (web/shared/view.ts, from the task's `stall`). Last, one row per
// overdue wait (dmalis/shepherdr#597), oldest first: what waits, its kind and its recorded cause or "cause unknown", and
// since when. All come only from what Shepherdr already recorded (service/stalls.ts). Quiet: never counted, never
// pushed, never red. Switched off in Settings › Plugins, the service sends none of them and nothing here shows.
import { definePlugin } from '@client/kernel.ts'
import { laterView } from '@client/later.tsx'
import { stableCards } from './stable-card.tsx'
import './stalls.css'

// the lines' code comes when they first show (web/src/later.tsx); held.tsx has them and their words
const HeldLines = laterView(() => import('./held.tsx').then((m) => m.HeldLines), undefined, 'stalls')

export default definePlugin({
  name: 'stalls',
  setup(reg) {
    reg.tasksTop.push({ order: 10, View: HeldLines })
    reg.chatCards.push({ order: 46, cards: stableCards })
  },
})
