// The settings declaration (web/shared/settings-schema.json), the app's adapter (layer 3c,
// docs/specs/layers/3c-effective-settings.md, section 6): what a setting's source is called on the page. The values,
// their words and defaults move here from each row's mirror file in 3c's second pull request.
import SCHEMA from '../../web/shared/settings-schema.json'

const SOURCES: Record<string, string> = Object.fromEntries(SCHEMA.sources as [string, string][])

/** The small print under a row's value for where it comes from, on a level whose own source is `mine` ("everywhere"
 *  for Everything, "project" for a repo, "space" for a space). Its own: "Set here" (Reset beside it, not on
 *  Everything); else the source's words. */
export function sourceWords(source: string, mine: string): string {
  if (source === mine) return 'Set here'
  return SOURCES[source] ?? source
}

/** The review round cap a reviewed task gets with no count set (#602, #588). */
export const roundCap = (): number => (SCHEMA.settings.find((r) => r.key === 'tasks.review_rounds') as { when_on: number }).when_on
