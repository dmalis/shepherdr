// The settings file's one safe write (dmalis/shepherdr, "Settings wipe: find, prevent"). On 2026-11-29 a machine that
// serves from another one read its own settings as {"version": 1}, and its settings sync took that for the person
// removing every setting: the host's file, and so every machine's, went back to Herdr's defaults. So every write of a
// settings file here goes through this:
// - never an emptied file: one that lost every Everywhere key, or every setting, unless the person's own action asked
//   for a reset;
// - the file before is kept, the last five as settings.json.1 (newest) to .5;
// - a copy for another machine is never sent emptied (pushRefused; service/sync.ts and the window's push).
import { copyFileSync, existsSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";

export const BACKUPS = 5;
export class SettingsEmptied extends Error {}

const isObj = (o: unknown): o is Record<string, unknown> => !!o && typeof o === "object" && !Array.isArray(o);
const filled = (v: unknown) => (isObj(v) ? Object.values(v).some(filled) : Array.isArray(v) ? v.length > 0 : v !== undefined && v !== null);
// what only says which copy a file is, never a setting
const MARKS = new Set(["version", "pushed_from", "here"]);

/** Whether a settings file holds any setting at all (Everywhere's, a machine's, a space's or a repo's). */
export function holds(file: unknown): boolean {
  return isObj(file) && Object.entries(file).some(([k, v]) => !MARKS.has(k) && filled(v));
}
const everywhere = (file: unknown) => (isObj(file) && isObj(file.everywhere) ? Object.keys(file.everywhere).length : 0);
const leaves = (v: unknown): number => (isObj(v) ? Object.values(v).reduce((n: number, x) => n + leaves(x), 0) : filled(v) ? 1 : 0);
const settings = (file: unknown) => (isObj(file) ? Object.entries(file).reduce((n, [k, v]) => n + (MARKS.has(k) ? 0 : leaves(v)), 0) : 0);

/** `after` is `before` emptied: every setting gone when there were several, or every Everywhere section gone when
 *  there were several. One change in Settings changes one row, so it never does either: taking the one last setting
 *  back to its default still writes. */
export function emptied(before: unknown, after: unknown): boolean {
  if (!holds(before)) return false;
  return (!holds(after) && settings(before) > 1) || (everywhere(before) > 1 && everywhere(after) === 0);
}

/** A copy for another machine that holds no setting is never sent (an emptied file would empty that machine too). */
export const pushRefused = (file: unknown) => !holds(file);

function current(path: string): unknown {
  try { return JSON.parse(readFileSync(path, "utf8")); } catch { return undefined; }
}

/** Keeps `path` as path.1, the older ones moved down to .5 (the oldest goes). */
export function backUp(path: string) {
  if (!existsSync(path)) return;
  rmSync(`${path}.${BACKUPS}`, { force: true });
  for (let i = BACKUPS - 1; i >= 1; i--) if (existsSync(`${path}.${i}`)) renameSync(`${path}.${i}`, `${path}.${i + 1}`);
  copyFileSync(path, `${path}.1`);
}

/** Writes a settings file whole (a temporary file renamed onto it), the one before kept as .1. Refuses to empty it
 *  (SettingsEmptied) unless `reset`: the person's own action asked for Herdr's defaults. An unreadable file there is
 *  kept as it is too: whatever it held, the person may still want it back. */
export function writeSettingsFile(path: string, next: unknown, { reset = false, tmp = "web-tmp", mode }: { reset?: boolean; tmp?: string; mode?: number } = {}) {
  const before = current(path);
  if (!reset && emptied(before, next))
    throw new SettingsEmptied(`Not written: that would empty the settings file (${path}). A reset is the person's own action.`);
  if (!reset && before === undefined && existsSync(path) && !holds(next))
    throw new SettingsEmptied(`Not written: the settings file can't be read now (${path}), and the change holds no setting.`);
  backUp(path);
  writeFileSync(`${path}.${tmp}`, JSON.stringify(next, null, 2) + "\n", mode === undefined ? undefined : { mode });
  renameSync(`${path}.${tmp}`, path);
}

/** A shell step for a write on another machine (`f` set to its settings file): its file before kept as .1 to .5. */
export const BACKUP_SH = `if [ -f "$f" ]; then rm -f "$f.${BACKUPS}"; i=${BACKUPS - 1}; while [ $i -ge 1 ]; do `
  + `if [ -f "$f.$i" ]; then mv -f "$f.$i" "$f.$((i + 1))"; fi; i=$((i - 1)); done; cp -p "$f" "$f.1"; fi; `;
