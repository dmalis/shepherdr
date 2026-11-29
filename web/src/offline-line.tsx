// fork #596: the one plain line at the top while Shepherdr can't be reached, as Slack's, Linear's and Gmail's
// connection line: "Can't reach Shepherdr since 14:02", from the first failure seen, through every try and wake, until a
// link gives its whole snapshot again. Statuses under it read as last known meanwhile. It tries again by itself, so it
// has no button; what you typed stays in the box and sends when it is back. A screen reader hears it go and come back
// once, through the live region (kernel.ts), not from this line. It shows over Loading on a first load too (App.tsx).
import { useStore, useUI } from './kernel.ts'
import { offlineWords } from './states.ts'
import './last-known.css'

export function OfflineLine() {
  const offline = useUI((u) => u.offline)
  const restarting = useStore((s) => s.update?.state === 'restarting')
  if (offline === null) return null
  return (
    <div className="tline">
      <span>{offlineWords(offline, restarting)}</span>
    </div>
  )
}
