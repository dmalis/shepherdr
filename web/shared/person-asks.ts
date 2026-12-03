// Asking the person never stops the Assistant answering its tasks (dmalis/shepherdr#756, docs/specs/needs-you.md "As
// built: the Assistant's own asks"): a space's Assistant asks with `shepherdr-task alert "<q>" --ask`, which returns at
// once, instead of its CLI's question tool, which holds its turn. Its question is kept on the space's task list
// (shepherdr_task/person_ask.py); the service reads the open ones (service/person-asks.ts) into the snapshot, and each
// is one action of the person's under Needs you, in that space's chat, until it is answered or withdrawn.
import type { PersonAsk, SettingAsk, Snapshot } from './types.ts'

/** its action's id and its card's data-card: a re-ask keeps both (shepherdr-task keeps the id) */
export const askKey = (a: Pick<PersonAsk, 'id'>) => `ask:${a.id}`

type Snap = Pick<Snapshot, 'places'> & Partial<Pick<Snapshot, 'personAsks'>>

function listed(snap: Snap): PersonAsk[] {
  const places = new Set((snap.places ?? []).map((p) => p.id))
  return (snap.personAsks ?? []).filter((a) => a && typeof a.id === 'string' && places.has(a.place))
}

/** the open asks that show: each in a space this snapshot lists (one from a space gone has nowhere to answer it) */
export const asksShown = (snap: Snap): PersonAsk[] => listed(snap).filter((a) => !a.sent)

/** the answered ones whose Assistant isn't running: a quiet card in their space's chat, uncounted, until it gets it */
export const asksSent = (snap: Snap): PersonAsk[] => listed(snap).filter((a) => !!a.sent)

/** the revision a card sends back with its answer: asked again at, else asked at (shepherdr-task ask-answer --rev) */
export const askRev = (a: Pick<PersonAsk, 'at' | 'again'>) => a.again ?? a.at

/** the spaces with an ask of their Assistant's still open or with its answer on its way: its card says the question (or
 *  the answer), so the plain-words read of the same chat (web/shared/plain-ask.ts) adds no second action, nor brings
 *  its question back while the answer waits for its Assistant */
export const askingPlaces = (snap: Snap) => new Set(listed(snap).map((a) => a.place))

// ---- #928: a setting request (shepherdr-task alert --ask --setting <key>=<value>) -------------------------------------
// The settings are the developer's: the card's Set is their own write through Settings' own `config` action (service/
// next.ts setConfig, the same as Settings › Tasks), then their answer; Keep is their answer alone. The service reads the
// list's saved request into the snapshot's words (service/person-asks.ts settingAskOf): no settings declaration here,
// which would ride on the first screen.
/** the config action's own value where the page's differs from the settings file's: Merge's (LevelConfig.merge, service/
 *  next.ts MERGE_BACK read back) */
const PAGE_VALUE: Record<string, Record<string, string>> = { merge: { decides: 'decides', ask: 'done', checks: 'checks', auto: 'now' } }

/** the card's Set: Settings' own write of the recommended value, for that project (Settings › Tasks › <repo>) */
export function settingAct(s: SettingAsk): { type: 'config'; place: string; key: string; value: unknown } {
  const key = s.key.replace(/^tasks\./, '')
  return { type: 'config', place: `repo:${s.repo}`, key, value: PAGE_VALUE[key]?.[String(s.value)] ?? s.value }
}

/** the words each answer sends its Assistant */
export const settingAnswer = (s: SettingAsk, set: boolean) => (set ? `Set ${s.label} to ${s.valueWords}.` : `Keep ${s.label} at ${s.wasWords}.`)
