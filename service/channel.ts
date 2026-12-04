// dmalis/shepherdr#848 (docs/specs/channels.md): which channel a project runs on, for the app. The rule is
// shepherdr_task/channel.py's of_project/runs_here: a repo's own `git config shepherdr.channel`, else Stable's; Stable's
// home folder is its own. A channel works only in its own home folder (paths.ts WORK_HOME, Insiders' test folder) and
// a task worktree of a repo there: everything else is Stable's. The service reads it for the notice that takes a
// space's message box's place ("This project runs on Stable") and New space's refusal; shepherdr-task refuses the work.
import { readFileSync, realpathSync } from "node:fs";
import { join } from "node:path";
import { spawn } from "./spawn.ts";
import { declaredDefault, sourceWords } from "../web/shared/settings-schema.ts";

const LABELS: Record<string, string> = { stable: "Stable", insiders: "Insiders" };

/** the channel a project runs on: its repo's shepherdr.channel when that names a channel, else "stable" */
export async function projectChannel(folder: string): Promise<string> {
  try {
    const p = spawn(["git", "-C", folder, "config", "--local", "--get", "shepherdr.channel"], { stdout: "pipe", stderr: "ignore" });
    const out = (await new Response(p.stdout).text()).trim();
    return (await p.exited) === 0 && LABELS[out] ? out : "stable";
  } catch {
    return "stable";
  }
}

const real = (p: string) => { try { return realpathSync(p); } catch { return p; } };
const inside = (p: string, top: string) => { const a = real(p), t = real(top).replace(/\/+$/, ""); return a === t || a.startsWith(t + "/"); };

/** the main checkout of the repo a worktree or subfolder belongs to, or null (no repo) */
async function repoFolder(folder: string): Promise<string | null> {
  try {
    const p = spawn(["git", "-C", folder, "rev-parse", "--path-format=absolute", "--git-common-dir"], { stdout: "pipe", stderr: "ignore" });
    const out = (await new Response(p.stdout).text()).trim();
    return (await p.exited) === 0 && out.endsWith("/.git") ? out.slice(0, -5) : null;
  } catch {
    return null;
  }
}

/** phase 2 part 2: the project at folder (its repo) moved to channel `mine` by the developer's move: its line names
 *  `mine` and its last finished move (.git/shepherdr-move.last.json, shepherdr_task/project_move.py) went there.
 *  shepherdr_task/channel.py moved_here's twin: a line set by hand alone isn't enough. */
async function movedHere(folder: string, mine: string, repo: string | null) {
  if (!repo || (await projectChannel(folder)) !== mine) return false;
  try { return JSON.parse(readFileSync(join(repo, ".git", "shepherdr-move.last.json"), "utf8"))?.to === mine; } catch { return false; }
}

/** a channel's own folder: inside its home folder, a worktree of a repo there, or a project moved to it */
async function inWork(folder: string, work: string, mine?: string) {
  if (inside(folder, work)) return true;
  const repo = await repoFolder(folder);
  if (!!repo && inside(repo, work)) return true;
  return !!mine && (await movedHere(folder, mine, repo));
}

const nameOf = (label: string) => Object.keys(LABELS).find((k) => LABELS[k] === label);

/** under a channel's root, the words that refuse work at folder (outside its home folder, `work`, and not moved to
 *  it), else undefined: shepherdr_task/channel.py runs_here's for a channel */
export async function outsideWork(label: string, folder: string, work: string, home: string): Promise<string | undefined> {
  if (folder && (await inWork(folder, work, nameOf(label)))) return undefined;
  const h = home.replace(/\/+$/, "");
  return `Shepherdr ${label} works only in ${work.startsWith(h + "/") ? "~" + work.slice(h.length) : work}.`;
}

/** the other channel's label when the project at folder runs there, else undefined (this channel's, or Stable's home
 *  folder). For a channel, `work` is its home folder and anything outside it is Stable's. */
export async function elsewhereLabel(mine: string, folder: string, home: string, work = home): Promise<string | undefined> {
  if (!folder) return undefined;
  if (mine !== "stable") return (await inWork(folder, work, mine)) ? undefined : LABELS.stable;
  if (real(folder) === real(home)) return undefined;
  const theirs = await projectChannel(folder);
  return theirs === mine ? undefined : LABELS[theirs];
}

/** dmalis/shepherdr#848 phase 2: Moving Stable up's two gates as the install step reads them (tools/sync/promote.py,
 *  through the effective-settings module): Everywhere's value when it is a valid one, else the declared default, each
 *  with its source's words. Settings › About shows them; the developer changes them by asking their Assistant. */
export type StableMoves = { hours: number; hoursFrom: string; e2e: boolean; e2eFrom: string };
const SOURCE = (s: "everywhere" | "default") => sourceWords(s, "");
const declared = declaredDefault;
export function stableMoves(file: any): StableMoves {
  const own = file?.everywhere?.channels ?? {};
  const h = own.promote_hours, e = own.promote_e2e;
  const hOk = Number.isInteger(h) && h >= 0, eOk = typeof e === "boolean";
  return { hours: hOk ? h : Number(declared("channels.promote_hours")), hoursFrom: SOURCE(hOk ? "everywhere" : "default"),
           e2e: eOk ? e : declared("channels.promote_e2e") === true, e2eFrom: SOURCE(eOk ? "everywhere" : "default") };
}

const TTL = 60_000;
type Kept = Map<string, { label: string | undefined; at: number; reading?: boolean }>;
const known: Kept = new Map();

/** read(), as last read (for the snapshot, which can't wait): read again once `ttl` ms passed, and `changed` runs
 *  when a read gives a new answer */
function lastRead(kept: Kept, key: string, ttl: number, read: () => Promise<string | undefined>, changed: () => void): string | undefined {
  const k = kept.get(key);
  if (!k || (!k.reading && Date.now() - k.at > ttl)) {
    const next = { label: k?.label, at: k?.at ?? 0, reading: true };
    kept.set(key, next);
    void read().then((label) => {
      kept.set(key, { label, at: Date.now() });
      if (label !== next.label) changed();
    });
  }
  return kept.get(key)?.label;
}

/** elsewhereLabel as last read: read again at most once a minute */
export function elsewhereNow(mine: string, folder: string, home: string, work: string, changed: () => void): string | undefined {
  return lastRead(known, folder, TTL, () => elsewhereLabel(mine, folder, home, work), changed);
}

/** phase 2 part 3: the channel a project is moving to while its move's hold is on (a line in its repo's config,
 *  shepherdr_task/project_move.py's HOLD: its one writer; read here only), else undefined */
export async function movingTo(folder: string): Promise<string | undefined> {
  try {
    const p = spawn(["git", "-C", folder, "config", "--local", "--get", "shepherdr.moving"], { stdout: "pipe", stderr: "ignore" });
    const out = (await new Response(p.stdout).text()).trim();
    return (await p.exited) === 0 && out ? out : undefined;
  } catch {
    return undefined;
  }
}

/** the hold's words, shepherdr_task/channel.py runs_here's */
export const movingWords = (to: string) => `This project is moving to Shepherdr ${LABELS[to] ?? to}: it takes work again once the move is done.`;

/** Why a space's Assistant may be neither started nor sent to now, or undefined: its project (on this machine) is
 *  moving to another channel. Any channel asks, Stable too: the move drains the project in both. */
export async function heldByMove(sp: { folder?: string | null; machine?: string | null } | null | undefined): Promise<string | undefined> {
  if (!sp || sp.machine || !sp.folder) return undefined;
  const to = await movingTo(sp.folder);
  return to ? movingWords(to) : undefined;
}

/** how often the page's words for a held project are read again (a move holds it for minutes at most) */
export const MOVING_READ = { ms: 5_000 };
const moving: Kept = new Map();

/** heldByMove's words for a space's folder here, as last read (the snapshot's), read again every few seconds */
export function movingNow(folder: string, changed: () => void): string | undefined {
  return lastRead(moving, folder, MOVING_READ.ms, () => heldByMove({ folder, machine: null }), changed);
}

const readJson = (p: string): any => { try { return JSON.parse(readFileSync(p, "utf8")); } catch { return null; } };
const abs = (v: string | undefined) => (v && v.startsWith("/") ? v : undefined);

/** Why herdr-core calls from a channel's root could reach another core than its own, or undefined: shepherdr_task/
 *  channel_core.py problem()'s socket pin and recorded id (its variables are the unit's own: layout.channel_env).
 *  hub.ts asks before every connect, so Insiders' service never talks to Stable's core. */
export function coreProblem(root: string, session: string, env: Record<string, string | undefined>, home: string): string | undefined {
  const cfg = join(abs(env.XDG_CONFIG_HOME) ?? join(home, ".config"), "herdr-core", "config.toml");
  let text = "";
  try { text = readFileSync(cfg, "utf8"); } catch {}
  for (const raw of text.split("\n")) {
    const ln = raw.trim();
    if (ln.startsWith("[")) break;
    // the key bare or quoted, as shepherdr_task/layout.py's pinned_socket (the one pattern)
    const pin = /^(?:socket|"socket"|'socket')\s*=\s*["']([^"']+)["']/.exec(ln);
    if (pin) return `herdr-core's config.toml pins every session's socket to ${pin[1]}: the channel's core would be Stable's`;
  }
  const want = readJson(join(root, "state", "core.json"))?.id;
  if (!want) return `the channel's core was never started: run \`${join(root, "bin", "shepherdr")} insiders core-start\``;
  const have = readJson(join(abs(env.XDG_STATE_HOME) ?? join(home, ".local", "state"), "herdr-core", session, "core.json"))?.id;
  return have === want ? undefined : `the core of session ${session} isn't the one the channel recorded (${have ?? "none there"}): a different core answers there`;
}

/** The old core session whose spaces and chat history a fresh service carries over (model.ts), or null: a channel's
 *  service starts on its own and carries none (an old core's spaces are Stable's projects, outside its home folder). */
export function legacySession(root: string | null, env: Record<string, string | undefined>): string | null {
  return root ? null : env.SHEPHERDR_FROM_SESSION || "default";
}

/** Why a space's Assistant can't start under this channel, or undefined: its project is moving (heldByMove, in every
 *  channel), or a channel works only in its home folder and on this machine (New space refuses the same; this holds
 *  for a space that came some other way). */
export async function assistantRefused(ch: { label: string; root: string | null }, sp: { folder?: string | null; machine?: string | null }, work: string, home: string): Promise<string | undefined> {
  const held = await heldByMove(sp);
  if (held) return held;
  if (!ch.root) return undefined;
  if (sp.machine) return `Shepherdr ${ch.label} has no other machines: its Assistants run on this one.`;
  return outsideWork(ch.label, sp.folder || work, work, home);
}
