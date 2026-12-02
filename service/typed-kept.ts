// dmalis/shepherdr#592: which worker's typed asks are the person's, as the service reads them, kept while their machine
// can't be read, as keepLast (service/attention.ts) keeps its Needs you actions. A typed ask hidden under a later wait (a
// conflict, failing checks) has no action of its own there, so each such ask carries `yours` when it is the person's,
// and the question tray (web/shared/open-questions.ts) shows and keeps its row by that one confirmed read: never by the
// page's own clock, so a row the page shows is one the service keeps through an outage. Its old read makes none newly
// theirs. One read since the service started is needed, as for keepLast. #883: its Late after passing makes none
// theirs (it is late, Shepherdr's still), so nothing wakes for it: only no Shepherdr running in its space does.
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
    if (!staleOf(snap, t.on)) memo.set(a.id, typedOwn(snap, t, ask, actions));
    t.typedAsk = memo.get(a.id) ? { ...ask, yours: true } : ask;
  }
  // an ask no longer on any task: forgotten
  for (const k of [...memo.keys()]) if (!asks.has(k)) memo.delete(k);
}
