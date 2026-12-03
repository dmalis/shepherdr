// The settings declaration (web/shared/settings-schema.json), the app's adapter (layer 3c,
// docs/specs/layers/3c-effective-settings.md, section 6): what a setting's source is called on the page. The values,
// their words and defaults move here from each row's mirror file in 3c's second pull request.
import SCHEMA from '../../web/shared/settings-schema.json'

const SOURCES: Record<string, string> = Object.fromEntries(SCHEMA.sources as [string, string][])

/** A choice setting's value when its declaration knows it (a declared or older value), else undefined: read as its
 *  default, so a garbled saved value never reads as some other choice (layer 10's may_settle). */
export function declaredChoice(key: string, v: unknown): string | undefined {
  const row = SCHEMA.settings.find((r) => r.key === key) as { values?: [unknown, string][]; older?: [unknown, string][] } | undefined
  return typeof v === 'string' && [...(row?.values ?? []), ...(row?.older ?? [])].some(([x]) => x === v) ? v : undefined
}

/** The small print under a row's value for where it comes from, on a level whose own source is `mine` ("everywhere"
 *  for Everything, "project" for a repo, "space" for a space). Its own: "Set here" (Reset beside it, not on
 *  Everything); else the source's words. */
export function sourceWords(source: string, mine: string): string {
  if (source === mine) return 'Set here'
  return SOURCES[source] ?? source
}

/** The review round cap a reviewed task gets with no count set (#602, #588). */
export const roundCap = (): number => (SCHEMA.settings.find((r) => r.key === 'tasks.review_rounds') as { when_on: number }).when_on
