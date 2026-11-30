// dmalis/shepherdr#599: the service's own records that hold the person's words or choices (their answers, the asks
// that ended, messages held for an agent, sent records, settings and instructions, the alerts' read marks, model
// pins, Triage's yeses, notification choices, apps allowed without asking, hand-over answers) are saved the way
// herdr-task saves a task list (mods/tasks/bin/herdr_task/durable.py): written whole to a temp file that is synced,
// renamed over the record, then the folders that lead to it are synced. Only then is a save "saved".
// - "not saved": it failed before the rename, the record on disk is as it was;
// - "not confirmed": the new record is in place, readers see it, but a crash could still lose it.
// Each record (one file, here or on another machine) keeps its last result: one that failed, or couldn't be
// confirmed, shows in the warnings line (saveWarnings(), service/next.ts), one line for each kind of record, naming it
// and when it was last saved, until that file's next confirmed save. What still waits is kept across restarts
// (useStore()). Caches and logs keep their own plain writes.
import { closeSync, fchmodSync, fstatSync, fsyncSync, lstatSync, openSync, readFileSync, readlinkSync, realpathSync, renameSync, rmSync, statSync, writeSync, constants } from "node:fs";
import { dirname, resolve } from "node:path";
import { when } from "../core/machines.js";

export type Saved = "saved" | "not saved" | "not confirmed";

/** Each step of a save, in order (temp-write, file-sync, replace, dir-open, dir-sync): a no-op, there for tests to
 *  fail a save at one of them (they set it with failAt()). */
let fault: ((step: string, path: string) => void) | null = null;
export const failAt = (f: typeof fault) => { fault = f; };
const step = (name: string, path: string) => fault?.(name, path);

// folders confirmed on disk by this process, as they were then: {path: "dev:ino:mtime:ctime"}. Any change since (an
// entry added, removed or renamed in it) moves its stamps, so it is synced again.
const confirmed = new Map<string, string>();
// how old a folder's stamps must be before this process counts on them (2 s: the coarsest file system clocks)
const RECENT_MS = 2000;

/** Where a file is mounted: a folder on another device than the one above it (a link is an entry, never a mount). */
function mount(p: string): boolean {
  try {
    if (lstatSync(p).isSymbolicLink()) return false;
    const a = statSync(p), b = statSync(dirname(p));
    return a.dev !== b.dev || a.ino === b.ino;
  } catch { return true; }
}

/** The folders a record in d needs on disk to be found again: d and each one above it, by the path as written, up to
 *  where its file system is mounted (durable.py chain()). */
function chain(d: string): string[] {
  const out = [d];
  for (let p = d; !mount(p);) {
    const up = dirname(p);
    if (up === p) break;
    out.push(p = up);
  }
  return out;
}

/** Syncs d (a record was just put in it: `mine`), then each folder above it this process hasn't confirmed as it is
 *  now; through a link, the folders above the real one too (durable.py dirs()). */
function dirs(d: string, mine = true) {
  const start = Date.now();
  const walk = chain(d);
  let real = d;
  try { real = realpathSync(d); } catch {}
  if (real !== d) for (const p of chain(real).slice(1)) if (!walk.includes(p)) walk.push(p);
  for (const p of walk) {
    step("dir-open", p);
    const fd = openSync(p, constants.O_RDONLY | (constants.O_DIRECTORY ?? 0));
    try {
      const st = fstatSync(fd);
      const seen = `${st.dev}:${st.ino}:${st.mtimeMs}:${st.ctimeMs}`;
      if ((mine && p === d) || confirmed.get(p) !== seen) {
        step("dir-sync", p);
        fsyncSync(fd);
        // a stamp this recent may not show a change made in the same clock tick: confirmed again next time
        if (Math.max(st.mtimeMs, st.ctimeMs) < start - RECENT_MS) confirmed.set(p, seen); else confirmed.delete(p);
      }
    } finally { closeSync(fd); }
  }
}

/** The file a write to path lands in: a link's target (as a plain write would follow it), so a link the layout keeps
 *  for older copies (layout.py) stays a link. */
function target(path: string): string {
  for (let i = 0; i < 16; i++) {
    let st;
    try { st = lstatSync(path); } catch { return path; }
    if (!st.isSymbolicLink()) return path;
    path = resolve(dirname(path), readlinkSync(path));
  }
  return path;
}

/** Writes text to path whole: a synced temp file renamed over it, then its folders synced. Never throws: says how it
 *  went, and the error with it. `mode`: the file's own permissions (fixed, whatever the umask). */
export function write(path: string, text: string | Uint8Array, mode?: number): { saved: Saved; error?: Error } {
  const asked = resolve(path);
  path = target(asked);
  const tmp = `${path}.${process.pid}.save-tmp`;
  try {
    step("temp-write", tmp);
    const fd = openSync(tmp, "w", mode ?? 0o666);
    try {
      if (mode !== undefined) fchmodSync(fd, mode);
      const buf = typeof text === "string" ? Buffer.from(text) : text;
      for (let at = 0; at < buf.length;) at += writeSync(fd, buf, at, buf.length - at);
      step("file-sync", tmp);
      fsyncSync(fd);
    } finally { closeSync(fd); }
    step("replace", path);
    renameSync(tmp, path);
  } catch (e) {
    try { rmSync(tmp, { force: true }); } catch {}
    return { saved: "not saved", error: e as Error };
  }
  try {
    dirs(dirname(path));
    // reached through a link: the folders that lead to the link as well
    if (asked !== path && dirname(asked) !== dirname(path)) dirs(dirname(asked), false);
  } catch (e) { return { saved: "not confirmed", error: e as Error }; }
  return { saved: "saved" };
}

/** A record already in place confirmed now (the file and its folders synced): a save a restart left unconfirmed. */
function confirm(path: string): boolean {
  try {
    const real = target(path);
    const fd = openSync(real, "r");
    try { fsyncSync(fd); } finally { closeSync(fd); }
    dirs(dirname(real));
    if (real !== path && dirname(real) !== dirname(path)) dirs(dirname(path), false);
    return true;
  } catch { return false; }
}

/** A shell step for a write on another machine, after its rename: syncs each file or folder given (coreutils' or
 *  BusyBox's sync, else perl's fsync, as macOS has), and ends the script with exit 5 when it can't: the record is in
 *  place there but not confirmed. */
export const CONFIRM_SH = `confirm() { sync -- "$@" 2>/dev/null && return 0; command -v perl >/dev/null 2>&1 && perl -e 'use IO::Handle; for (@ARGV) { open(my $h, "<", $_) or exit 1; $h->sync or exit 1 } exit 0' -- "$@" && return 0; exit 5; }; `;
/** How a write on another machine went, by its script's exit code (CONFIRM_SH's 5: in place, not confirmed). */
export const savedBy = (code: number): Saved => (code === 0 ? "saved" : code === 5 ? "not confirmed" : "not saved");

// ---- each record's last save, for the warnings line ------------------------------------------------------------

// last: when it was last saved (null: there was none before; undefined: not known). failed: since the first of its
// saves that failed in a row (one warning, however many tries), how the last one went.
type Rec = { kind: string; what: string; last?: number | null; failed?: { how: Saved; since: number; why: string } };
const recs = new Map<string, Rec>();   // by the record's path, or <machine>:<path> for one on another machine
const listeners = new Set<() => void>();
/** told when a warning comes or goes (main.ts rebuilds the snapshot) */
export function onChange(fn: () => void) { listeners.add(fn); return () => listeners.delete(fn); }

let store: string | null = null;
/** Keeps what still waits in file (the service's data folder): a restart shows it again, and first confirms each save
 *  that was in place but not confirmed (one it can confirm now clears). null: kept in memory only (tests). */
export function useStore(file: string | null) {
  store = file;
  if (!file) return;
  let kept: Record<string, Rec> = {};
  try { kept = JSON.parse(readFileSync(file, "utf8")) ?? {}; } catch {}
  let changed = false;
  for (const [key, r] of Object.entries(kept)) {
    if (!r?.failed || typeof r.kind !== "string" || recs.has(key)) continue;
    if (r.failed.how === "not confirmed" && key.startsWith("/") && confirm(key)) { changed = true; continue; }
    recs.set(key, r);
  }
  if (changed) keep();
  for (const fn of listeners) fn();
}

function keep() {
  if (!store) return;
  const out: Record<string, Rec> = {};
  for (const [key, r] of recs) if (r.failed) out[key] = r;
  const r = write(store, JSON.stringify(out), 0o600);
  if (r.saved !== "saved") console.error(`saves: the list of saves still waiting ${r.saved} (${store}): ${r.error?.message ?? ""}`);
}

/** Saves a record of a kind (`kind`: its id; `what`: its name for the person, "Your answers"), as write() does, and
 *  keeps how it went: a failure shows in the warnings line until that file's next confirmed save. */
export function save(kind: string, what: string, path: string, text: string | Uint8Array, mode?: number, now = Date.now): Saved {
  const key = resolve(path);
  const r = known(kind, what, key);
  return noted(kind, what, key, write(key, text, mode), now, r);
}

/** How a save went that isn't write()'s: one that failed before it could be written (settings-safe.ts: the copy kept
 *  before it couldn't be made), or one on another machine (`key`: <machine>:<path>; savedBy()). */
export function noted(kind: string, what: string, key: string, r: { saved: Saved; error?: Error }, now = Date.now, rec = known(kind, what, key)): Saved {
  const was = rec.failed?.how;
  rec.kind = kind; rec.what = what;
  if (r.saved === "saved") { rec.last = now(); delete rec.failed; }
  else {
    rec.failed = { how: r.saved, since: rec.failed?.since ?? now(), why: r.error?.message ?? "" };
    console.error(`${what}: ${r.saved === "not saved" ? "not saved" : "save not confirmed"} (${key}): ${rec.failed.why}`);
  }
  if (was !== rec.failed?.how) { keep(); for (const fn of listeners) fn(); }
  return r.saved;
}

/** A save that failed before it was written: not saved, flagged as any other. */
export const refused = (kind: string, what: string, path: string, error: Error, now = Date.now) =>
  noted(kind, what, resolve(path), { saved: "not saved", error }, now);

function known(kind: string, what: string, key: string): Rec {
  let r = recs.get(key);
  if (!r) {
    // when it was last saved before this service knew it: the file's own time, read before this write (none: there
    // was none before); one on another machine: not known
    let last: number | null | undefined;
    if (key.startsWith("/")) { try { last = statSync(key).mtimeMs; } catch { last = null; } }
    r = { kind, what, last };
    recs.set(key, r);
  }
  return r;
}

/** As save(), and a save that failed throws (the record on disk is as it was): for a caller that tells the person.
 *  One not confirmed is in place, so it goes on (the warnings line says it). */
export function saveOrThrow(kind: string, what: string, path: string, text: string | Uint8Array, mode?: number) {
  const r = save(kind, what, path, text, mode);
  if (r === "not saved") throw new Error(`${what}: not saved, try again. ${recs.get(resolve(path))?.failed?.why ?? ""}`.trim());
  return r;
}

// "Tue 9:12" within the week; "Nov 3" past it (machine-system.ts's seenWords)
const at = (t: number, now: number) => (now - t < 6 * 86_400_000 ? when(t) : new Date(t).toLocaleDateString("en-US", { month: "short", day: "numeric" }));

/** The warnings line's save entries: one for each kind with a file whose last save failed or couldn't be confirmed,
 *  from the first of them to fail; "not saved" when any wasn't, and the oldest last save among them. */
export function saveWarnings(now = Date.now()): { id: string; kind: "save"; text: string }[] {
  const byKind = new Map<string, Rec[]>();
  for (const r of recs.values()) if (r.failed) byKind.set(r.kind, [...(byKind.get(r.kind) ?? []), r]);
  return [...byKind.entries()].map(([kind, rs]) => {
    const since = Math.min(...rs.map((r) => r.failed!.since));
    const how = rs.some((r) => r.failed!.how === "not saved") ? "not saved" : "save not confirmed";
    const lasts = rs.map((r) => r.last);
    const known = lasts.filter((t): t is number => typeof t === "number");
    const last = lasts.includes(undefined) ? "last save unknown"
      : known.length ? `last saved ${at(Math.min(...known), now)}` : "never saved before";
    // short, so a phone's two lines hold it: what, how, then when it was last saved
    return { id: `save:${kind}:${since}`, kind: "save" as const, text: `${rs[0]!.what}: ${how} · ${last}` };
  });
}

/** Tests: forget every record's last save. */
export const forget = () => { recs.clear(); confirmed.clear(); store = null; };
