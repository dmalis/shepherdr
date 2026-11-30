// dmalis/shepherdr#563: a host record's `unproven`, the time before which the shared list of spaces may lack a space's
// archive or removal (Serve from moved while the host before was offline, so the new host kept its own, older list).
// Every later move carries it on, the latest of every record it read: a record may not have reached every machine
// alike, and copying that list again doesn't bring back what it lacks.
import { newestHost } from "../core/host.js";

/** A record's cut: its `unproven` (null: no gap), or for a record from before it was kept, its own time. */
export function cutOf(r: unknown): number | null {
  if (!r || typeof r !== "object") return null;
  const x = r as { unproven?: unknown; at?: unknown };
  if ("unproven" in x) return typeof x.unproven === "number" && Number.isFinite(x.unproven) ? x.unproven : null;
  return typeof x.at === "number" && Number.isFinite(x.at) ? x.at : null;
}

/** Whether another machine's record names a newer host than this machine's own record (none: this machine serves). */
export function isBehind(mine: unknown, theirs: unknown[], meId: string): boolean {
  const newest = newestHost([mine, ...theirs]);
  return Boolean(newest && newest.id !== ((mine as { id?: string } | null)?.id ?? meId));
}

/** The latest cut of these records (null: none has a gap). */
export function latestCut(records: unknown[]): number | null {
  let out: number | null = null;
  for (const r of records) {
    const c = cutOf(r);
    if (c !== null && (out === null || c > out)) out = c;
  }
  return out;
}
