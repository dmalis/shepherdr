// dmalis/shepherdr#592: which worker's typed asks are the person's, as the service reads them, kept while their machine
// can't be read, as keepLast (service/attention.ts) keeps its Needs you actions. A typed ask hidden under a later wait (a
// conflict, failing checks) has no action of its own there, so each such ask carries `yours` when it is the person's,
// and the question tray (web/shared/open-questions.ts) shows and keeps its row by that one confirmed read: never by the
// page's own clock, so a row the page shows is one the service keeps through an outage. The snapshot is worked out
// again when a hidden ask's Ask me after passes (wakeForTyped), so it becomes the person's then, as a hand-up does. Its
// old read makes none newly theirs: a deadline that passes while the machine is away counts once it is read again. One
// read since the service started is needed, as for keepLast.
import { attentionOf, staleOf } from "../web/shared/attention.ts";
import { typedOwn } from "../web/shared/open-questions.ts";
import type { Snapshot } from "../web/shared/types.ts";

const kept = new Map<string, boolean>();

/** stamps each task's typed ask with `yours` when it was the person's at its machine's last read (after attend) */
export function keepTyped(snap: Snapshot, now = Date.now(), memo = kept) {
  const actions = attentionOf(snap, now).actions;
  const asks = new Set<string>();
  for (const t of snap.tasks ?? []) {
    const a = t.typedAsk;
    if (!a) continue;
    asks.add(a.id);
    const { yours: _, ...ask } = a;
    if (!staleOf(snap, t.on)) memo.set(a.id, typedOwn(snap, t, ask, actions, now));
    t.typedAsk = memo.get(a.id) ? { ...ask, yours: true } : ask;
  }
  // an ask no longer on any task: forgotten
  for (const k of [...memo.keys()]) if (!asks.has(k)) memo.delete(k);
}

/** when the next typed ask on a machine read now becomes the person's by its Ask me after (ms), and its machines */
export function nextTyped(snap: Pick<Snapshot, "tasks"> & Partial<Pick<Snapshot, "machines">>, now: number): { at: number; machines: string[] } | undefined {
  let at: number | undefined;
  const due = new Map<number, Set<string>>();
  for (const t of snap.tasks ?? []) {
    const a = t.typedAsk;
    if (!a || a.yours || t.archived || t.status === "done" || a.deadline <= now || staleOf(snap as Snapshot, t.on)) continue;
    if (at === undefined || a.deadline < at) at = a.deadline;
    if (!due.has(a.deadline)) due.set(a.deadline, new Set());
    if (t.on) due.get(a.deadline)!.add(t.on);
  }
  return at === undefined ? undefined : { at, machines: [...(due.get(at) ?? [])] };
}

let timer: ReturnType<typeof setTimeout> | null = null;
let timerAt: number | undefined;
/** the snapshot worked out again when the next typed ask's Ask me after passes (its machine's tasks read first, as
 *  wakeForHandUp does), so it is the person's from then on, by the service's read (after keepTyped). rebuild: the
 *  model's */
export function wakeForTyped(snap: Pick<Snapshot, "tasks"> & Partial<Pick<Snapshot, "machines">>, rebuild: () => void, now = Date.now(), reread: (machines: string[]) => Promise<unknown> = async () => {}) {
  const next = nextTyped(snap, now);
  if (next?.at === timerAt && (next === undefined || timer)) return;
  if (timer) clearTimeout(timer);
  timer = null;
  timerAt = next?.at;
  if (!next) return;
  timer = setTimeout(() => {
    timer = null;
    timerAt = undefined;
    void reread(next.machines).catch(() => {}).finally(rebuild);
  }, Math.min(Math.max(0, next.at - now) + 250, 2 ** 31 - 1));
  (timer as any).unref?.();
}
