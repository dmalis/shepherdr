// The quiet stall view (plugin stalls, dmalis/shepherdr#488; fork/specs/never-stalls.md, "What we build now", step 3).
// It shows only what Shepherdr already recorded, in this order:
// - an install already recorded as held: the sync's held records (fork/sync/state.py), on the machine that serves;
// - then the stalls herdr-task's news already found (stall_of(), kept by herdr_task/stalls.py), on this machine and
//   on each linked one.
// Nothing new is worked out here. Both are cached snapshots, read from their files and never under a lock (each is
// written by a rename, so a read sees a whole one), outside the scheduler's tick, and bounded: a file over its size is
// skipped, a linked machine's read has a deadline, and a read never overlaps the last. Whatever can't be read (missing,
// corrupt, too big, slow) is no line, and nothing else in the snapshot changes: no count, no card, no alert, no push.
// It reads only while the plugin is on and a page is open.
import { readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { SH } from "../core/paths.js";
import { HOME, where } from "./paths.ts";
import type { Snapshot, StallHeld, TaskStall } from "../web/shared/types.ts";

/** .stalls.json's largest whole size: herdr-task keeps at most 200 entries of a few hundred bytes */
export const STALLS_MAX = 128 * 1024;
/** the sync's state.json: its records are capped at 50 of a kind */
export const SYNC_MAX = 2 * 1024 * 1024;
/** a linked machine's read: its deadline, in seconds */
export const THERE_S = 8;
/** a stalls file the tick hasn't saved for this long is the tick's no longer (herdr_task/stalls.py FRESH_MS x 3) */
export const STALE_MS = 15 * 60_000;
/** how often it reads, while a page is open */
export const EVERY_MS = 30_000;

/** a file's text read by its shell on another machine, at most `max` + 1 bytes (one more says it was too big) */
export const readThereScript = (max = STALLS_MAX) =>
  SH + `cd "\${HERDR_TASK_STORE:-$SHEP_TASKS}" 2>/dev/null || exit 0; head -c ${max + 1} .stalls.json 2>/dev/null; true`;

type Ran = { code: number; stdout: string; stderr: string };
export type Exec = (machine: string, argv: string[], timeout: number) => Promise<Ran>;

/** .stalls.json's text as stalls by task key ("<slug>#<id>"); null for one that isn't whole, too big, or left by a
 *  tick that stopped */
export function stallsOf(text: string, now = Date.now()): Map<string, TaskStall> | null {
  if (!text || text.length > STALLS_MAX) return null;
  let d: any;
  try { d = JSON.parse(text); } catch { return null; }
  if (!d || typeof d !== "object" || !d.stalls || typeof d.stalls !== "object" || Array.isArray(d.stalls)) return null;
  if (typeof d.at !== "number" || now - d.at > STALE_MS) return null;
  const out = new Map<string, TaskStall>();
  for (const [k, v] of Object.entries(d.stalls as Record<string, any>)) {
    if (!v || typeof v !== "object" || typeof v.words !== "string" || !v.words.trim()) continue;
    // news says it after the task's title ("went quiet: …"); the line starts with it
    const words = v.words.trim().slice(0, 200);
    out.set(k, { words: words[0].toUpperCase() + words.slice(1), since: typeof v.since === "number" ? v.since : null });
  }
  return out;
}

/** a held record's reason in plain words: fork/sync/gate.py held_words, without its "Held: " (the line says it) */
export function heldWords(rec: any): string {
  const rel = String(rec?.release?.tag || "the release");
  const blocker = String(rec?.blocker ?? "");
  const line = String(rec?.line ?? "").split(/\s+/).filter(Boolean).join(" ");
  if (blocker.startsWith("main-")) {
    const what = `our merged work (${String(rec?.head ?? "").slice(0, 12)})`;
    if (rec?.kind === "permission") return `${what} is ready to install`;
    return `${what} waits on the ${blocker.slice(5)} gate` + (line ? `: ${line}` : "");
  }
  if (rec?.kind === "permission") return `${rel.replace(/^v/, "")} is ready to install`;
  const by = /^\d+$/.test(blocker) ? `patch #${blocker}` : `the ${blocker} gate`;
  return `${rel} waits on ${by}` + (line ? `: ${line}` : "");
}

const stampMs = (s: unknown) => (typeof s === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(s) ? Date.parse(s) : NaN);

/** the sync's state.json text as its held records, oldest first, each with the run that held it ({key, folder}) */
export function heldOf(text: string): { id: string; what: string; since: number; run: { key: string; folder: string } | null }[] {
  if (!text || text.length > SYNC_MAX) return [];
  let st: any;
  try { st = JSON.parse(text); } catch { return []; }
  if (!st || typeof st !== "object" || !Array.isArray(st.held)) return [];
  const r = st.run && typeof st.run === "object" ? st.run : null;
  return st.held.slice(0, 20).flatMap((rec: any) => {
    const since = stampMs(rec?.first_seen);
    if (!rec || typeof rec !== "object" || !rec.blocker || Number.isNaN(since)) return [];
    const mine = r && r.held?.blocker === rec.blocker && typeof r.key === "string" && typeof r.folder === "string";
    return [{ id: String(rec.blocker).slice(0, 80), what: heldWords(rec).slice(0, 240), since, run: mine ? { key: r.key, folder: r.folder } : null }];
  }).sort((a: { since: number }, b: { since: number }) => a.since - b.since);
}

/** a file, read only when its size or time changed since the last read, never over `max` */
class Cached<T> {
  private stamp = "";
  value: T;
  constructor(private path: () => string, private max: number, private parse: (text: string) => T, private none: T) { this.value = none; }
  read(): T {
    try {
      const p = this.path(), s = statSync(p);
      const stamp = `${s.size}:${s.mtimeMs}`;
      if (stamp === this.stamp) return this.value;
      this.stamp = stamp;
      this.value = s.size > this.max ? this.none : this.parse(readFileSync(p, "utf8"));
    } catch { this.stamp = ""; this.value = this.none; }
    return this.value;
  }
}

export class Stalls {
  /** each machine's stalls as last read (null: this one), and when */
  private there = new Map<string, { stalls: Map<string, TaskStall>; at: number }>();
  private reading: Promise<boolean> | null = null;
  private timer: ReturnType<typeof setInterval> | null = null;
  private here: Cached<string>;
  private sync: Cached<string>;
  /** a linked machine's read is given up after this long (herdr-core's own timeout, plus room) */
  deadlineMs = (THERE_S + 2) * 1000;
  /** told when what it shows changed */
  changed: () => void = () => {};

  constructor(
    private on: () => boolean,
    private watched: () => boolean = () => true,
    public exec: Exec | null = null,
    public machines: () => Promise<{ name: string; state?: string; temporary?: boolean }[]> = async () => [],
    store: () => string = () => process.env.HERDR_TASK_STORE || where().tasks,
    syncState: () => string = () => join(HOME, ".local", "state", "shepherdr-fork", "sync", "state.json"),
  ) {
    this.here = new Cached(() => join(store(), ".stalls.json"), STALLS_MAX, (t) => t, "");
    this.sync = new Cached(syncState, SYNC_MAX, (t) => t, "");
  }

  start() {
    this.timer ??= setInterval(() => void this.read(), EVERY_MS);
  }

  /** every linked machine's stalls read again (never two reads at once); -> whether anything changed */
  read(): Promise<boolean> {
    if (!this.on() || !this.watched() || !this.exec) return Promise.resolve(false);
    this.reading ??= this.readThere().finally(() => { this.reading = null; });
    return this.reading;
  }

  private async readThere(now = Date.now()): Promise<boolean> {
    const before = this.stampThere();
    let known: string[] = [];
    try { known = (await withDeadline(this.machines(), this.deadlineMs)).filter((m) => m && typeof m.name === "string" && !m.temporary).map((m) => m.name); }
    catch { known = []; }
    for (const m of [...this.there.keys()]) if (!known.includes(m)) this.there.delete(m);
    await Promise.all(known.map(async (m) => {
      try {
        const r = await withDeadline(this.exec!(m, ["sh", "-c", readThereScript()], THERE_S), this.deadlineMs);
        const s = r.code === 0 ? stallsOf(r.stdout, now) : null;
        if (s) this.there.set(m, { stalls: s, at: now }); else this.there.delete(m);
      } catch {
        // out of reach or slow: its last read stays while it is still fresh, then goes
        const was = this.there.get(m);
        if (was && now - was.at > STALE_MS) this.there.delete(m);
      }
    }));
    const changed = this.stampThere() !== before;
    if (changed) this.changed();
    return changed;
  }

  private stampThere() {
    return JSON.stringify([...this.there].map(([m, v]) => [m, [...v.stalls]]));
  }

  /** the snapshot with its quiet lines: each stalled Working task's `stall`, and `stalls.held`. Nothing while off. */
  apply(snap: Snapshot, rows: any[], now = Date.now()): Snapshot {
    if (!this.on()) return snap;
    try {
      const byId = new Map(rows.map((r) => [r.machine ? `${r.machine}:${r.ref}` : r.ref, r]));
      const here = stallsOf(this.here.read(), now);
      // its machine's stalls (null: this one's), by its key "<slug>#<id>"
      const of = (m: string | null, key: string) => (m ? this.there.get(m)?.stalls : here)?.get(key) ?? null;
      let any = false;
      const tasks = snap.tasks.map((t) => {
        // only a plain Working task: one with an action, stopped or archived already says what it waits on
        if (t.status !== "work" || t.archived || t.action || t.stopped || t.accepting) return t;
        const r = byId.get(t.id);
        const s = r ? of(r.machine ?? null, `${r.slug}#${r.id}`) : null;
        if (!s) return t;
        any = true;
        return { ...t, stall: s };
      });
      const held: StallHeld[] = heldOf(this.sync.read()).map((h) => {
        const r = h.run && rows.find((x) => !x.machine && x.ref === h.run!.key && x.folder === h.run!.folder);
        return { id: h.id, what: h.what, since: h.since, ...(r ? { task: r.ref } : {}) };
      });
      return { ...snap, ...(any ? { tasks } : {}), ...(held.length ? { stalls: { held } } : {}) };
    } catch {
      return snap;
    }
  }
}

function withDeadline<T>(p: Promise<T>, ms: number): Promise<T> {
  let t: ReturnType<typeof setTimeout> | undefined;
  return Promise.race([p, new Promise<T>((_, no) => { t = setTimeout(() => no(new Error("too slow")), ms); })]).finally(() => clearTimeout(t));
}
