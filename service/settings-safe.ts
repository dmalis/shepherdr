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
//   push). herdr-task's twin: mods/tasks/bin/herdr_task/settings_safe.py, the same rules.
import { copyFileSync, existsSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";

export const BACKUPS = 5;
export class SettingsEmptied extends Error {}

const isObj = (o: unknown): o is Record<string, unknown> => !!o && typeof o === "object" && !Array.isArray(o);
const filled = (v: unknown): boolean => (isObj(v) ? Object.values(v).some(filled) : Array.isArray(v) ? v.length > 0 : v !== undefined && v !== null);
// what only says which copy a file is, never a setting
const MARKS = new Set(["version", "pushed_from", "here"]);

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

/** `after` is `before` wiped: more than one entry lost whole (two repos, a section of several), or emptied when it
 *  held more than one row. */
export function wiped(before: unknown, after: unknown): boolean {
  if (!holds(before)) return false;
  return lost(before, after).length > 1 || (!holds(after) && Object.entries(before as object).reduce((n, [k, v]) => n + (MARKS.has(k) ? 0 : rows(v)), 0) > 1);
}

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

/** Writes a settings file whole (a temporary file renamed onto it), the one before kept as .1. Refuses (SettingsEmptied)
 *  to wipe it, or to write over it while it can't be read, unless `reset`: the person's own action asked for it. */
export function writeSettingsFile(path: string, next: unknown, { reset = false, tmp = "web-tmp", mode }: { reset?: boolean; tmp?: string; mode?: number } = {}) {
  if (!reset && existsSync(path)) {
    let before: unknown;
    try { before = JSON.parse(readFileSync(path, "utf8")); }
    catch { throw new SettingsEmptied(`Not written: the settings file can't be read now (${path}). Nothing was changed.`); }
    if (wiped(before, next)) {
      const gone = lost(before, next);
      throw new SettingsEmptied(`Not written: that would drop ${gone.length ? gone.join(", ") : "every setting"} from the settings file (${path}). A reset is the person's own action.`);
    }
  }
  backUp(path);
  writeFileSync(`${path}.${tmp}`, JSON.stringify(next, null, 2) + "\n", mode === undefined ? undefined : { mode });
  renameSync(`${path}.${tmp}`, path);
}

/** A shell step for a write on another machine (`f` set to its settings file): its file before kept as .1 to .5. A
 *  backup that fails ends the script (exit 4) before anything is written. */
export const BACKUP_SH = `if [ -f "$f" ]; then rm -f "$f.${BACKUPS}" || exit 4; i=${BACKUPS - 1}; while [ $i -ge 1 ]; do `
  + `if [ -f "$f.$i" ]; then mv -f "$f.$i" "$f.$((i + 1))" || exit 4; fi; i=$((i - 1)); done; cp -p "$f" "$f.1" || exit 4; fi; `;
