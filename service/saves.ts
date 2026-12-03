// dmalis/shepherdr#599: the service's own records that hold the person's words or choices (their answers, the asks
// that ended, messages held for an agent, sent records, settings and instructions, the alerts' read marks, model
// pins, Triage's yeses, notification choices, apps allowed without asking, hand-over answers) are saved the way
// shepherdr-task saves a task list (mods/tasks/bin/shepherdr_task/durable.py): written whole to a temp file that is synced,
// renamed over the record, then the folders that lead to it are synced. Only then is a save "saved".
// - "not saved": it failed before the rename, the record on disk is as it was;
// - "not confirmed": the new record is in place, readers see it, but a crash could still lose it.
// Each record (one file, here or on another machine) keeps its last result: one that failed, or couldn't be
// confirmed, shows in the warnings line (saveWarnings(), service/next.ts), one line for each kind of record, naming it
// and when it was last saved, until that file's next confirmed save. What still waits is kept across restarts
// (useStore()). Caches and logs keep their own plain writes.
import { closeSync, fchmodSync, fstatSync, fsyncSync, lstatSync, openSync, readFileSync, readlinkSync, realpathSync, renameSync, rmSync, statSync, writeSync, constants } from "node:fs";
import { createHash } from "node:crypto";
import { tmpdir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { SH } from "../core/paths.js";
import { when } from "../core/machines.js";
import { log } from "./logs.ts";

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

/** Whether the file still holds what a save wrote (`sha`): a crash may have left the bytes before it, or none. */
function holds(path: string, sha: string | undefined): boolean {
  try { return !!sha && shaOf(readFileSync(target(path))) === sha; } catch { return false; }
}

/** A record a restart found unconfirmed and still holding what that save wrote, confirmed now: the file and its
 *  folders synced. */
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
const shaOf = (b: string | Uint8Array) => createHash("sha256").update(b).digest("hex");

/** Shell steps for a write on another machine: `synced` fsyncs each file or folder given, and those alone, and says
 *  whether it could: a temp file is synced before its rename, and one that can't be is not saved. `confirm`, after the
 *  rename, ends the script with exit 5 when it can't sync: the record is in place there but not confirmed.
 *  `made` is a record's `mkdir -p`: each folder it makes has the one it is in synced, so a crash can't drop a first
 *  save; one that can't be is removed again (the next try makes and syncs it) and `made` fails.
 *  python3 (Shepherdr's floor on every machine), not `sync`: uutils' `sync <file>` (some Linux) and macOS's flush the
 *  whole disk, seconds on a busy one, and its options differ between GNU, uutils, BusyBox and macOS. */
export const CONFIRM_SH = `synced() { python3 -I -S -c 'import os, sys; [os.fsync(os.open(p, os.O_RDONLY)) for p in sys.argv[1:]]' "$@" 2>/dev/null; }; confirm() { synced "$@" || exit 5; }; made() { [ -d "$1" ] && return; made "$(dirname "$1")" || return 1; mkdir "$1" 2>/dev/null || [ -d "$1" ] || return 1; synced "$(dirname "$1")" || { rmdir "$1"; return 1; }; }; `;
/** A script's step that writes stdin (or printf's words) to "$1"'s temp file, syncs it and renames it over "$1"; exit
 *  1 when it can't, its temp file gone. `src`: the command that writes the text to stdout. */
export const putSh = (to: string, src = "cat", tmp = "save-tmp") =>
  `{ ${src} > "${to}.${tmp}" && synced "${to}.${tmp}" && mv -f "${to}.${tmp}" "${to}"; } || { rm -f "${to}.${tmp}"; exit 1; }`;
/** How a write on another machine went, by its script's exit code (CONFIRM_SH's 5: in place, not confirmed; 6: there
 *  was nothing of ours to write, as when that machine keeps its own copy). null: nothing to note. */
export const savedBy = (code: number): Saved | null => (code === 0 ? "saved" : code === 5 ? "not confirmed" : code === 6 ? null : "not saved");

// ---- each record's last save, for the warnings line ------------------------------------------------------------

// A record: its kind and its file's name (<kind>:<name>, the same wherever the layout keeps it: a move between its
// folders is the same record), or <kind>:<machine>:<path> for one on another machine. path: where it was last
// written here (a restart confirms it there). last: when it was last saved (null: there was none before; undefined:
// not known). failed: since the first of its saves that failed in a row (one warning, however many tries), how the
// last one went, and the hash of what a save left in place but unconfirmed wrote.
type Rec = { kind: string; what: string; path?: string; last?: number | null; failed?: { how: Saved; since: number; why: string; sha?: string } };
const recs = new Map<string, Rec>();
// other machines' services' records still waiting, as each keeps them (useThere(), the serving one reads them)
const there = new Map<string, Record<string, Rec>>();
const listeners = new Set<() => void>();
/** told when a warning comes or goes (main.ts rebuilds the snapshot) */
export function onChange(fn: () => void) { listeners.add(fn); return () => listeners.delete(fn); }
const changed = () => { for (const fn of listeners) fn(); };

let stores: string[] = [];
// the list's version: each write of it is newer than the last (copies that disagree after a crash: the newer wins)
let version = 0;
// a restart found a copy of the list it couldn't read: what it held may be lost (one warning until dismissed)
let unreadSince: number | null = null;
type List = { at: number; recs: Record<string, Rec> };

/** The newest of the copies of a list of saves still waiting (each its text, null: none there); `unread`: a copy
 *  was there but couldn't be read, so what it held is not known. */
function newest(texts: (string | null)[]): { list: List | null; unread: boolean } {
  let list: List | null = null, unread = false;
  for (const t of texts) {
    if (t === null || !t.trim()) continue;
    try {
      const o = JSON.parse(t);
      if (!o || typeof o !== "object" || typeof o.at !== "number" || !o.recs || typeof o.recs !== "object") throw new Error("not a list");
      if (!list || o.at > list.at) list = o as List;
    } catch { unread = true; }
  }
  return { list, unread };
}

/** Keeps what still waits in each of files (the service's data folder; a spare copy off that disk, which a full or
 *  failing disk spares): a restart shows it again, from the newest copy. A save that was left in place unconfirmed
 *  is confirmed first, when the file still holds what it wrote (it clears); one whose bytes were lost then shows as
 *  not saved. A copy that can't be read shows that earlier warnings may be lost. [] in memory only (tests). */
export function useStore(files: string[], now = Date.now) {
  stores = [...files];
  // a copy that isn't there is none; one there that can't be read (no permission, cut short) may hold the only
  // record of a warning: it is kept aside, never written over, and the line says what it held may be lost
  const texts = files.map((f) => { try { return readFileSync(f, "utf8"); } catch (e: any) { return e?.code === "ENOENT" ? null : "\0"; } });
  const { list, unread } = newest(texts);
  if (unread) {
    unreadSince = now();
    texts.forEach((t, i) => {
      if (t === null || newest([t]).list) return;
      const f = files[i]!;
      try { renameSync(f, `${f}.unreadable-${now()}`); } catch { stores = stores.filter((x) => x !== f); }
    });
  }
  version = Math.max(version, list?.at ?? 0);
  let moved = false;
  for (const [key, r] of Object.entries(list?.recs ?? {})) {
    if (!r?.failed || typeof r.kind !== "string" || recs.has(key)) continue;
    if (r.failed.how === "not confirmed" && r.path) {
      if (!holds(r.path, r.failed.sha)) { r.failed = { ...r.failed, how: "not saved", why: "after a restart the record didn't hold the save that wasn't confirmed" }; moved = true; }
      else if (confirm(r.path)) { moved = true; continue; }
    }
    recs.set(key, r);
  }
  // every copy brought to the state shown now, so an older one can't come back
  if (moved || unread || files.length > 1) keep();
  changed();
}

let retry: ReturnType<typeof setTimeout> | null = null;
/** how long until a list no copy of which could be written is tried again */
export const keepRetry = { ms: 30_000 };
function keep() {
  const out: Record<string, Rec> = {};
  for (const [key, r] of recs) if (r.failed) out[key] = r;
  version = Math.max(Date.now(), version + 1);
  const text = JSON.stringify({ at: version, recs: out });
  let kept = !stores.length;
  for (const f of stores) {
    const r = write(f, text, 0o600);
    if (r.saved !== "saved") log.error("saves: the list of saves still waiting wasn't saved as asked", { cause: r.error?.message ?? r.saved, saved: r.saved, file: f });
    else kept = true;
  }
  // no copy could be written: tried again until one is, so a restart doesn't lose what waits
  if (!kept && !retry) { retry = setTimeout(() => { retry = null; keep(); }, keepRetry.ms); retry.unref?.(); }
}

/** The service's lists of saves still waiting: in its data folder, and a spare one off that disk (the user's runtime
 *  folder, else the system's temp folder), named for that data folder. */
export const storesFor = (data: string, env: Record<string, string | undefined> = process.env) => [join(data, "saves.json"),
  join(env.XDG_RUNTIME_DIR?.startsWith("/") ? env.XDG_RUNTIME_DIR : tmpdir(), `shepherdr-saves-${shaOf(resolve(data)).slice(0, 12)}.json`)];
const COPY_END = "--saves-copy--";
/** Shell: each copy of the list of saves still waiting of the service whose data folder is `data` (a shell word),
 *  wherever storesFor() may have put it there, each followed by a line of its own. */
export const listsSh = (data: string) => `h=$(printf %s ${data} | { sha256sum 2>/dev/null || shasum -a 256; } | cut -c1-12)
for f in ${data}/saves.json "\${XDG_RUNTIME_DIR:-/nonexistent}/shepherdr-saves-$h.json" "/run/user/$(id -u)/shepherdr-saves-$h.json" "\${TMPDIR:-/tmp}/shepherdr-saves-$h.json" "/tmp/shepherdr-saves-$h.json"; do
  [ -e "$f" ] || continue; cat "$f" 2>/dev/null || printf '\\n%s' unreadable; printf '\\n%s\\n' '${COPY_END}'
done; exit 0`;
/** Shell, run on another machine: its service's lists of saves still waiting. */
export const SAVES_THERE = `${SH}${listsSh('"$SHEP_SERVICE"')}`;

/** Another machine's records still waiting, from its copies of the list (SAVES_THERE's output; read over herdr-core
 *  by the serving one: a save its settings sync couldn't make here shows in the app it serves). The newest copy
 *  counts; none: nothing waits there. While a copy there can't be read, nothing known before is cleared. */
export function useThere(machine: string, out: string) {
  const texts = out.split(COPY_END).map((t) => t.trim()).filter(Boolean);
  const { list, unread } = newest(texts);
  if (!list && unread) return;
  const before = JSON.stringify(there.get(machine) ?? {});
  const now: Record<string, Rec> = unread ? { ...there.get(machine) } : {};
  for (const [k, r] of Object.entries(list?.recs ?? {})) if (r?.failed && typeof r.kind === "string" && typeof r.what === "string") now[k] = r;
  if (Object.keys(now).length) there.set(machine, now); else there.delete(machine);
  if (JSON.stringify(now) !== before) changed();
}

/** Saves a record of a kind (`kind`: its id; `what`: its name for the person, "Your answers"), as write() does, and
 *  keeps how it went: a failure shows in the warnings line until that record's next confirmed save. */
export function save(kind: string, what: string, path: string, text: string | Uint8Array, mode?: number, now = Date.now): Saved {
  path = resolve(path);
  const key = `${kind}:${basename(path)}`;
  const rec = known(kind, what, key, path);
  const r = write(path, text, mode);
  return noted(kind, what, key, r, now, rec, r.saved === "not confirmed" ? shaOf(text) : undefined);
}

/** How a save went that isn't write()'s: one that failed before it could be written (refused()), or one on another
 *  machine (`key`: <kind>:<machine>:<path>; savedBy()). `sha`: what a save left in place but unconfirmed wrote. */
export function noted(kind: string, what: string, key: string, r: { saved: Saved; error?: Error }, now = Date.now, rec = known(kind, what, key), sha?: string): Saved {
  const was = JSON.stringify(rec.failed ? [rec.failed.how, rec.failed.sha] : null);
  rec.kind = kind; rec.what = what;
  if (r.saved === "saved") { rec.last = now(); delete rec.failed; }
  else {
    rec.failed = { how: r.saved, since: rec.failed?.since ?? now(), why: r.error?.message ?? "", ...(sha ? { sha } : {}) };
    log.error(`${what}: ${r.saved === "not saved" ? "not saved" : "save not confirmed"}`, { cause: rec.failed.why, file: rec.path ?? key });
  }
  if (was !== JSON.stringify(rec.failed ? [rec.failed.how, rec.failed.sha] : null)) { keep(); changed(); }
  return r.saved;
}

/** How a script's write on machine `on` went (`rel`: the record there), by its exit code (savedBy()); null when it
 *  had nothing of ours to write. */
export function ranThere(kind: string, what: string, on: string, rel: string, code: number, now = Date.now): Saved | null {
  const saved = savedBy(code);
  if (saved) noted(kind, what, `${kind}:${on}:${rel}`, { saved, error: new Error(`exit ${code} on ${on}`) }, now);
  return saved;
}

/** A hand-off file its caller puts in place itself, so as never to replace one there (an answer, linked in; how it
 *  ended, made only when none is): `bytes` syncs the file before it is placed (throws: not saved). `placed` syncs its
 *  folder after and keeps how it went, or how it failed. Hand-offs are taken and gone: one record per kind and
 *  folder, so the next one confirmed clears it. */
export function bytes(path: string) {
  step("file-sync", path);
  const fd = openSync(path, "r");
  try { fsyncSync(fd); } finally { closeSync(fd); }
}
export function placed(kind: string, what: string, path: string, failed?: { how: Saved; error: Error }, now = Date.now): Saved {
  const d = dirname(resolve(path));
  let r: { saved: Saved; error?: Error } = failed ? { saved: failed.how, error: failed.error } : { saved: "saved" };
  if (!failed) try { dirs(d); } catch (e) { r = { saved: "not confirmed", error: e as Error }; }
  return noted(kind, what, `${kind}:${basename(d)}/`, r, now);
}

/** A save that failed before it was written: not saved, flagged as any other. */
export function refused(kind: string, what: string, path: string, error: Error, now = Date.now) {
  path = resolve(path);
  const key = `${kind}:${basename(path)}`;
  return noted(kind, what, key, { saved: "not saved", error }, now, known(kind, what, key, path));
}

function known(kind: string, what: string, key: string, path?: string): Rec {
  let r = recs.get(key);
  if (!r) {
    // when it was last saved before this service knew it: the file's own time, read before this write (none: there
    // was none before); one on another machine: not known
    let last: number | null | undefined;
    if (path) { try { last = statSync(path).mtimeMs; } catch { last = null; } }
    r = { kind, what, last };
    recs.set(key, r);
  }
  if (path) r.path = path;
  return r;
}

/** As save(), and a save that failed throws (the record on disk is as it was): for a caller that tells the person.
 *  One not confirmed is in place, so it goes on (the warnings line says it). */
export function saveOrThrow(kind: string, what: string, path: string, text: string | Uint8Array, mode?: number) {
  const r = save(kind, what, path, text, mode);
  if (r === "not saved") throw new Error(`${what}: not saved, try again. ${recs.get(`${kind}:${basename(resolve(path))}`)?.failed?.why ?? ""}`.trim());
  return r;
}

// "Tue 9:12" within the week; "Nov 3" past it (machine-system.ts's seenWords)
const at = (t: number, now: number) => (now - t < 6 * 86_400_000 ? when(t) : new Date(t).toLocaleDateString("en-US", { month: "short", day: "numeric" }));

/** The warnings line's save entries: one for each kind with a record whose last save failed or couldn't be
 *  confirmed, here or in another machine's service, from the first of them to fail; "not saved" when any wasn't, and
 *  the oldest last save among them. */
export function saveWarnings(now = Date.now()): { id: string; kind: "save"; text: string }[] {
  const byKind = new Map<string, Rec[]>();
  const all = [...recs.values(), ...[...there.values()].flatMap((o) => Object.values(o))];
  for (const r of all) if (r.failed) byKind.set(r.kind, [...(byKind.get(r.kind) ?? []), r]);
  return [...byKind.entries()].map(([kind, rs]) => {
    const since = Math.min(...rs.map((r) => r.failed!.since));
    const how = rs.some((r) => r.failed!.how === "not saved") ? "not saved" : "save not confirmed";
    const lasts = rs.map((r) => r.last);
    const known = lasts.filter((t): t is number => typeof t === "number");
    const last = lasts.some((t) => t === undefined) ? "last save unknown"
      : known.length ? `last saved ${at(Math.min(...known), now)}` : "never saved before";
    // short, so a phone's two lines hold it: what, how, then when it was last saved
    return { id: `save:${kind}:${since}`, kind: "save" as const, text: `${rs[0]!.what}: ${how} · ${last}` };
  }).concat(unreadSince === null ? [] : [{ id: `save:list:${unreadSince}`, kind: "save" as const, text: "Earlier save warnings: unreadable after a restart" }]);
}

/** Tests: forget every record's last save. */
export const forget = () => { recs.clear(); there.clear(); confirmed.clear(); stores = []; version = 0; unreadSince = null; if (retry) clearTimeout(retry); retry = null; };
