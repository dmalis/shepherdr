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

/** dmalis/shepherdr#848 phase 2: a declared setting's default, or undefined when the declaration has no such key */
export function declaredDefault(key: string): unknown {
  return (SCHEMA.settings as { key: string; default: unknown }[]).find((r) => r.key === key)?.default
}

/** #928: a declared setting's key and its Settings row's label, or undefined when the declaration has none */
export function declaredRow(key: unknown): { key: string; label: string } | undefined {
  const row = SCHEMA.settings.find((r) => r.key === key)
  return row && { key: row.key, label: row.label }
}

/** #928: a value as its Settings row says it: its declared words (or older ones), else On or Off, else as it is */
export function valueWords(key: string, v: string | number | boolean): string {
  const row = SCHEMA.settings.find((r) => r.key === key) as { values?: [unknown, string][]; older?: [unknown, string][] } | undefined
  const w = [...(row?.values ?? []), ...(row?.older ?? [])].find(([x]) => x === v)?.[1]
  return w ?? (typeof v === 'boolean' ? (v ? 'On' : 'Off') : String(v))
}

/** The small print under a row's value for where it comes from, on a level whose own source is `mine` ("everywhere"
 *  for Everything, "project" for a repo, "space" for a space). Its own: "Set here" (Reset beside it, not on
 *  Everything); else the source's words. */
export function sourceWords(source: string, mine: string): string {
  if (source === mine) return 'Set here'
  return SOURCES[source] ?? source
}

