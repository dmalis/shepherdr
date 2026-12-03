// Where Shepherdr keeps its data (core/paths.js; the move: mods/tasks/bin/shepherdr_task/layout.py): its own folders,
// ~/.local/state/shepherdr/service for the service's own files, ~/.local/share/shepherdr/tasks for shepherdr-task's lists,
// ~/.config/shepherdr/settings.json, ... once this machine's data moved there, else the old ~/.herdr paths (which
// then link to the new ones). The installer moves the data before it starts the service, so its paths are read once.
// SHEPHERDR_DATA moves only the service's files (tests); it never changes HOME, so herdr-core and shepherdr-task stay the real ones.
import { homedir, userInfo } from "node:os";
import { basename, dirname, isAbsolute, join, relative, resolve } from "node:path";
import { mkdirSync, chmodSync, lstatSync, readlinkSync, realpathSync, readFileSync, existsSync } from "node:fs";
import { createHash } from "node:crypto";
import * as P from "../core/paths.js";

export const HOME = homedir();

/** This machine's Shepherdr paths now (core/paths.js paths(): the new ones once its data moved). Read again each time
 *  (cheap): the move can happen while the service runs (shepherdr-task does it on a machine that got a new copy). */
export function where(home = HOME, env: Record<string, string | undefined> = process.env) {
  const r = P.roots(home, env, process.platform === "darwin");
  let layout = "";
  try { layout = readFileSync(join(r.data, "LAYOUT"), "utf8"); } catch {}
  return P.pathsFrom(home, r, P.isMigrated(layout, existsSync(join(home, P.LEGACY, P.ROLLBACK)), env));
}
export const DATA = process.env.SHEPHERDR_DATA || where().service;
// The one-copy lock: a second service finds it answering. A socket's path must stay under 104 bytes (macOS; Linux 108):
// with a long home the state folder's is too long, so the first short one of: the state folder, $XDG_RUNTIME_DIR (the
// user's own, made by the system), the old ~/.herdr/shepherdr when it is still a link to the same folder, then
// /tmp/shepherdr-<uid> only when it is this user's own folder (not a link, not someone else's). The shared two carry a
// short hash of the data folder's real path, so each data folder has its own lock (fork #519).
const short = (p: string) => Buffer.byteLength(p) < 100;
function mine(dir: string, uid: number): boolean {
  try { const st = lstatSync(dir); return st.isDirectory() && !st.isSymbolicLink() && st.uid === uid && (st.mode & 0o077) === 0; }
  catch { try { mkdirSync(dir, { mode: 0o700 }); const st = lstatSync(dir); return st.isDirectory() && st.uid === uid; } catch { return false; } }
}
const tag = (data: string) => createHash("sha256").update(landing(data)).digest("hex").slice(0, 12);
export function sockPath(data: string, uid = process.getuid?.() ?? 0, env: Record<string, string | undefined> = process.env, home = HOME): string {
  const own = join(data, "service.sock");
  if (short(own)) return own;
  const run = env.XDG_RUNTIME_DIR?.startsWith("/") ? join(env.XDG_RUNTIME_DIR, `shepherdr-service-${tag(data)}.sock`) : null;
  if (run && short(run)) return run;
  const old = join(home, ".herdr", "shepherdr");
  try { if (short(join(old, "service.sock")) && realpathSync(old) === realpathSync(data)) return join(old, "service.sock"); } catch {}
  const tmp = join("/tmp", `shepherdr-${uid}`);
  return mine(tmp, uid) ? join(tmp, `service-${tag(data)}.sock`) : own;   // none: the long one, and the bind says why
}
/** Every other name a copy of this data folder may hold its lock on: one started with another XDG_RUNTIME_DIR (or none),
 *  through a link to the folder, or from before #519 on the one fixed name every long data folder shared. Nothing on
 *  that socket says whose data folder it serves, so while one answers this service doesn't start (an install never runs
 *  two copies of one service). Empty for a folder whose path and real path are both short: it only ever used its own. */
export function otherSocks(data: string, uid = process.getuid?.() ?? 0, env: Record<string, string | undefined> = process.env, home = HOME): string[] {
  const real = landing(data), t = tag(data);
  if (short(join(data, "service.sock")) && short(join(real, "service.sock"))) return [];
  // only this user's own folders, as sockPath's /tmp one: no one else's can block a start
  const owned = (d: string) => { try { const st = lstatSync(d); return st.isDirectory() && !st.isSymbolicLink() && st.uid === uid; } catch { return false; } };
  const runs = [env.XDG_RUNTIME_DIR?.startsWith("/") ? env.XDG_RUNTIME_DIR : "", owned(`/run/user/${uid}`) ? `/run/user/${uid}` : ""].filter(Boolean);
  const tmp = join("/tmp", `shepherdr-${uid}`), old = join(home, ".herdr", "shepherdr");
  let linked = false;
  try { linked = realpathSync(old) === realpathSync(data); } catch {}
  const all = [join(data, "service.sock"), join(real, "service.sock"),
    ...runs.flatMap((d) => [join(d, `shepherdr-service-${t}.sock`), join(d, "shepherdr-service.sock")]),
    ...(linked ? [join(old, "service.sock")] : []), ...(owned(tmp) ? [join(tmp, `service-${t}.sock`), join(tmp, "service.sock")] : [])];
  // one socket by any of its names once, and never this service's own (through a link it would answer as another copy)
  const key = (p: string) => join(landing(dirname(p)), basename(p));
  const seen = new Set([key(sockPath(data, uid, env, home))]);
  return all.filter((p) => short(p) && !seen.has(key(p)) && !!seen.add(key(p)));
}
export const SOCK = sockPath(DATA);
export const OTHER_SOCKS = otherSocks(DATA);
export const TOKEN = join(DATA, "token");         // local callers (the Herdr window, the CLI) show this
export const PORT = Number(process.env.SHEPHERDR_PORT || 7788);

// dmalis/shepherdr#848 (docs/specs/channels.md): a channel's own install under its root (SHEPHERDR_ROOT, from its unit;
// the root's channel.json names it). Its commands are <root>/bin's, its role templates carry its prefix in herdr-core's
// one folder, it shares nothing on the tailnet and links no other machine in phase 1. No root: Stable, today's places.
const LABELS: Record<string, string> = { stable: "Stable", insiders: "Insiders" };
const PREFIXES: Record<string, string> = { insiders: "insiders-" };
// a channel's home folder under ~ (layout.py CHANNELS "home"): the test folder, never ~, where an agent could act on
// Stable's projects
const WORK_HOMES: Record<string, string> = { insiders: join("development", "shepherdr-test") };
function readChannel(env: Record<string, string | undefined> = process.env) {
  const root = env.SHEPHERDR_ROOT?.startsWith("/") ? env.SHEPHERDR_ROOT.replace(/\/+$/, "") || "/" : null;
  if (!root) return { name: "stable", label: "Stable", root: null as string | null, prefix: "" };
  let name = "";
  try { name = String(JSON.parse(readFileSync(join(root, "channel.json"), "utf8"))?.channel ?? ""); } catch {}
  if (!PREFIXES[name]) throw new Error(`${root} has no channel.json: not a Shepherdr channel's root`);
  return { name, label: LABELS[name] ?? name, root, prefix: PREFIXES[name] };
}
export const CHANNEL = readChannel();
export { readChannel };
// layout.py CHANNELS "root": where a channel's root is under ~, so Stable can tell a channel is installed beside it
const CHANNEL_ROOTS: Record<string, string> = { insiders: join(".local", "share", "shepherdr-insiders") };
/** dmalis/shepherdr#848 phase 2: whether that channel is installed on this home (its root's marker names it) */
export function channelHere(name: string, home = HOME): boolean {
  if (!CHANNEL_ROOTS[name]) return false;
  try { return JSON.parse(readFileSync(join(home, CHANNEL_ROOTS[name], "channel.json"), "utf8"))?.channel === name; } catch { return false; }
}
/** This channel's home folder: its Everything space's, and for a channel the only folder it takes work in
 *  (channel.ts outsideWork; shepherdr_task layout.work_home). Stable's is ~. */
export const WORK_HOME = CHANNEL.root ? join(HOME, WORK_HOMES[CHANNEL.name]) : HOME;
/** A Shepherdr command by its installed path: a channel's own (<root>/bin/<name>) under its root, else the first of
 *  Stable's places that exists, else its bare name (the PATH's). */
export function command(name: string, stable: string[] = [join(HOME, ".local", "bin", name)]): string {
  if (CHANNEL.root) return join(CHANNEL.root, "bin", name);
  return stable.find(existsSync) ?? name;
}
/** One of Shepherdr's own commands, as the service runs it: under a root by its path in the root's commands folder,
 *  never looked up on PATH (test/test_repo.py holds it); on Stable by its name on PATH, as before. */
export const ownCommand = (name: string) => command(name, []);
/** shepherdr-task as the service runs it: under a root its own (a test's SHEPHERDR_HERDR_TASK fake is Stable's only,
 *  as an inherited one could name Stable's), else the fake or its name on PATH as before. */
export const taskCommand = () => (CHANNEL.root ? ownCommand("shepherdr-task") : process.env.SHEPHERDR_HERDR_TASK || "shepherdr-task");
/** A role template's name in herdr-core's one folder for this channel ("assistant", Insiders' "insiders-assistant"). */
export const templateName = (role: string) => CHANNEL.prefix + role;
export const MOUNT = "/shepherdr";                // tailscale serve --set-path; never funnel
/** The script that restarts an agent on another command or session, shipped beside the service (run by agents.ts,
 *  watch.ts). */
export const RESTART = join(import.meta.dir, "restart.sh");

// The settings file, ~/.config/shepherdr/settings.json (SHEPHERDR_TASK_SETTINGS: a test's own). Read at each use, so a
// test's own file holds whichever module loaded first.
const realSettings = () => where().settings;
export const settingsFile = () => process.env.SHEPHERDR_TASK_SETTINGS || realSettings();
/** Running under bun test (test/preload.ts sets SHEPHERDR_TEST; bun sets NODE_ENV=test). */
export const underTest = () => !!process.env.SHEPHERDR_TEST || process.env.NODE_ENV === "test";
/** A throwaway Shepherdr, not the person's: a test's service (its own data folder or task store, or
 *  SHEPHERDR_TASK_THROWAWAY; test/harness.py, AGENTS.md "A throwaway real service"), which bun test's guard alone never
 *  saw: a Python test's `bun service/main.ts` runs without it. Never by its session: an installed service keeps a
 *  session of its own name (bin/shepherdr service_env). */
export const throwaway = (env: Record<string, string | undefined> = process.env) =>
  !!env.SHEPHERDR_DATA || !!env.SHEPHERDR_TASK_STORE || env.SHEPHERDR_TASK_THROWAWAY === "1";
/** The person's own settings files, by every name they have had: this home's, and the account's home's when HOME was
 *  moved (a test's throwaway HOME). */
function realSettingsFiles(): string[] {
  let user = "";
  try { user = userInfo().username; } catch {}
  const homes = [...new Set([HOME, ...(user ? [`/home/${user}`, `/Users/${user}`] : [])])];
  return [realSettings(), paths_new().settings, ...homes.flatMap((h) => [join(h, ".config", "shepherdr", "settings.json"), join(h, ".herdr", "shepherdr.json")])];
}
/** The settings file to write: a test or a throwaway service is refused the real one, so it can never change the
 *  person's settings (nor have the window and shepherdr-task send them on to their Assistants and other machines). */
export function writableSettings(path = settingsFile()): string {
  if ((underTest() || throwaway()) && realSettingsFiles().some((p) => landing(path) === landing(p)))
    throw new Error(underTest() ? "A test may not write the real settings file." : "A throwaway service may not write the real settings file.");
  return path;
}

// Herdr's app home, ~/.config/herdr-app (HERDR_APP_HOME: a test's own). Read at each use, never kept from import: a
// module a test imports before it points HERDR_APP_HOME away would otherwise write the person's real one (SHEP-131:
// the space log got a test's fake closes and renames that way).
const REAL_APP = join(HOME, ".config", "herdr-app");
const REAL_HERDR = join(HOME, ".herdr");
export const appHome = () => process.env.HERDR_APP_HOME || REAL_APP;

/** A path with its symlinks followed as far as it exists (the rest kept as written), so a link can't hide where it
 *  lands, even one to a folder not made yet (a write through it would make it). */
function landing(path: string, hops = 0): string {
  let p = resolve(path), rest = "";
  for (;;) {
    try { return join(realpathSync(p), rest); } catch {}
    try {
      if (hops < 40 && lstatSync(p).isSymbolicLink()) return landing(join(resolve(dirname(p), readlinkSync(p)), rest), hops + 1);
    } catch {}
    const up = dirname(p);
    if (up === p) return resolve(path);
    rest = join(p.slice(up.length).replace(/^\//, ""), rest);
    p = up;
  }
}
const inside = (path: string, dir: string) => {
  const r = relative(landing(dir), landing(path));
  return r === "" || (!r.startsWith("..") && !isAbsolute(r));
};

// The new layout's paths whether or not this machine moved yet: a test may write neither.
const paths_new = () => P.pathsFrom(HOME, P.roots(HOME, process.env, process.platform === "darwin"), true);

/** A file to write under Herdr's or Shepherdr's homes: a test is refused anything in the person's real
 *  ~/.config/herdr-app, ~/.herdr or Shepherdr's own folders (test/preload.ts points them away), so no import order can
 *  have a test write their data. */
export function writable(path: string): string {
  const r = paths_new().roots;
  if (underTest() && [REAL_APP, REAL_HERDR, r.config, r.data, r.state].some((d) => inside(path, d))) throw new Error(`A test may not write the real ${path}.`);
  return path;
}

export function ensureData() {
  mkdirSync(DATA, { recursive: true, mode: 0o700 });
  chmodSync(DATA, 0o700);
  // a channel's home folder, its Everything space's: its setup makes the test project there; made empty if not yet,
  // so the space's Assistant has a folder to start in
  if (CHANNEL.root) mkdirSync(WORK_HOME, { recursive: true });
}
