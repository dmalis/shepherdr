// A settings row's source line: the small print under a value ("Same as Everything", or "Set here" with Reset beside
// it). Only Settings' rows say it, so it lives apart from settings-rows.tsx, which the first screen imports: this one,
// and the settings schema it reads, come with Settings (dmalis/shepherdr#850, docs/design.md Performance).
import type { Config, LevelConfig, RepoConfig } from '../shared/types.ts'
import { tryAct, useStore } from './kernel.ts'
import { sourceWords } from '../shared/settings-schema.ts'

const set = (place: string, key: string, value: unknown) => tryAct({ type: 'config', place, key, value })

/** a level by its place: Everywhere ('all'), a project ('repo:<key>') or a space (its id); undefined when it has
 *  nothing of its own */
export function levelAt(c: Config | null | undefined, place: string): LevelConfig | RepoConfig | undefined {
  return place === 'all' ? c?.all : place.startsWith('repo:') ? c?.repos?.find((r) => r.key === place.slice(5)) : c?.spaces?.[place]
}

/** layer 3c: a row's source line from the Python read (config's from), or null while the switch is off: its words,
 *  and whether Reset goes beside them (the level's own value, on a repo or a space) */
export function sourceLine(c: Config | null | undefined, place: string, k: string): { words: string; reset: boolean } | null {
  if (!c?.all?.from) return null
  const lv = levelAt(c, place)
  const mine = place === 'all' ? 'everywhere' : place.startsWith('repo:') ? 'project' : 'space'
  // a space with nothing of its own isn't in config.spaces: its rows are Everything's
  const from = lv?.from?.[k] ?? c.all.from[k] ?? 'default'
  return { words: sourceWords(from, mine), reset: from === mine && place !== 'all' }
}

/** dmalis/shepherdr#995, the scope's "set here" line: whether a row's value at `place` is set there (or a project's
 *  older machine setting), read from the same sources its small print shows: the Python read's when it is on, else the
 *  level's own list. Set, not different: a project's value equal to Everywhere's today still stays when Everywhere's
 *  changes, and Reset is what undoes it (VS Code's Modified counts a set value the same way). Everywhere's can't be
 *  told without the sources: null. */
export function changedAt(c: Config | null | undefined, place: string, k: string): boolean | null {
  if (!c) return null
  if (c.all?.from) {
    const lv = levelAt(c, place)
    const from = lv?.from?.[k] ?? c.all.from[k] ?? 'default'
    const mine = place === 'all' ? 'everywhere' : place.startsWith('repo:') ? 'project' : 'space'
    return from === mine || from === 'legacy'
  }
  if (place === 'all') return null
  const lv = levelAt(c, place)
  // Review's rounds and reviewers are its switch's own entry (next.ts levelOf)
  const own = k === 'review_rounds' || k === 'reviewers' ? 'review' : k
  const mine = lv as { own?: string[]; older?: string[] } | undefined
  return !!mine?.own?.includes(own) || (place.startsWith('repo:') && !!mine?.older?.includes(own))
}

/** the small print under a space's value: "Same as Everything", or "Set here" with Reset beside it; a repo's value
 *  from the older machine layer says so (dmalis/shepherdr#640: What applies here's This machine, older setting) */
export function Own({ place, own, k }: { place: string; own: boolean; k: string }) {
  // its row id in the repo's own list: Review rounds is the Review row's (next.ts levelOf)
  const id = k === 'review_rounds' || k === 'reviewers' ? 'review' : k
  const older = useStore((s) => (place.startsWith('repo:') ? !!s.snap?.config?.repos?.find((r) => r.key === place.slice(5))?.older?.includes(id) : false))
  // layer 17a: a row a preset fills (this level's, or Everything's under a repo) says which
  const preset = useStore((s) => {
    const c = s.snap?.config
    const lv = place === 'all' ? c?.all : place.startsWith('repo:') ? c?.repos?.find((r) => r.key === place.slice(5)) : null
    return lv?.byPreset?.[id] ?? null
  })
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
  if (!own && preset) return <small>{sourceWords(preset, '')}</small>
  if (place === 'all') return null
  return (
    <small>
      {own ? (
        <>
          Set here · <span className="lk" role="button" tabIndex={0} onClick={() => void set(place, k, null)} onKeyDown={(e) => e.key === 'Enter' && void set(place, k, null)}>Reset</span>
        </>
      ) : older ? (
        'From this machine’s older setting'
      ) : place.startsWith('repo:') ? (
        // dmalis/shepherdr#995: a project's level above is Everywhere (Applies to's word); a space's, the Everything space's
        'Same as Everywhere'
      ) : (
        'Same as Everything'
      )}
    </small>
  )
}
