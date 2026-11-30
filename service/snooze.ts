// Not now, as a snooze (dmalis/shepherdr#673; the rule: web/shared/snooze.ts): the Needs you items the person put off,
// kept here on the machine that works out Needs you and sends the alerts, so putting one off on the phone puts it off on
// the Mac too (as the bell's read marks, service/inbox.ts). The snapshot is worked out again at the next wake time, so a
// snoozed item comes back then (its alert with it: a new one), not at the next unrelated change.
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { DATA } from "./paths.ts";
import { nextWake, settled, snoozeOf, type Snooze } from "../web/shared/snooze.ts";
import type { Snapshot } from "../web/shared/types.ts";

const MAX = 500;

export class Snoozes {
  private items: Snooze[] = [];
  /** told when the list changed (the snapshot is worked out again) */
  onChange: (() => void) | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private timerAt: number | undefined;

  constructor(private file = join(DATA, "snoozes.json"), private clock = () => Date.now()) {
    try {
      const v = JSON.parse(readFileSync(this.file, "utf8"));
      // as kept: one whose time passed while the service was down wakes at the first snapshot (settle)
      if (Array.isArray(v)) this.items = v.filter((x) => x && typeof x.key === "string" && typeof x.at === "number"
        && (x.until === null || typeof x.until === "number")).slice(0, MAX);
    } catch {}
  }

  private save() { try { writeFileSync(this.file, JSON.stringify(this.items), { mode: 0o600 }); } catch {} }

  list(): Snooze[] { return this.items; }

  /** the person's Not now (or a time they picked): one snooze per item, a new one replacing its last. -> it, or null when
   *  the call isn't one */
  add(body: unknown): Snooze | null {
    const s = snoozeOf(body, this.clock());
    if (!s) return null;
    this.items = [s, ...this.items.filter((x) => x.key !== s.key)].slice(0, MAX);
    this.save();
    this.onChange?.();
    return s;
  }

  /** Wake now, or Undo of a snooze just made: the item is back at once. -> whether one was there */
  wake(key: unknown): boolean {
    const had = this.items.length;
    this.items = this.items.filter((x) => x.key !== key);
    if (this.items.length === had) return false;
    this.save();
    this.onChange?.();
    return true;
  }

  /** after each snapshot's Needs you is worked out: drop what woke (its time came, something new about it) or is gone,
   *  and be woken for the next wake time */
  settle(snap: Pick<Snapshot, "attention" | "last" | "tasks">) {
    const now = this.clock();
    const actions = [...(snap.attention?.actions ?? []), ...(snap.attention?.snoozed ?? [])];
    const drop = new Set(settled(this.items, actions, snap, now));
    if (drop.size) {
      this.items = this.items.filter((x) => !drop.has(x.key));
      this.save();
    }
    this.wakeAt(nextWake(this.items), now);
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
