// The settings file's one safe write (dmalis/shepherdr#516). On 2026-11-29 a throwaway service's settings sync read
// its own empty copy as the person removing every setting and wrote that over the real file, and every machine went
// back to Herdr's defaults; later a change written from a refused read dropped the file's whole `repos`. So every
// write of a settings file here goes through this:
// - never a wiped file (wiped()): one that lost more than one entry (a repo's, a space's, a machine's or an
//   Everywhere section: a whole top-level section with them), or one emptied that held more than one row, unless the
//   person's own action asked for a reset. One change in Settings changes one row, so it never does either: putting
//   an entry's last row back to its default still writes;
// - never over a file that can't be read now;
// - the file before is kept, the last five as settings.json.1 (newest) to .5;
// - a copy for another machine that holds no setting is never sent (pushRefused; service/sync.ts and the window's
//   push). shepherdr-task's twin: mods/tasks/bin/shepherdr_task/settings_safe.py, the same rules.
import { createHash } from "node:crypto";
import { copyFileSync, existsSync, readFileSync, renameSync, rmSync } from "node:fs";
import { refused, saveOrThrow, write } from "./saves.ts";
import { taskCommand } from "./paths.ts";
import { spawnSync } from "./spawn.ts";
import { log } from "./logs.ts";

export const BACKUPS = 5;
export class SettingsEmptied extends Error {}
/** A setting request's Set found its setting changed since its card showed (Through's expect): the message is the
 *  developer's words; nothing was written. */
export class StaleSetting extends Error {}

const isObj = (o: unknown): o is Record<string, unknown> => !!o && typeof o === "object" && !Array.isArray(o);
const filled = (v: unknown): boolean => (isObj(v) ? Object.values(v).some(filled) : Array.isArray(v) ? v.length > 0 : v !== undefined && v !== null);
// what only says which copy a file is, never a setting
// (revision: the authority boundary's counter, below)
const MARKS = new Set(["version", "pushed_from", "here", "revision"]);

/** Whether a settings file holds any setting at all (Everywhere's, a machine's, a space's or a repo's). */
export function holds(file: unknown): boolean {
  return isObj(file) && Object.entries(file).some(([k, v]) => !MARKS.has(k) && filled(v));
}
/** The file's entries that hold something, "<section>/<key>": each repo, space, machine and Everywhere section. */
export function entries(file: unknown): string[] {
  if (!isObj(file)) return [];
  return Object.entries(file).flatMap(([k, v]) => (MARKS.has(k) || !filled(v) ? []
    : isObj(v) ? Object.entries(v).filter(([, x]) => filled(x)).map(([id]) => `${k}/${id}`) : [k]));
}
// a Settings row: an agent pick ({agent, model, ...}) is one, else each value
const rows = (v: unknown): number => (isObj(v) ? ("agent" in v ? (filled(v) ? 1 : 0) : Object.values(v).reduce((n: number, x) => n + rows(x), 0)) : filled(v) ? 1 : 0);
/** The entries `before` held that `after` lost whole. */
export const lost = (before: unknown, after: unknown) => { const now = new Set(entries(after)); return entries(before).filter((e) => !now.has(e)); };

const at = (file: any, entry: string) => { const i = entry.indexOf("/"); return i < 0 ? file?.[entry] : file?.[entry.slice(0, i)]?.[entry.slice(i + 1)]; };

/** `after` is `before` wiped: more than one entry lost whole (two repos, a section of several), one of several rows
 *  lost whole at once, or emptied when it held more than one row. `allow`: the entries the person's own change was in
 *  (Reset shortcuts, a repo's last row), which may go. */
export function wiped(before: unknown, after: unknown, allow: string[] = []): boolean {
  if (!holds(before)) return false;
  const gone = lost(before, after).filter((e) => !allow.includes(e));
  if (gone.length > 1 || gone.some((e) => rows(at(before, e)) > 1)) return true;
  const kept = entries(before).filter((e) => !allow.includes(e)).reduce((n, e) => n + rows(at(before, e)), 0);
  return !holds(after) && kept > 1;
}

// ---- who wrote it: a file's checksum, written beside it by each write here (settings.json.sum) --------------------
// The settings sync trusts a copy whose checksum matches (each write here was checked); a copy something else wrote (an
// older Shepherdr, a test's, a hand edit) is checked again by wiped() before its removals count.
export const sum = (text: string) => createHash("sha256").update(text).digest("hex");
/** The file at `path` is as a write here left it: its sum is one the checksum holds (while a write here is under way,
 *  it holds the file's sum before and after: dmalis/shepherdr#599). */
export function vouched(path: string): boolean {
  try { return sumHolds(readFileSync(`${path}.sum`, "utf8"), readFileSync(path, "utf8")); } catch { return false; }
}
/** A checksum file's text vouches for `text` (here, or read from another machine: settings sync). */
export const sumHolds = (sums: string | null, text: string | null) =>
  sums !== null && text !== null && sums.split("\n").map((l) => l.trim()).includes(sum(text));

/** A copy for another machine that holds no setting is never sent (an emptied file would empty that machine too). */
export const pushRefused = (file: unknown) => !holds(file);

/** Keeps `path` as path.1, the older ones moved down to .5 (the oldest goes). Throws when it can't: then nothing is
 *  written. */
export function backUp(path: string) {
  if (!existsSync(path)) return;
  rmSync(`${path}.${BACKUPS}`, { force: true });
  for (let i = BACKUPS - 1; i >= 1; i--) if (existsSync(`${path}.${i}`)) renameSync(`${path}.${i}`, `${path}.${i + 1}`);
  copyFileSync(path, `${path}.1`);
}

// ---- the authority keys' boundary (layer 10, part 10b; mods/tasks/bin/shepherdr_task/authority.py) -----------------
/** Its switch: Everywhere's plugins_on, read from the settings file being written (off when it can't be read). */
export const BOUNDARY = "settlement";
export function boundaryOn(path: string): boolean {
  try {
    const e = JSON.parse(readFileSync(path, "utf8"))?.everywhere ?? {};
    return Array.isArray(e.plugins_on) && e.plugins_on.includes(BOUNDARY) && !(Array.isArray(e.plugins_off) && e.plugins_off.includes(BOUNDARY));
  } catch { return false; }
}
/** Who saves (the boundary's temp name and words) and the copy the writer started from: the authority keys where
 *  `next` differs from `base` are its own edits; the rest are kept as the file holds them under the boundary's lock.
 *  No base: no authority key moves (the settings keeper).
 *  expect (#928's follow-up, a setting request's Set): the value its card was asked over, checked by `_settings-save`
 *  under the file's lock in the same step as the write (person_ask.expected), with the switch on or off; a setting
 *  changed since throws StaleSetting and writes nothing, as does one past `until` (ms: the claim on its card ran
 *  out). Only its own edits are written, over the file as it is under the lock (settings_safe.applied). */
export type Expect = { key: string; was: unknown; repo: string; space: string | null; until?: number };
export type Through = { base?: unknown; writer?: string; expect?: Expect | null };

/** The save through the boundary: `shepherdr-task _settings-save`, the one writer of the file's authority keys and of
 *  their copy in the conversation store. Throws SettingsEmptied with its words when refused (nothing written). */
function throughBoundary(path: string, next: unknown, o: { reset: boolean; allow: string[]; trusted: boolean; base: unknown; writer: string; expect?: Expect | null }) {
  const r = spawnSync([taskCommand(), "_settings-save"], { stdin: Buffer.from(JSON.stringify({ path, next, ...o })), stdout: "pipe", stderr: "pipe" });
  let out: any = null;
  try { out = JSON.parse(r.stdout.toString().trim().split("\n").pop() || ""); } catch {}
  if (out?.ok) return;
  if (out?.stale && typeof out.error === "string") throw new StaleSetting(out.error);
  const why = out?.error ?? (r.stderr.toString().trim().split("\n").pop() || `exit ${r.exitCode}`);
  // saved, its copy for settles not committed: settles wait until it is caught up (authority.ready)
  if (out?.saved) { log.warn("settings: saved, its copy for settles not committed", { cause: why }); return; }
  // a refusal (a wipe, an unreadable file) wrote nothing; anything else is a save that failed: flagged (#599)
  if (!out?.refused) refused("settings", "Settings", path, new Error(why));
  throw new SettingsEmptied(`Not written: ${why.replace(/^Not written: /, "")} (${path}). Nothing was changed.`);
}

/** Writes a settings file whole (a temporary file renamed onto it), the one before kept as .1, its checksum beside it.
 *  Refuses (SettingsEmptied) to wipe it (wiped(), `allow` as there), or to write over it while it can't be read,
 *  unless `reset`: the person's own action asked for it. `trusted`: the removals come from a copy a write here left
 *  (the settings sync), so only an unreadable file refuses. With the boundary's switch on, the save is the boundary's
 *  (`base`, `writer`: Through). */
export function writeSettingsFile(path: string, next: unknown, { reset = false, allow = [], trusted = false, tmp = "web-tmp", mode, base = null, writer = "page", expect = null }:
  { reset?: boolean; allow?: string[]; trusted?: boolean; tmp?: string; mode?: number } & Through = {}) {
  // a write bound to the value it expects is checked and saved in one step under the file's lock, switch on or off
  if (expect) return throughBoundary(path, next, { reset, allow, trusted, base, writer, expect });
  if (boundaryOn(path)) return throughBoundary(path, next, { reset, allow, trusted, base, writer });
  if (!reset && existsSync(path)) {
    let before: unknown;
    try { before = JSON.parse(readFileSync(path, "utf8")); }
    catch { throw new SettingsEmptied(`Not written: the settings file can't be read now (${path}). Nothing was changed.`); }
    if (!trusted && wiped(before, next, allow)) {
      const gone = lost(before, next).filter((e) => !allow.includes(e));
      throw new SettingsEmptied(`Not written: that would drop ${gone.length ? gone.join(", ") : "every setting"} from the settings file (${path}). A reset is the person's own action.`);
    }
  }
  // dmalis/shepherdr#599: a copy that can't be kept stops the write: not saved, and flagged so
  try { backUp(path); } catch (e) { refused("settings", "Settings", path, e as Error); throw e; }
  const text = JSON.stringify(next, null, 2) + "\n";
  // dmalis/shepherdr#599: each confirmed on disk (saves.ts); one not saved throws as before, one not confirmed is in
  // place and shows in the warnings line. The file is vouched for throughout, so the keeper never puts its last copy
  // back over a write here: first the checksum holds the file's sum as it is and the new one (one that can't be
  // written stops it all, the file as it was); then the file; then the checksum holds the new sum alone (one that
  // can't be written leaves both: the file is still vouched for). `tmp` named the temp file once: saves.ts names its
  // own.
  void tmp;
  // the file's sum as it is, only when it is vouched for: an unchecked file (a wipe the keeper hasn't put back) is
  // never vouched for by a write that then fails
  let was = "";
  try { if (vouched(path)) was = sum(readFileSync(path, "utf8")); } catch {}
  saveOrThrow("settings", "Settings", `${path}.sum`, [was, sum(text)].filter(Boolean).join("\n") + "\n", 0o600);
  saveOrThrow("settings", "Settings", path, text, mode);
  const r = write(`${path}.sum`, sum(text) + "\n", 0o600);
  if (r.saved !== "saved") log.warn("settings: its checksum keeps the sum before too", { cause: r.error?.message ?? r.saved });
}

/** A shell step for a write on another machine (`f` set to its settings file): its file before kept as .1 to .5. A
 *  backup that fails ends the script (exit 4) before anything is written. */
export const BACKUP_SH = `if [ -f "$f" ]; then rm -f "$f.${BACKUPS}" || exit 4; i=${BACKUPS - 1}; while [ $i -ge 1 ]; do `
  + `if [ -f "$f.$i" ]; then mv -f "$f.$i" "$f.$((i + 1))" || exit 4; fi; i=$((i - 1)); done; cp -p "$f" "$f.1" || exit 4; fi; `;
