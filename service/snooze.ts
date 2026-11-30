// Not now, as a snooze (dmalis/shepherdr#673; the rule: web/shared/snooze.ts): the Needs you items the person put off,
// kept here on the machine that works out Needs you and sends the alerts, so putting one off on the phone puts it off on
// the Mac too (as the bell's read marks, service/inbox.ts). The snapshot is worked out again at the next wake time, so a
// snoozed item comes back then, with a new alert (main.ts: the ledger renews what woke), not at the next unrelated change.
import { readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { DATA } from "./paths.ts";
import { nextWake, settled, snoozeOf, SNOOZE_MAX_MS, type Snooze } from "../web/shared/snooze.ts";
import { staleOf } from "../web/shared/attention.ts";
import type { Snapshot } from "../web/shared/types.ts";

const MAX = 500;
/** an item away this long, in snapshots this service read, is gone (merged, answered): its snooze goes. Counted from
 *  when this run first missed it, and only while its task is listed fresh from its machine (gone()): a restart's first
 *  snapshots, read before every machine's tasks are, and a machine out of reach drop nothing */
export const GONE_MS = 10 * 60_000;
export const UNSAVED = "Shepherdr couldn't save it (its list of put-off items can't be written). Nothing changed.";
export const NOT_A_TIME = "That isn't a time Not now can put it off until.";

export class Snoozes {
  private items: Snooze[] = [];
  /** told when the list changed (the snapshot is worked out again) */
  onChange: (() => void) | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private timerAt: number | undefined;
  /** each item missing from the snapshots, since when (this run) */
  private missing = new Map<string, number>();

  constructor(private file = join(DATA, "snoozes.json"), private clock = () => Date.now()) {
    try {
      const v = JSON.parse(readFileSync(this.file, "utf8"));
      // as kept: one whose time passed while the service was down wakes at the first snapshot (settle)
      if (Array.isArray(v)) this.items = v.filter((x) => x && typeof x.key === "string" && typeof x.at === "number"
        && (x.until === null || typeof x.until === "number")).slice(0, MAX);
    } catch {}
  }

  /** written whole or not at all (a file beside it, then renamed over it). False: it couldn't be */
  private save(): boolean {
    try {
      const tmp = `${this.file}.tmp`;
      writeFileSync(tmp, JSON.stringify(this.items), { mode: 0o600 });
      renameSync(tmp, this.file);
      return true;
    } catch (err) {
      console.error(`snoozes: couldn't keep them: ${(err as Error).message}`);
      return false;
    }
  }

  /** the list changed to `next`, kept on disk first: false (and nothing changed) when it couldn't be */
  private change(next: Snooze[]): boolean {
    const before = this.items;
    this.items = next;
    if (this.save()) return true;
    this.items = before;
    return false;
  }

  list(): Snooze[] { return this.items; }

  /** the person's Not now (or a time they picked): one snooze per item, a new one replacing its last. -> it, or the
   *  error's words (not a time, or it couldn't be kept) */
  add(body: unknown): { snooze: Snooze } | { error: string } {
    const s = snoozeOf(body, this.clock());
    if (!s) return { error: NOT_A_TIME };
    if (!this.change([s, ...this.items.filter((x) => x.key !== s.key)].slice(0, MAX))) return { error: UNSAVED };
    this.missing.delete(s.key);
    this.onChange?.();
    return { snooze: s };
  }

  /** Wake now, or Undo of a snooze just made: the item is back at once. -> whether one was there, or the error's words */
  wake(key: unknown): { woke: boolean } | { error: string } {
    const next = this.items.filter((x) => x.key !== key);
    if (next.length === this.items.length) return { woke: false };
    if (!this.change(next)) return { error: UNSAVED };
    this.onChange?.();
    return { woke: true };
  }

  /** after each snapshot's Needs you is worked out: drop what woke (its time came, something new about it) or stayed
   *  gone GONE_MS, and be woken for the next wake time. -> the keys that woke: their items are back, a new alert each */
  settle(snap: Pick<Snapshot, "attention" | "last" | "tasks"> & Partial<Pick<Snapshot, "machines">>): string[] {
    const now = this.clock();
    const actions = [...(snap.attention?.actions ?? []), ...(snap.attention?.snoozed ?? [])];
    const { woke, gone } = settled(this.items, actions, snap, now);
    const away = new Set(gone.filter((k) => this.gone(k, snap, now)));
    for (const k of this.missing.keys()) if (!away.has(k)) this.missing.delete(k);
    const drop = new Set(woke);
    for (const k of away) {
      const since = this.missing.get(k);
      if (since === undefined) this.missing.set(k, now);
      else if (now - since >= GONE_MS) drop.add(k);
    }
    if (drop.size) {
      // kept in memory even when the file can't be written: a woken item must not wake (and alert) again each time
      this.items = this.items.filter((x) => !drop.has(x.key));
      for (const k of drop) this.missing.delete(k);
      this.save();
    }
    this.wakeAt(nextWake(this.items), now);
    return woke;
  }

  /** its item is known gone: its task is listed, read fresh from its machine (a machine out of reach, or one not read
   *  yet, says nothing: its snooze stays, and its time still wakes it). One about no task, as before; one whose task
   *  isn't listed at all goes once it is older than any time it could be put off for */
  private gone(key: string, snap: Pick<Snapshot, "tasks"> & Partial<Pick<Snapshot, "machines">>, now: number): boolean {
    const s = this.items.find((x) => x.key === key);
    if (!s?.task) return true;
    const t = snap.tasks?.find((x) => x.id === s.task);
    if (!t) return now - s.at > SNOOZE_MAX_MS;
    return !staleOf(snap, t.on);
  }

  private wakeAt(at: number | undefined, now: number) {
    if (at === this.timerAt && (at === undefined || this.timer)) return;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.timerAt = at;
    if (at === undefined) return;
    this.timer = setTimeout(() => {
      this.timer = null;
      this.timerAt = undefined;
      this.onChange?.();
    }, Math.min(Math.max(0, at - now) + 250, 2 ** 31 - 1));
    (this.timer as any).unref?.();
  }
}
