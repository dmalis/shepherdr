// What other parts use of the settings window without opening it (fork #163): its page names, a row, the small
// print under a space's value. The window itself (settings.tsx) comes when first opened (later.tsx).
import type { ReactNode } from 'react'
import type { Config } from '../shared/types.ts'
import type { IconName } from './icons.ts'
import { tryAct, useStore } from './kernel.ts'
import { cx } from './ui.tsx'
import { sourceWords } from '../shared/settings-schema.ts'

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

const set = (place: string, key: string, value: unknown) => tryAct({ type: 'config', place, key, value })

/** layer 3c: a row's source line from the Python read (config's from), or null while the switch is off: its words,
 *  and whether Reset goes beside them (the level's own value, on a repo or a space) */
export function sourceLine(c: Config | null | undefined, place: string, k: string): { words: string; reset: boolean } | null {
  if (!c?.all?.from) return null
  const lv = place === 'all' ? c.all : place.startsWith('repo:') ? c.repos?.find((r) => r.key === place.slice(5)) : c.spaces?.[place]
  const mine = place === 'all' ? 'everywhere' : place.startsWith('repo:') ? 'project' : 'space'
  // a space with nothing of its own isn't in config.spaces: its rows are Everything's
  const from = lv?.from?.[k] ?? c.all.from[k] ?? 'default'
  return { words: sourceWords(from, mine), reset: from === mine && place !== 'all' }
}

/** the small print under a space's value: "Same as Everything", or "Set here" with Reset beside it; a repo's value
 *  from the older machine layer says so (dmalis/shepherdr#640: What applies here's This machine, older setting) */
export function Own({ place, own, k }: { place: string; own: boolean; k: string }) {
  // its row id in the repo's own list: Review rounds is the Review row's (next.ts levelOf)
  const older = useStore((s) => (place.startsWith('repo:') ? !!s.snap?.config?.repos?.find((r) => r.key === place.slice(5))?.older?.includes(k === 'review_rounds' || k === 'reviewers' ? 'review' : k) : false))
  // layer 3c (rebuild.effective_settings on): the source from the one Python read, on every level, Everything's too
  // the store hands back the config itself (a stable value); the line is worked out here, so no render loops
  const config = useStore((s) => s.snap?.config)
  const line = sourceLine(config, place, k)
  if (line) {
    return (
      <small>
        {line.reset ? (
          <>
            {line.words} · <span className="lk" role="button" tabIndex={0} onClick={() => void set(place, k, null)} onKeyDown={(e) => e.key === 'Enter' && void set(place, k, null)}>Reset</span>
          </>
        ) : line.words}
      </small>
    )
  }
  if (place === 'all') return null
  return (
    <small>
      {own ? (
        <>
          Set here · <span className="lk" role="button" tabIndex={0} onClick={() => void set(place, k, null)} onKeyDown={(e) => e.key === 'Enter' && void set(place, k, null)}>Reset</span>
        </>
      ) : older ? (
        'From this machine’s older setting'
      ) : (
        'Same as Everything'
      )}
    </small>
  )
}
