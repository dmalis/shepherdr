// Settings in step with the machine that serves the web app (Serve from, core/host.js). The host holds the truth:
// the settings file (~/.config/shepherdr/settings.json) and the role instructions (~/.config/herdr-core/templates/*.md). This machine's window and
// shepherdr-task go on reading and writing their own copies here, so every 5 s, while the host can be reached, this
// service merges the two: each side's own changes since they were last the same go to the other (the host's when both
// changed one). The file is moved between the two machines' names (core/host.js relocateSettings); what they were
// last is kept in host-base.json in the service's folder. The host itself, or no host set: nothing to do.
import { existsSync, readFileSync, writeFileSync, renameSync, mkdirSync } from "node:fs";
import { join, dirname, resolve } from "node:path";
import type { Hub } from "./hub.ts";
import type { Host } from "./host.ts";
import { DATA, HOME, settingsFile, throwaway, underTest, where, writableSettings } from "./paths.ts";
import { BACKUP_SH, boundaryOn, entries, holds, lost, sum, sumHolds, vouched, wiped, writeSettingsFile } from "./settings-safe.ts";
import { putBack, SYNC_TMP } from "./settings-keeper.ts";
import { CONFIRM_SH, putSh, ranThere, saveOrThrow } from "./saves.ts";
import * as HC from "../core/host.js";
import { SH, TEMPLATES_SH } from "../core/paths.js";

const { relocateSettings, merge3 } = HC as any;
const REL = ".herdr/shepherdr.json";   // the settings file: its old place, as a name (read and written through SH)
const TEMPLATES = ["assistant.md", "worker.md", "reviewer.md"];
const TPL_REL = ".config/herdr-core/templates";   // a template's name here; on each machine it is where herdr-core reads it (#1182)
const TPL_SH = TEMPLATES_SH + 'f="$SHEP_TEMPLATES/$(basename "$1")"; ';
/** The script that writes a file on the host whole ($1: its name; stdin: its text; $2: the settings file's sum).
 *  dmalis/shepherdr#599: each a synced temp file renamed in (exit 1 when it can't be), then its folder synced (exit 5:
 *  in place, not confirmed). The settings file is vouched for throughout, as settings-safe.ts writes it here: first
 *  its checksum holds the file's sum as it is and the new one, then the file, then the new sum alone (one that can't
 *  be written leaves both). The outcome is kept here; the serving service reads it (saves.ts useThere). */
export const writeThere = (rel: string) => {
  // the settings file there: its copy before kept as .1 to .5 (settings-safe.ts)
  const to = rel === REL ? SH + 'f="$SHEP_SETTINGS"; ' + BACKUP_SH : rel.startsWith(`${TPL_REL}/`) ? TPL_SH : 'f="$1"; ';
  // the settings file goes through its own temporary name: "$f.host-tmp" is the fence there against an older
  // Shepherdr's write (settings-keeper.ts)
  const tmp = rel === REL ? SYNC_TMP : "host-tmp";
  const file = putSh("$f", "cat", tmp);
  // one line after SH: the settings keeper's test runs it on its own against a fenced file
  const body = rel !== REL ? file : `was=$({ sha256sum "$f" 2>/dev/null || shasum -a 256 "$f" 2>/dev/null; } | cut -c1-64); `
    // only a file vouched for keeps its sum: an unchecked one (a wipe a repair is writing over) never gains one
    + `{ [ -n "$was" ] && grep -qx "$was" "$f.sum" 2>/dev/null; } || was=; `
    + `${putSh("$f.sum", "printf '%s\\n' $was \"$2\"", "host-tmp")}; ${file}; `
    + `{ printf '%s\\n' "$2" > "$f.sum.host-tmp" && synced "$f.sum.host-tmp" && mv -f "$f.sum.host-tmp" "$f.sum"; } || rm -f "$f.sum.host-tmp"`;
  return `${to}${CONFIRM_SH}mkdir -p "$(dirname "$f")" || exit 1; umask 077; ${body}; confirm "$(dirname "$f")"`;
};
const BASE = join(DATA, "host-base.json");
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

function readJson(path: string): any {
  try { return JSON.parse(readFileSync(path, "utf8")); } catch (e: any) { return e?.code === "ENOENT" ? null : undefined; }
}
function writeAtomic(path: string, text: string, instructions = false) {
  // a test writes only throwaway files, never the person's home (their templates, their settings)
  if (underTest() && resolve(path).startsWith(`${resolve(HOME)}/`)) throw new Error("A test may not write the real home folder.");
  mkdirSync(dirname(path), { recursive: true });
  // dmalis/shepherdr#599: the role instructions are the person's words: confirmed on disk (saves.ts)
  if (instructions) { saveOrThrow("templates", "Instructions", path, text, 0o600); return; }
  writeFileSync(`${path}.host-tmp`, text, { mode: 0o600 });
  renameSync(`${path}.host-tmp`, path);
}
// a settings file as it reads here, without what only a pushed copy has, and its revision (each machine's own count:
// authority.py, never synced)
const own = (f: any) => { const { pushed_from: _p, here: _h, revision: _r, ...rest } = f ?? {}; return rest; };
/** Layer 10b: a synced copy saved on the host through its own authority boundary, never a whole-file write: only the
 *  keys this round changed against the host's copy it read (`base`) move there; an authority key saved there since is
 *  kept. Exit 0 saved; 1 refused (its words); anything else: that Shepherdr can't (too old). */
const SAVE_THERE = 'PATH="$HOME/.local/bin:$PATH"; exec shepherdr-task _settings-save';

export class Sync {
  private busy = false;
  /** what the last round did, for doctor and the log */
  last: { at: number; error: string | null } = { at: 0, error: null };

  constructor(private hub: Hub, private host: Host) {}

  start() { setInterval(() => void this.round(), 5000); }

  /** A file on the host (its home), or null when there is none; throws when it can't be read now. */
  private async read(on: string, rel: string): Promise<string | null> {
    if (rel === REL) {
      // the settings file wherever the host keeps it (its Shepherdr folders, or ~/.herdr on an older one)
      const r = await this.hub.call<{ code: number; stdout: string; stderr: string }>("machine.exec", { on, argv: ["sh", "-c", SH + '[ -e "$SHEP_SETTINGS" ] || exit 3; cat "$SHEP_SETTINGS"'], timeout: 20 }, 25_000);
      if (r.code === 3) return null;
      if (r.code !== 0) throw new Error("couldn't read the settings there");
      return Buffer.from(r.stdout ?? "", "base64").toString("utf8");
    }
    if (rel.startsWith(`${TPL_REL}/`)) {
      const r = await this.hub.call<{ code: number; stdout: string; stderr: string }>("machine.exec", { on, argv: ["sh", "-c", TPL_SH + '[ -e "$f" ] || exit 3; cat "$f"', "sh", rel], timeout: 20 }, 25_000);
      if (r.code === 3) return null;
      if (r.code !== 0) throw new Error(`couldn't read ${rel} there`);
      return Buffer.from(r.stdout ?? "", "base64").toString("utf8");
    }
    try { return (await this.hub.call<{ text: string }>("file.read", { path: rel, on }, 10_000)).text; }
    catch (err) { if ((err as any).kind === "not_found") return null; throw err; }
  }

  /** The settings file's checksum on the host (settings-safe.ts: what a checked write left), or null. */
  private async readSum(on: string): Promise<string | null> {
    const r = await this.hub.call<{ code: number; stdout: string }>("machine.exec", { on, argv: ["sh", "-c", SH + '[ -e "$SHEP_SETTINGS.sum" ] || exit 3; cat "$SHEP_SETTINGS.sum"'], timeout: 20 }, 25_000);
    return r.code === 0 ? Buffer.from(r.stdout ?? "", "base64").toString("utf8").trim() : null;
  }

  /** Writes a file on the host whole (a temporary file, then renamed: never half-written). */
  private async write(on: string, rel: string, text: string) {
    // a test never writes another machine's settings or templates
    if (underTest() || throwaway()) throw new Error("A test may not write another machine's files.");
    const r = await this.hub.call<{ code: number }>("machine.exec", { on, argv: ["sh", "-c", writeThere(rel), "sh", rel, sum(text)],
      input: Buffer.from(text).toString("base64"), timeout: 20 }, 25_000);
    const [kind, what] = rel === REL ? ["settings", "Settings"] : ["templates", "Instructions"];
    ranThere(kind, what, on, rel, r.code);
    if (r.code !== 0 && r.code !== 5) throw new Error(`couldn't write ${rel} there`);
  }

  /** The settings file saved on the host through its boundary (SAVE_THERE). The removals were checked here (wiped). */
  private async saveThere(on: string, next: unknown, base: unknown) {
    if (underTest() || throwaway()) throw new Error("A test may not write another machine's files.");
    const r = await this.hub.call<{ code: number; stdout: string }>("machine.exec", { on, argv: ["sh", "-c", SAVE_THERE],
      input: Buffer.from(JSON.stringify({ next, base, trusted: true, writer: "sync" })).toString("base64"), timeout: 30 }, 35_000);
    let out: any = null;
    try { out = JSON.parse(Buffer.from(r.stdout ?? "", "base64").toString("utf8").trim().split("\n").pop() || ""); } catch {}
    ranThere("settings", "Settings", on, REL, r.code === 0 || out?.saved ? 0 : 1);
    if (r.code === 0 || out?.saved) return;
    throw new Error(out?.error ? `Not synced: ${on} refused it: ${out.error}` : `Not synced: ${on}'s Shepherdr is too old to keep settings in step with.`);
  }

  async round() {
    if (this.busy || this.host.serving() || !this.host.reachable()) return;
    const on = this.host.hubName();
    if (typeof on !== "string" || !this.host.hostNode) return;
    // #539: a host too old to have the settings guard is no one to keep settings in step with (the warnings line says
    // to update it, settings-keeper.ts)
    if (!this.host.hostNode.settingsGuard) { this.last = { at: Date.now(), error: `Not synced: ${on}'s Shepherdr is too old to keep settings in step with.` }; return; }
    // layer 10b: through the host's boundary when it takes settings no other way, or when this machine's is on (a raw
    // write there would pass its lock); a host that can't is too old, never written around
    const viaBoundary = !!this.host.hostNode.settingsFenced || boundaryOn(settingsFile());
    if (viaBoundary && !this.host.hostNode.settingsBoundary) { this.last = { at: Date.now(), error: `Not synced: ${on}'s Shepherdr is too old to keep settings in step with.` }; return; }
    // both machines' names, once, before anything is read (#539: 3.2.20 named them part-way through its round; a link
    // that came back meanwhile named no machine, and every repo, space and machine entry read as removed). What either
    // side can't name goes as "@<id>" (core/host.js renamer), never dropped
    const back = this.host.fromHost(true), there = this.host.toHost(true);
    if (back(null) === undefined || there(null) === undefined) return;
    this.busy = true;
    try {
      const base = readJson(BASE) ?? {};
      const was = JSON.stringify(base);
      // the settings file
      const mine = readJson(settingsFile());
      const text = await this.read(on, REL);
      let theirsRaw: any = null;
      try { theirsRaw = text === null ? {} : JSON.parse(text); } catch { theirsRaw = undefined; }
      // either side half-written or broken: wait for the next round, never merge over it
      if (mine !== undefined && theirsRaw !== undefined) {
        // the host's revision is its own count (authority.py): never merged here
        let theirs = relocateSettings((({ revision: _r, ...t }) => t)(theirsRaw), back);
        // what the host holds that it can't name itself (a machine it no longer links): kept there as it is
        const unnamed = lost(own(theirsRaw), relocateSettings(theirs, there));
        let here = own(mine ?? {});
        // the first round after a move (no base yet): both sides' settings, the host's where both say something. Nothing
        // is removed then: what one side lacks is no one's removal (2026-11-29, #516: a throwaway's empty copy, read
        // against the host's as its base, removed every setting there)
        const was = base.settings ?? {};
        // a side as a checked write left it (its checksum, settings-safe.ts) holds the person's own changes, removals
        // too, however many since the last round. Any other (an older Shepherdr's, a test's, a hand edit) whose file is
        // gone or wiped since then is no one's change (#516: a file here read {"version": 1}, and its "removals" emptied
        // the host and so every machine): it gets the other side's copy back.
        const trustHere = mine !== null && vouched(settingsFile());
        const trustThere = text !== null && sumHolds(await this.readSum(on), text);
        if (mine === null || (!trustHere && wiped(was, here))) here = own(was);
        if (text === null || (!trustThere && wiped(was, theirs))) theirs = was;
        const merged = merge3(was, here, theirs);
        const now = own(mine ?? {});
        if (!trustThere && wiped(now, merged)) throw new Error("Not synced: that would have wiped this machine's settings file.");
        // base: this machine's file as the round read it, so through the boundary only what came from the host moves
        if (!same(merged, now)) writeSettingsFile(writableSettings(), { ...merged, version: 1 }, { trusted: trustThere, tmp: SYNC_TMP, mode: 0o600, base: now, writer: "sync" });
        let out = relocateSettings(merged, there);
        const have = new Set(entries(out));
        if (unnamed.some((e) => !have.has(e))) out = putBack(out, own(theirsRaw), unnamed.filter((e) => !have.has(e)));
        // nothing set on either side yet: nothing to send. The person's removal of the last setting there still goes
        if ((!same(out, own(theirsRaw)) || "pushed_from" in theirsRaw) && (holds(out) || holds(own(theirsRaw)))) {
          if (!trustHere && wiped(own(theirsRaw), out)) throw new Error(`Not synced: that would have wiped ${on}'s settings file.`);
          if (viaBoundary) await this.saveThere(on, { ...out, version: 1 }, own(theirsRaw));
          else await this.write(on, REL, JSON.stringify({ ...out, version: 1 }, null, 2) + "\n");
        }
        // only once both sides have it (a write that failed threw): the next round merges from here
        base.settings = merged;
      }
      // the role instructions, each file whole. A throwaway service with the real HOME would read and write the person's
      // own (~/.config/herdr-core/templates): it syncs them only when its XDG_CONFIG_HOME points it at its own
      base.templates ??= {};
      for (const f of throwaway() && !process.env.XDG_CONFIG_HOME ? [] : TEMPLATES) {
        const path = join(where().templates, f);
        const mineT = existsSync(path) ? readFileSync(path, "utf8") : null;
        const theirsT = await this.read(on, `${TPL_REL}/${f}`);
        const b = f in base.templates ? base.templates[f] : theirsT;
        let next = theirsT;
        if (mineT !== b && theirsT === b) next = mineT;
        if (next === null) { base.templates[f] = null; continue; }
        if (next !== mineT) writeAtomic(path, next, true);
        if (next !== theirsT) await this.write(on, `${TPL_REL}/${f}`, next);
        base.templates[f] = next;
      }
      if (JSON.stringify(base) !== was) writeAtomic(BASE, JSON.stringify(base) + "\n");
      this.last = { at: Date.now(), error: null };
    } catch (err) {
      this.last = { at: Date.now(), error: (err as Error).message };
    } finally {
      this.busy = false;
    }
  }

  /** A move starts over: the host's copy is the truth for the first round. */
  static forget() { try { writeFileSync(BASE, "{}\n"); } catch {} }
}
