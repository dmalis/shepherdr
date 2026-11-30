// dmalis/shepherdr#599: the service's own records that hold the person's words or choices (their answers, the asks
// that ended, messages held for an agent, sent records, settings and instructions, the alerts' read marks, model
// pins, Triage's yeses, notification choices) are saved the way herdr-task saves a task list
// (mods/tasks/bin/herdr_task/durable.py): written whole to a temp file that is synced, renamed over the record, then
// the folders that lead to it are synced. Only then is a save "saved".
// - "not saved": it failed before the rename, the record on disk is as it was;
// - "not confirmed": the new record is in place, readers see it, but a crash could still lose it.
// Each kind of record keeps its last result here: one that failed, or couldn't be confirmed, shows once in the
// warnings line (saveWarnings(), service/next.ts), naming it and when it was last saved, until its next confirmed save.
// Caches and logs keep their own plain writes.
import { closeSync, fchmodSync, fstatSync, fsyncSync, openSync, renameSync, rmSync, statSync, writeSync, constants } from "node:fs";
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

/** The folders a record in d needs on disk to be found again: d and each one above it, up to where its file system
 *  is mounted (a parent on another device). */
function chain(d: string): string[] {
  const out = [d];
  let p = d, dev = statSync(d).dev;
  for (;;) {
    const up = dirname(p);
    if (up === p) break;
    const st = statSync(up);
    if (st.dev !== dev) break;
    out.push(up); p = up; dev = st.dev;
  }
  return out;
}

/** Syncs d (a record was just renamed into it), then each folder above it this process hasn't confirmed as it is now. */
function dirs(d: string) {
  const start = Date.now();
  for (const p of chain(d)) {
    step("dir-open", p);
    const fd = openSync(p, constants.O_RDONLY | (constants.O_DIRECTORY ?? 0));
    try {
      const st = fstatSync(fd);
      const seen = `${st.dev}:${st.ino}:${st.mtimeMs}:${st.ctimeMs}`;
      if (p === d || confirmed.get(p) !== seen) {
        step("dir-sync", p);
        fsyncSync(fd);
        // a stamp this recent may not show a change made in the same clock tick: confirmed again next time
        if (Math.max(st.mtimeMs, st.ctimeMs) < start - RECENT_MS) confirmed.set(p, seen); else confirmed.delete(p);
      }
    } finally { closeSync(fd); }
  }
}

/** Writes text to path whole: a synced temp file renamed over it, then its folders synced. Never throws: says how it
 *  went, and the error with it. `mode`: the file's own permissions (fixed, whatever the umask). */
export function write(path: string, text: string | Uint8Array, mode?: number): { saved: Saved; error?: Error } {
  path = resolve(path);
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
  try { dirs(dirname(path)); } catch (e) { return { saved: "not confirmed", error: e as Error }; }
  return { saved: "saved" };
}

// ---- each kind of record's last save, for the warnings line ------------------------------------------------------

// failed: since the first of this kind's saves that failed in a row (one warning, however many tries), how the last went
type Kept = { what: string; last: number | null; failed?: { how: Saved; since: number; why: string } };
const kinds = new Map<string, Kept>();
const listeners = new Set<() => void>();
/** told when a kind's warning comes or goes (main.ts rebuilds the snapshot) */
export function onChange(fn: () => void) { listeners.add(fn); return () => listeners.delete(fn); }

/** Saves a record of a kind (`kind`: its id; `what`: its name for the person, "Your answers"), as write() does, and
 *  keeps how it went: a failure shows in the warnings line until that kind's next confirmed save. */
export function save(kind: string, what: string, path: string, text: string | Uint8Array, mode?: number, now = Date.now): Saved {
  const k = known(kind, what, path);
  return kept(k, what, path, write(path, text, mode), now);
}

/** A save of a kind that failed before it could be written (settings-safe.ts: the copy kept before it couldn't be
 *  made): not saved, flagged as any other. */
export function refused(kind: string, what: string, path: string, error: Error, now = Date.now) {
  kept(known(kind, what, path), what, path, { saved: "not saved", error }, now);
}

function known(kind: string, what: string, path: string): Kept {
  let k = kinds.get(kind);
  if (!k) {
    // when it was last saved before this service started: the record's own time on disk, read before this write
    let last: number | null = null;
    try { last = statSync(path).mtimeMs; } catch {}
    k = { what, last };
    kinds.set(kind, k);
  }
  return k;
}

function kept(k: Kept, what: string, path: string, r: { saved: Saved; error?: Error }, now: () => number): Saved {
  const was = k.failed?.how;
  if (r.saved === "saved") { k.last = now(); delete k.failed; }
  else {
    k.failed = { how: r.saved, since: k.failed?.since ?? now(), why: r.error?.message ?? "" };
    console.error(`${what}: ${r.saved === "not saved" ? "not saved" : "save not confirmed"} (${path}): ${k.failed.why}`);
  }
  if (was !== k.failed?.how) for (const fn of listeners) fn();
  return r.saved;
}

/** As save(), and a save that failed throws (the record on disk is as it was): for a caller that tells the person.
 *  One not confirmed is in place, so it goes on (the warnings line says it). */
export function saveOrThrow(kind: string, what: string, path: string, text: string | Uint8Array, mode?: number) {
  const r = save(kind, what, path, text, mode);
  if (r === "not saved") throw new Error(`${what}: not saved, try again. ${kinds.get(kind)?.failed?.why ?? ""}`.trim());
  return r;
}

// "Tue 9:12" within the week; "Nov 3" past it (machine-system.ts's seenWords)
const at = (t: number, now: number) => (now - t < 6 * 86_400_000 ? when(t) : new Date(t).toLocaleDateString("en-US", { month: "short", day: "numeric" }));

/** The warnings line's save entries: each kind whose last save failed or couldn't be confirmed. */
export function saveWarnings(now = Date.now()): { id: string; kind: "save"; text: string }[] {
  return [...kinds.entries()].flatMap(([kind, k]) => {
    if (!k.failed) return [];
    const last = k.last ? `last saved ${at(k.last, now)}` : "never saved before";
    // short, so a phone's one line holds it: what, how, then when it was last saved
    return [{ id: `save:${kind}:${k.failed.since}`, kind: "save" as const,
      text: `${k.what}: ${k.failed.how === "not saved" ? "not saved" : "save not confirmed"} · ${last}` }];
  });
}

/** Tests: forget every kind's last save. */
export const forget = () => { kinds.clear(); confirmed.clear(); };
