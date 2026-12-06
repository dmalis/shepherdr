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
/** a declared row's values ([value, words] pairs), or [] when it has none */
export function declaredValues(key: string): [unknown, string][] {
  return ((SCHEMA.settings as { key: string; values?: [unknown, string][] }[]).find((r) => r.key === key)?.values) ?? []
}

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


/* ---- presets (layer 17a, docs/specs/layers/17a-presets.md) ---- */
type PresetSet = { id: string; label: string; about: string; values: Record<string, unknown> }
const PRESETS = (SCHEMA as unknown as { presets: { sets: PresetSet[] } }).presets.sets

/** Shepherdr's own defaults are this preset's values (the declaration's presets.default) */
export const PRESET_DEFAULT: string = (SCHEMA as unknown as { presets: { default: string } }).presets.default

/** the presets, in their order: id, words, small print */
export const presets = (): { id: string; label: string; about: string }[] => PRESETS.map(({ id, label, about }) => ({ id, label, about }))

/** a preset's values by key ("tasks.proof": false), or {} for one the declaration doesn't know */
export const presetValues = (id: string | null | undefined): Record<string, unknown> => PRESETS.find((p) => p.id === id)?.values ?? {}

/** the preset a settings layer sets itself, or null (none, or one the declaration doesn't know): effective_settings.preset_of */
export function presetOf(layer: unknown): string | null {
  const v = (layer as { tasks?: { preset?: unknown } } | null)?.tasks?.preset
  return typeof v === 'string' && PRESETS.some((p) => p.id === v) ? v : null
}

/** the approval gates (Merge, Changes to the vision file, Ban risk): an explicit value at any scope wins over any
 *  preset (effective_settings.GATES) */
export const PRESET_GATES: readonly string[] = (SCHEMA as unknown as { presets: { gates: string[] } }).presets.gates

/** a preset's values as a settings layer ({tasks: {...}}), as effective_settings.preset_layer: the page's older merge
 *  (service/next.ts levelOf) puts it just below the scope that sets it, as with_presets does; gates: true only its
 *  approval gates, false all but them */
export function presetLayer(id: string, gates?: boolean): Record<string, Record<string, unknown>> {
  const out: Record<string, Record<string, unknown>> = {}
  for (const [k, v] of Object.entries(presetValues(id))) {
    if (gates !== undefined && PRESET_GATES.includes(k) !== gates) continue
    const [section, field] = k.split('.') as [string, string]
    ;(out[section] ??= {})[field] = v
  }
  return out
}

/** whether a declared setting is advice (enforced: false): shown and told, never a switch (VISION promise 8) */
export const isAdvice = (key: string): boolean => (SCHEMA.settings as { key: string; enforced?: boolean }[]).find((r) => r.key === key)?.enforced === false
