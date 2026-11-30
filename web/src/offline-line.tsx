// fork #596: the one plain line at the top while Shepherdr can't be reached, as Slack's, Linear's and Gmail's
// connection line: "Can't reach Shepherdr since 14:02 · Showing last known", from the first failure seen, through every
// try and wake, until a link gives its whole snapshot again. Its last words label everything under it, in every view
// (the grey counts too, which have no room for a word of their own): on a narrow screen they shorten to "Last known",
// never dropped. It tries again by itself, so it has no button; what you typed stays in the box and sends when it is
// back. A screen reader hears it go and come back once, through the live region (kernel.ts), not from this line. It
// shows over Loading on a first load too (App.tsx).
import { useStore, useUI } from './kernel.ts'
import { LAST_KNOWN, offlineShortWords, offlineWords, SHOWING_LAST_KNOWN } from './states.ts'
import './last-known.css'

/** inDrawer: the same line at the top of the phone's Spaces drawer, which covers the page's own: its counts are last
 *  known too, so they keep the word beside them (always its short form there, the drawer being narrower) */
export function OfflineLine({ inDrawer = false }: { inDrawer?: boolean }) {
  const offline = useUI((u) => u.offline)
  const restarting = useStore((s) => s.update?.state === 'restarting')
  if (offline === null) return null
  return (
    <div className={inDrawer ? 'tline tl-in' : 'tline'}>
      <span>
        <span className="tl-lead">{offlineWords(offline, restarting)}</span>
        <span className="tl-tiny">{offlineShortWords(offline, restarting)}</span>
        {' '}
        <span className="tl-lk">
          {'· '}
          <span className="tl-long">{SHOWING_LAST_KNOWN}</span>
          <span className="tl-short">{LAST_KNOWN}</span>
        </span>
      </span>
    </div>
  )
}
