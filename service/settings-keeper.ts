// This machine's settings file kept safe from an older Shepherdr on a linked machine (dmalis/shepherdr#539). After the
// guards of #516 were live here, the serving machine's file lost its whole `repos` again: a laptop on 3.2.20 runs the
// old settings sync (service/sync.ts as it was), which every 5 s writes the host's file over the machine link with a
// raw `sh -c` (cat > "$f.host-tmp" && mv "$f.host-tmp" "$f"), so none of this machine's guards ran. Its round named
// both machines' names part-way through; when the link came back at that moment every entry keyed by a machine
// (repos, spaces, machines) mapped to nothing, the merge read that as this machine removing them, and it wrote that.
// Three things here, whatever an older peer writes:
// - the fence: a folder at "<settings file>.host-tmp", where every older Shepherdr writes its copy first, so its write
//   fails before it touches the file. A newer one writes through "<file>.sync-tmp" instead (sync.ts, serve-from.ts);
// - the keeper: a change something else wrote (no checksum, settings-safe.ts) that lost an entry the last copy held
//   (a repo's, a space's, a machine's, an Everywhere section) gets it put back, the file it wrote kept as .1;
// - the warnings line names each linked machine too old to keep settings in step with (no settingsGuard in its node
//   record, service/host.ts), and what the keeper put back.
import { existsSync, lstatSync, mkdirSync, readFileSync, rmSync, statSync, watch, writeFileSync, renameSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import type { Host } from "./host.ts";
import { DATA, HOME, settingsFile, throwaway, underTest, writableSettings } from "./paths.ts";
import { boundaryOn, entries, lost, vouched, wiped, writeSettingsFile } from "./settings-safe.ts";
import { log } from "./logs.ts";

/** In each node record: this Shepherdr has the guard (a peer without it is too old to sync settings with). */
export const SETTINGS_GUARD = 1;
/** In each node record: this Shepherdr saves a synced copy through its own authority boundary (`shepherdr-task
 *  _settings-save`, layer 10b), and `settingsFenced`: its boundary's switch is on, so it takes settings no other way
 *  (both temporary paths fenced). A peer without settingsBoundary is too old to sync settings with a fenced one. */
export const SETTINGS_BOUNDARY = 1;
/** Where every older Shepherdr writes a settings file first (its sync and its Serve from). */
export const OLD_TMP = "host-tmp";
/** Where a newer one does (never the fence). */
export const SYNC_TMP = "sync-tmp";

const isObj = (o: unknown): o is Record<string, any> => !!o && typeof o === "object" && !Array.isArray(o);

/** The fence beside a settings file: a folder where an older Shepherdr's copy would go, so its write fails. A file
 *  left there by a write that broke off goes first. `tmp`: SYNC_TMP too, while the boundary is on (fenceSync). */
export function fence(path: string, tmp = OLD_TMP) {
  const at = `${path}.${tmp}`;
  try { if (existsSync(at) && !lstatSync(at).isDirectory()) rmSync(at, { force: true }); } catch {}
  mkdirSync(at, { recursive: true, mode: 0o700 });
}
/** Layer 10b: with the authority boundary on, a peer's raw whole-file write through "<file>.sync-tmp" (this
 *  Shepherdr's own before 10b, or one whose boundary is off) fails at the fence as an older one's does; a peer with
 *  the boundary saves through it (sync.ts saveThere). Off, the fence comes down, so those peers sync again. */
export function fenceSync(path: string, on = boundaryOn(path)) {
  const at = `${path}.${SYNC_TMP}`;
  if (on) { fence(path, SYNC_TMP); return; }
  try { if (lstatSync(at).isDirectory()) rmSync(at, { recursive: true, force: true }); } catch {}
}
/** Every name an older Shepherdr may write this machine's settings file by: the file, and ~/.herdr/shepherdr.json
 *  where that still is (its name on a machine not moved to Shepherdr's own folders). */
export function fencePaths(): string[] {
  const out = [settingsFile()];
  const old = join(HOME, ".herdr", "shepherdr.json");
  if (!throwaway() && !underTest() && (() => { try { lstatSync(old); return true; } catch { return false; } })()) out.push(old);
  return out;
}

/** `now` with the entries `last` held put back (each "<section>/<key>", or a section that is one value). */
export function putBack(now: Record<string, any>, last: Record<string, any>, gone: string[]): Record<string, any> {
  const out = JSON.parse(JSON.stringify(now));
  for (const e of gone) {
    const i = e.indexOf("/");
    if (i < 0) { out[e] = last[e]; continue; }
    const [s, k] = [e.slice(0, i), e.slice(i + 1)];
    if (!isObj(out[s])) out[s] = {};
    out[s][k] = last[s][k];
  }
  return out;
}

const WORDS: Record<string, string> = { repos: "repo", spaces: "space", machines: "machine", everywhere: "Everywhere" };
/** "2 repo settings and Everywhere settings": what the keeper put back, in a few words. */
export function whatWords(gone: string[]): string {
  const by = new Map<string, number>();
  for (const e of gone) { const s = e.split("/")[0]!; by.set(s, (by.get(s) ?? 0) + 1); }
  return [...by].map(([s, n]) => (s === "everywhere" || n === 1 ? `${WORDS[s] ?? s} settings` : `${n} ${WORDS[s] ?? s} settings`)).join(" and ");
}

export type PutBack = { at: number; gone: string[]; by: string[] };

/** Keeps this machine's settings file as the last copy a checked write (or a change that lost nothing) left it. */
export class Keeper {
  /** the last copy taken as the person's: a checked write's, or one that lost nothing */
  private last: Record<string, any> | null = null;
  private seen = "";
  /** what it put back last, for the warnings line */
  putBack: PutBack | null = null;

  /** a lossy copy with no checksum, first seen when: a checked writer renames its checksum in just after the file
   *  (shepherdr-task, another machine's sync), so it is put back only if it is still so `settle` ms later */
  private suspect: { stamp: string; at: number } | null = null;

  /** `lastFile`: where the last copy is kept across restarts (the service's own folder). `oldPeers`: the linked
   *  machines too old to have the guard, by name (who wrote it, most likely). */
  constructor(private path: () => string = settingsFile, private lastFile = join(DATA, "settings-last.json"),
    private oldPeers: () => string[] = () => [], private settle = 2000) {}

  start() {
    for (const p of fencePaths()) try { fence(p); fenceSync(p); } catch (err) { log.error("settings keeper: no fence", { cause: err, file: p }); }
    this.check(true);
    const file = this.path();
    try { if (existsSync(dirname(file))) watch(dirname(file), (_e, name) => { if (!name || String(name).startsWith(basename(file))) this.check(); }); } catch {}
    setInterval(() => this.check(), 5000);
  }

  private remember(f: Record<string, any>) {
    this.last = f;
    const text = JSON.stringify(f);
    try {
      if (existsSync(this.lastFile) && readFileSync(this.lastFile, "utf8") === text) return;
      mkdirSync(dirname(this.lastFile), { recursive: true, mode: 0o700 });
      writeFileSync(`${this.lastFile}.tmp`, text, { mode: 0o600 });
      renameSync(`${this.lastFile}.tmp`, this.lastFile);
    } catch {}
  }

  /** Reads the file when it changed; puts back what an unchecked write took out. `starting`: the file as the service
   *  finds it at start, maybe changed by an update while it was off: only a wipe (settings-safe.ts wiped()) counts
   *  then, so an install's own change stands. Returns what it put back, if anything. */
  check(starting = false): string[] | null {
    const path = this.path();
    let text: string, stamp: string;
    try {
      const st = statSync(path);
      text = readFileSync(path, "utf8");
      stamp = `${st.mtimeMs}:${st.size}:${text.length}`;
      if (stamp === this.seen && !starting && this.suspect?.stamp !== stamp) return null;
      this.seen = stamp;
    } catch { return null; }
    try { fenceSync(path); } catch (err) { log.error("settings keeper: no fence", { cause: err, file: path }); }
    let now: unknown;
    try { now = JSON.parse(text); } catch { return null; }   // half-written or hand-broken: the next change
    if (!isObj(now)) return null;
    // a copy another machine pushed (it lacks the mark: an own file) follows that machine, removals too
    if ("pushed_from" in now) return null;
    if (!this.last) { try { const l = JSON.parse(readFileSync(this.lastFile, "utf8")); if (isObj(l)) this.last = l; } catch {} }
    if (vouched(path) || !this.last) { this.remember(now); return null; }
    const gone = lost(this.last, now);
    if (!gone.length || (starting && !wiped(this.last, now))) { this.suspect = null; this.remember(now); return null; }
    if (this.settle > 0 && (this.suspect?.stamp !== stamp || Date.now() - this.suspect.at < this.settle)) {
      if (this.suspect?.stamp !== stamp) { this.suspect = { stamp, at: Date.now() }; setTimeout(() => this.check(), this.settle + 50); }
      return null;
    }
    this.suspect = null;
    const fixed = putBack(now, this.last, gone);
    try {
      // no base: through the authority boundary (when on) it moves no authority key, so what it puts back never
      // carries a Who decides or Merge from its own earlier copy (layer 10b)
      writeSettingsFile(writableSettings(path), { ...fixed, version: 1 }, { trusted: true, tmp: "keep-tmp", mode: 0o600, writer: "keeper" });
    } catch (err) {
      log.error(`settings keeper: couldn't put back ${gone.join(", ")}`, { cause: err });
      return null;
    }
    log.warn(`settings keeper: put back ${gone.join(", ")} from the last copy (the write kept as ${basename(path)}.1)`, { cause: "an unchecked write dropped them" });
    this.putBack = { at: Date.now(), gone, by: this.oldPeers() };
    this.seen = "";
    this.remember({ ...fixed, version: 1 });
    return gone;
  }
}

// ---- the warnings line ---------------------------------------------------------------------------------------------
let host: Pick<Host, "serving" | "machines" | "nodes" | "hostNode" | "hubName"> | null = null;
let keeper: Keeper | null = null;
export const useHost = (h: typeof host) => { host = h; };
export const useKeeper = (k: Keeper | null) => { keeper = k; };

/** The linked machines whose Shepherdr is too old to keep settings in step with (their names here, and versions). */
export function oldPeers(h = host): { name: string; version: string | null }[] {
  if (!h) return [];
  const nameOf = (id: string) => [...h.machines].find(([, m]) => m.id === id)?.[0] ?? null;
  if (h.serving()) {
    // the machines whose service syncs with this one: each that runs one and doesn't serve
    // with this machine's boundary on, a peer that can't save through it is too old too (its raw write is fenced)
    const fenced = boundaryOn(settingsFile());
    return [...h.nodes.values()].filter((n) => !n.serving && (!n.settingsGuard || (fenced && !n.settingsBoundary))).flatMap((n) => { const name = nameOf(n.id); return name ? [{ name, version: n.version ?? null }] : []; });
  }
  const n = h.hostNode, name = h.hubName();
  return n && !n.settingsGuard && typeof name === "string" ? [{ name, version: n.version ?? null }] : [];
}

const hhmm = (at: number) => new Date(at).toTimeString().slice(0, 5);
/** The warnings line's settings entries: each machine to update, and what the keeper put back (the last hour). */
export function settingsWarnings(now = Date.now()): { id: string; kind: "machine"; text: string }[] {
  const out: { id: string; kind: "machine"; text: string }[] = [];
  const serving = !!host?.serving();
  for (const p of oldPeers()) out.push({ id: `settings:old:${p.name}`, kind: "machine",
    text: serving
      ? `${p.name}: update its Shepherdr${p.version ? ` (${p.version})` : ""}. Until then its settings changes stay there`
      : `${p.name}: update its Shepherdr${p.version ? ` (${p.version})` : ""}. Until then settings aren't kept in step with it` });
  const b = keeper?.putBack;
  if (b && now - b.at < 60 * 60_000) out.push({ id: `settings:put-back:${b.at}`, kind: "machine",
    text: `Settings: put back ${whatWords(b.gone)} that ${b.by.length === 1 ? `the older Shepherdr on ${b.by[0]}` : "an older Shepherdr"} removed at ${hhmm(b.at)}` });
  return out;
}
