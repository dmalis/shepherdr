// The quiet stall view (plugin stalls, dmalis/shepherdr#488; fork/specs/never-stalls.md, "What we build now", step 3).
// It shows only what Shepherdr already recorded, in this order:
// - an install already recorded as held: the sync's held records (fork/sync/state.py), on the machine that serves;
// - then the stalls herdr-task's news already found (stall_of(), kept by herdr_task/stalls.py), on this machine and
//   on each linked one.
// Nothing new is worked out here. Both are cached snapshots, read from their files and never under a lock (each is
// written by a rename, so a read sees a whole one), outside the scheduler's tick, and bounded: a file over its size is
// skipped, a linked machine's read has a deadline, and a read never overlaps the last. Whatever can't be read (missing,
// corrupt, too big, slow) is no line, and nothing else in the snapshot changes: no count, no card, no alert, no push.
// It reads only while the plugin is on and a page is open, every EVERY_MS; building a snapshot reads no file and waits
// on nothing (apply() uses what the last read kept).
import { open } from "node:fs/promises";
import { join } from "node:path";
import { SH } from "../core/paths.js";
import { HOME, where } from "./paths.ts";
import type { Snapshot, StallHeld, TaskStall } from "../web/shared/types.ts";

/** herdr-task's stalls file in its task store, in a folder of its own (herdr_task/stalls.py STALLS) */
export const STALLS_FILE = ".stall-view/stalls.json";
/** the stalls file's largest whole size: herdr-task keeps at most 200 entries of a few hundred bytes */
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
  SH + `cd "\${HERDR_TASK_STORE:-$SHEP_TASKS}" 2>/dev/null || exit 0; head -c ${max + 1} ${STALLS_FILE} 2>/dev/null; true`;

type Ran = { code: number; stdout: string; stderr: string };
export type Exec = (machine: string, argv: string[], timeout: number) => Promise<Ran>;

/** the stalls file's text as stalls by task key ("<slug>#<id>"); null for one that isn't whole, too big, or left by a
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
    // the run that held it: its own record says (fork/bin/sync hold), else the current run when it is the one held
    const own = rec.run && typeof rec.run === "object" ? rec.run : null;
    const by = own ?? (r && r.held?.blocker === rec.blocker ? r : null);
    const run = by && typeof by.key === "string" && typeof by.folder === "string" ? { key: by.key, folder: by.folder } : null;
    return [{ id: String(rec.blocker).slice(0, 80), what: heldWords(rec).slice(0, 240), since, run }];
  }).sort((a: { since: number }, b: { since: number }) => a.since - b.since);
}

/** a local file's text, at most `max` bytes (a bigger one is ""), read without blocking the service */
async function readBounded(path: string, max: number): Promise<string> {
  const f = await open(path, "r");
  try {
    const buf = Buffer.alloc(max + 1);
    const { bytesRead } = await f.read(buf, 0, max + 1, 0);
    return bytesRead > max ? "" : buf.subarray(0, bytesRead).toString("utf8");
  } finally {
    await f.close();
  }
}

type Held = ReturnType<typeof heldOf>;

export class Stalls {
  /** each machine's stalls as last read (null: this one), and when */
  private there = new Map<string, { stalls: Map<string, TaskStall>; at: number }>();
  /** this machine's stalls and the sync's held records, as last read: apply() only ever uses these, never a file */
  private here: { stalls: Map<string, TaskStall>; at: number } | null = null;
  private held: { list: Held; at: number } | null = null;
  /** linked machines whose last read hasn't come back yet (past its deadline too): none is asked again until it has */
  private pending = new Set<string>();
  private reading: Promise<boolean> | null = null;
  private timer: ReturnType<typeof setInterval> | null = null;
  /** a linked machine's read is given up after this long (herdr-core's own timeout, plus room) */
  deadlineMs = (THERE_S + 2) * 1000;
  /** told when what it shows changed */
  changed: () => void = () => {};

  constructor(
    private on: () => boolean,
    private watched: () => boolean = () => true,
    public exec: Exec | null = null,
    public machines: () => Promise<{ name: string; state?: string; temporary?: boolean }[]> = async () => [],
    private store: () => string = () => process.env.HERDR_TASK_STORE || where().tasks,
    private syncState: () => string = () => join(HOME, ".local", "state", "shepherdr-fork", "sync", "state.json"),
  ) {}

  start() {
    this.timer ??= setInterval(() => void this.read(), EVERY_MS);
  }

  /** this machine's files and every linked machine's stalls read again (never two reads at once); -> whether what it
   *  shows changed */
  read(): Promise<boolean> {
    if (!this.on() || !this.watched()) return Promise.resolve(false);
    this.reading ??= this.readAll().finally(() => { this.reading = null; });
    return this.reading;
  }

  private async readAll(now = Date.now()): Promise<boolean> {
    const before = this.stamp();
    await Promise.all([this.readHere(now), this.exec ? this.readThere(now) : null]);
    const changed = this.stamp() !== before;
    if (changed) this.changed();
    return changed;
  }

  private async readHere(now: number) {
    const [stalls, sync] = await Promise.all([
      withDeadline(readBounded(join(this.store(), STALLS_FILE), STALLS_MAX), this.deadlineMs).catch(() => ""),
      withDeadline(readBounded(this.syncState(), SYNC_MAX), this.deadlineMs).catch(() => ""),
    ]);
    const s = stallsOf(stalls, now);
    this.here = s ? { stalls: s, at: now } : null;
    const h = heldOf(sync);
    this.held = h.length ? { list: h, at: now } : null;
  }

  private async readThere(now: number) {
    let known: string[] = [];
    try { known = (await withDeadline(this.machines(), this.deadlineMs)).filter((m) => m && typeof m.name === "string" && !m.temporary).map((m) => m.name); }
    catch { known = []; }
    for (const m of [...this.there.keys()]) if (!known.includes(m)) this.there.delete(m);
    await Promise.all(known.map(async (m) => {
      // switched off while the machines were listed: nothing more is asked
      if (!this.on() || this.pending.has(m)) return this.dropStale(m, now);
      this.pending.add(m);
      const call = this.exec!(m, ["sh", "-c", readThereScript()], THERE_S);
      void call.catch(() => {}).finally(() => this.pending.delete(m));
      try {
        const r = await withDeadline(call, this.deadlineMs);
        const s = r.code === 0 ? stallsOf(r.stdout, now) : null;
        if (s) this.there.set(m, { stalls: s, at: now }); else this.there.delete(m);
      } catch {
        // out of reach or slow: its last read stays while it is still fresh, then goes
        this.dropStale(m, now);
      }
    }));
  }

  private dropStale(m: string, now: number) {
    const was = this.there.get(m);
    if (was && now - was.at > STALE_MS) this.there.delete(m);
  }

  private stamp() {
    return JSON.stringify([[...this.there].map(([m, v]) => [m, [...v.stalls]]), this.here && [...this.here.stalls], this.held?.list]);
  }

  /** the snapshot with its quiet lines: each stalled Working task's `stall`, and `stalls.held`. Nothing while off.
   *  It reads no file and waits on nothing: only what the last read() kept, while that is fresh. */
  apply(snap: Snapshot, rows: any[], now = Date.now()): Snapshot {
    if (!this.on()) return snap;
    try {
      const fresh = <T extends { at: number }>(x: T | null) => (x && now - x.at <= STALE_MS ? x : null);
      const byId = new Map(rows.map((r) => [r.machine ? `${r.machine}:${r.ref}` : r.ref, r]));
      const here = fresh(this.here)?.stalls;
      // its machine's stalls (null: this one's), by its key "<slug>#<id>"
      const of = (m: string | null, key: string) => (m ? fresh(this.there.get(m) ?? null)?.stalls : here)?.get(key) ?? null;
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
      // a run is linked only while the page can open it: its task is in this snapshot
      const shown = new Set(snap.tasks.map((t) => t.id));
      const held: StallHeld[] = (fresh(this.held)?.list ?? []).map((h) => {
        const r = h.run && rows.find((x) => !x.machine && x.ref === h.run!.key && x.folder === h.run!.folder);
        return { id: h.id, what: h.what, since: h.since, ...(r && shown.has(r.ref) ? { task: r.ref } : {}) };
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
