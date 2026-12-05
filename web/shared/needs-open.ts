// Needs you 1/6, red counts and taps (dmalis/shepherdr, "Needs you: one happy path"): what a red count stands for,
// item by item, and where a tap on it goes. fork Needs you 5/6: the items are the person's open actions
// (web/shared/attention.ts), exactly what needsCount counts (a test holds the two together); which things count is
// decided there, not here.
import type { Snapshot, Task } from './types.ts'
import type { TaskFilter } from './task-filter.ts'
import { isEverything, spaceLabel, taskInSpace } from './view.ts'
import { attentionOf, holds, yours, type Action, type Alert } from './attention.ts'

/** one thing that needs you: a task (its pane) or a chat (a space's own agent asking), and the card it shows there */
export interface NeedItem {
  task?: string
  place: string
  /** the card to scroll to: its data-card as the app draws it */
  card: string | null
  /** a queued question's title, for its row */
  title?: string
  /** fork #235: its row's second line (a Triage card: what it is about); #1096: its project and why (ownerSub) */
  sub?: string
  /** #1096: since when it waits (ms; none: not known) */
  since?: number
}

/** #1096: one owner item as every list of them says it (Needs you, For you): what is needed, leading with the action
 *  (its question, what it asks for); the project it is in; why it waits (its task, or where it was asked); since when.
 *  The words are the action's own (web/shared/attention.ts): this only says them the same way everywhere. */
export interface OwnerRow { what: string; project: string; why: string; since: number }

/** why an item with no task waits, by its kind */
const WHY_ALONE: Record<Action['kind'], (a: Action) => string> = {
  chat: (a) => (a.plain ? 'Asks you in chat' : 'In its chat'),
  ask: (a) => a.personAsk?.why || 'Shepherdr asks',
  triage: (a) => (a.drafts ? (a.batch ? `One Yes posts ${a.batch === a.drafts ? 'the ones you tick' : `${a.batch} of them`}` : 'Each waits for your yes or no') : a.triage?.title ?? 'Triage asks'),
  prompt: () => 'In its chat', question: () => 'In its chat', wait: () => 'In its chat',
  alert: () => 'Its alert', review: () => 'Its hand-in',
}

export function ownerRow(snap: Snapshot, a: Action): OwnerRow {
  const t = a.task ? snap.tasks.find((x) => x.id === a.task) : undefined
  return { what: a.what, project: spaceLabel(snap, t?.place ?? a.place), why: t ? t.name : WHY_ALONE[a.kind](a), since: a.since }
}

/** its second line: project · why */
export const ownerSub = (r: Pick<OwnerRow, 'project' | 'why'>) => [r.project, r.why].filter(Boolean).join(' · ')

/** an action as a tap opens it: its task's pane (or its chat) at its card. One with no task of its own (a space's
 *  Assistant asking, a Triage card, a question card of its own) has no task row to show it, so it carries its owner row
 *  (#1096: the same words For you shows) */
export function itemOf(snap: Snapshot, a: Action): NeedItem {
  const t = a.task ? snap.tasks.find((x) => x.id === a.task) : undefined
  const base = { ...(a.task ? { task: a.task } : {}), place: t?.place ?? a.place, card: a.card }
  if (a.task) return base
  const r = ownerRow(snap, a)
  return { ...base, title: r.what, sub: ownerSub(r), ...(r.since ? { since: r.since } : {}) }
}

/** what needsCount(snap, placeId) counts, one item each, oldest first */
export function needsItems(snap: Snapshot, placeId?: string): NeedItem[] {
  return yours(snap, placeId).map((a) => itemOf(snap, a))
}

/** a tap opens one card only when the count is 1; anything more is a list */
export const oneTarget = (items: NeedItem[]): NeedItem | null => (items.length === 1 ? items[0]! : null)

/** the link that opens one item where it waits, at its card (the app's own links, kernel's openLink) */
export function itemLink(i: NeedItem): string {
  const q = new URLSearchParams({ place: i.place, ...(i.task ? { task: i.task } : {}), ...(i.card ? { focus: i.card } : {}) })
  return `./?${q}`
}

const inScope = (snap: Snapshot, t: Task, placeId?: string) => !placeId || isEverything(snap, placeId) || taskInSpace(t, placeId)

/** the Tasks list's "Needs you" filter: a task with an open action of yours (a queued question among them) in any of
 *  these spaces (Everything: everyone's). The last argument is no longer read (the projection holds the alerts). */
export function needsTask(snap: Snapshot, t: Task, scopes: string[], _alerting?: Map<string, Alert>): boolean {
  return attentionOf(snap).actions.some((a) => a.owner === 'you' && holds(a, t.id)) && scopes.some((p) => inScope(snap, t, p))
}

/** what the chats among these spaces ask themselves (no task), each once: they have no row in Tasks, so the list adds
 *  one each. The rest of the filter applies to them as to a task: a space, machine or "only here" picked, a state
 *  other than Needs you, or a repo (a chat has none) leaves them out. */
export function needsChats(snap: Snapshot, scopes: string[], f?: TaskFilter, at = ''): NeedItem[] {
  const machine = (id: string) => snap.places.find((p) => p.id === id)?.machine ?? ''
  const fits = (i: NeedItem) =>
    !f ||
    ((!f.space.length || f.space.includes(i.place)) &&
      (!f.machine.length || f.machine.includes(machine(i.place))) &&
      (f.allSpaces || !at || isEverything(snap, at) || i.place === at) &&
      (!f.state.length || f.state.includes('needs')) &&
      !f.repo.length)
  // one row an action
  const rows = new Map<string, NeedItem>()
  for (const i of scopes.flatMap((p) => needsItems(snap, p))) if (!i.task && fits(i) && !rows.has(`${i.place} ${i.card}`)) rows.set(`${i.place} ${i.card}`, i)
  return [...rows.values()]
}

/** the actions of a task beyond its lead (a second prompt, a question asked from a card): each a row of its own under
 *  Needs you, so the list shows as many as the count says */
export function moreActions(snap: Snapshot, t: Task): Action[] {
  const mine = attentionOf(snap).actions.filter((a) => a.owner === 'you' && a.task === t.id)
  const lead = mine.find((a) => a.kind !== 'question')
  return mine.filter((a) => a !== lead)
}

/** the filter a red count's tap puts on: only the Needs you of these spaces, nothing else picked. at: the space it
 *  shows in; scopes other than that space alone list all spaces, so none of theirs is left out */
export const needsFilter = (scopes: string[], at?: string): TaskFilter => ({ state: [], machine: [], space: [], repo: [], allSpaces: !!at && !(scopes.length === 1 && scopes[0] === at), hideDone: false, needs: scopes })

/** its chip: "Needs you", "Needs you in docs", "Needs you in 3 spaces". here: the space the list is scoped to, which
 *  its heading already names */
export function needsChip(snap: Snapshot, scopes: string[], here?: string): string {
  if (scopes.some((p) => isEverything(snap, p)) || (here && scopes.length === 1 && scopes[0] === here)) return 'Needs you'
  return scopes.length === 1 ? `Needs you in ${spaceLabel(snap, scopes[0]!).replace(/^#/, '')}` : `Needs you in ${scopes.length} spaces`
}

/** a red count's words for a screen reader: "1 needs you", "2 need you" */
export const needsWords = (n: number) => `${n} ${n === 1 ? 'needs' : 'need'} you`
