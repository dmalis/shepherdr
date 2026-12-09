// The quiet stall view (plugin stalls, dmalis/shepherdr#488; docs/specs/never-stalls.md, "What we build now", step 3).
// It shows only what Shepherdr already recorded, in this order:
// - an install already recorded as held: the sync's held records (tools/sync/state.py), on the machine that serves,
//   less those a newer install superseded (heldCommit, superseded below: however it was installed);
// - then the stalls shepherdr-task's news already found (stall_of(), kept by shepherdr_task/stalls.py), on this machine and
//   on each linked one;
// - and, in the same file, the overdue waits (dmalis/shepherdr#597, shepherdr_task/overdue.py): each wait shepherdr-task
//   recorded, since when and its recorded cause or none. Each shows only past its kind's LIMITS (display only: no
//   retry, retention or "Late after" reads them), and a read that sees one cross its limit counts as a change.
// Nothing new is worked out here. Both are cached snapshots, read from their files and never under a lock (each is
// written by a rename, so a read sees a whole one), outside the scheduler's tick, and bounded: a file over its size is
// skipped, a linked machine's read has a deadline, and a read never overlaps the last. Whatever can't be read (missing,
// corrupt, too big, slow) is no line, and nothing else in the snapshot changes: no count, no card, no alert, no push.
// It reads only while the plugin is on and a page is open, every EVERY_MS; building a snapshot reads no file and waits
// on nothing (apply() uses what the last read kept).
import { open } from "node:fs/promises";
import { join } from "node:path";
import { SH } from "../core/paths.js";
import { capture } from "./spawn.ts";
import { HOME, where } from "./paths.ts";
import { cardOf } from "./stable-card.ts";
import type { Snapshot, StableCard, StallHeld, StallWait, TaskStall, WaitKind } from "../web/shared/types.ts";
import { lateWait, stallCauseOf, statementStalled, withShepherdr } from "../web/shared/view.ts";

/** shepherdr-task's stalls file in its task store, in a folder of its own (shepherdr_task/stalls.py STALLS) */
export const STALLS_FILE = ".stall-view/stalls.json";
/** the stalls file's largest whole size: shepherdr-task keeps at most 200 entries of a few hundred bytes */
export const STALLS_MAX = 128 * 1024;
/** the sync's state.json: its records are capped at 50 of a kind */
export const SYNC_MAX = 2 * 1024 * 1024;
/** a linked machine's read: its deadline, in seconds */
export const THERE_S = 8;
/** a stalls file the tick hasn't saved for this long is the tick's no longer (shepherdr_task/stalls.py FRESH_MS x 3) */
export const STALE_MS = 15 * 60_000;
/** how often it reads, while a page is open */
export const EVERY_MS = 30_000;

/** a file's text read by its shell on another machine, at most `max` + 1 bytes (one more says it was too big) */
export const readThereScript = (max = STALLS_MAX) =>
  SH + `cd "\${SHEPHERDR_TASK_STORE:-$SHEP_TASKS}" 2>/dev/null || exit 0; head -c ${max + 1} ${STALLS_FILE} 2>/dev/null; true`;

type Ran = { code: number; stdout: string; stderr: string };
export type Exec = (machine: string, argv: string[], timeout: number) => Promise<Ran>;

/** the stalls file's text as stalls by task key ("<slug>#<id>"); null for one that isn't whole, too big, or left by a
 *  tick that stopped */
export function stallsOf(text: string, now = Date.now()): Map<string, TaskStall> | null {
  if (!text || text.length > STALLS_MAX) return null;
  let d: any;
  try { d = JSON.parse(text); } catch { return null; }
  if (!d || typeof d !== "object" || !d.stalls || typeof d.stalls !== "object" || Array.isArray(d.stalls)) return null;
  if (typeof d.at !== "number" || now - d.at > STALE_MS) return null;
  const out = new Map<string, TaskStall>();
  for (const [k, v] of Object.entries(d.stalls as Record<string, any>)) {
    if (!v || typeof v !== "object" || typeof v.words !== "string" || !v.words.trim()) continue;
    // news says it after the task's title ("went quiet: …"); the line starts with it
    const words = v.words.trim().slice(0, 200);
    out.set(k, { words: words[0].toUpperCase() + words.slice(1), since: typeof v.since === "number" ? v.since : null });
  }
  return out;
}

/** dmalis/shepherdr#597: how long each kind of wait goes before the overdue list shows it, in ms. Only what the list
 *  shows: never a retry, a retention, an alert or "Late after" (each keeps its own). A stall (quiet, late) is shown
 *  as soon as shepherdr-task's news finds it: its own rules (QUIET_MS, the late estimate) already waited */
export const LIMITS: Record<WaitKind, number> = {
  stopped: 0, quiet: 0, late: 0,
  waiting: 5 * 60_000, reviewer: 5 * 60_000, held: 5 * 60_000, ask: 5 * 60_000, schedule: 5 * 60_000,
  after: 20 * 60_000,
};
/** each machine keeps at most this many waits of each kind in each space, the oldest (shepherdr_task/overdue.py PER), and
 *  counts the newer ones on the last it keeps (`more`): what isn't due yet never crowds out another kind's wait, nor
 *  one space another's. The service applies each kind's limit to every wait it reads and carries all past it: the page
 *  scopes them to its space, shows a few, the rest behind "Show more" (web/plugins/stalls), and names `shepherdr-task overdue`,
 *  which lists every one. Settings says it */
export const WAITS_KEPT = 50;

/** a stalls file's own time (when its tick saved it): its rows are fresh from that, never from when they were read */
function fileAt(text: string): number {
  try {
    const at = JSON.parse(text)?.at;
    return typeof at === "number" ? at : 0;
  } catch {
    return 0;
  }
}

/** a wait as shepherdr-task kept it (shepherdr_task/overdue.py), or a stall made one: by its own machine's task key */
export type RawWait = { id: string; kind: WaitKind; since: number; observed: boolean; what: string; cause: string | null; task: string | null; space: string | null; more?: number;
  /** a request from another space (ask): the space that asked, and the title of its task that asked */
  from?: string; by?: string };

/** the stalls file's text as its waits: shepherdr_task/overdue.py's rows, then each stall as a quiet or late row (a file
 *  from before the waits has only these); [] for one that isn't whole, too big, or left by a tick that stopped */
export function waitsOf(text: string, now = Date.now()): RawWait[] {
  if (!text || text.length > STALLS_MAX) return [];
  let d: any;
  try { d = JSON.parse(text); } catch { return []; }
  if (!d || typeof d !== "object" || typeof d.at !== "number" || now - d.at > STALE_MS) return [];
  const str = (x: unknown, n: number) => (typeof x === "string" && x.trim() ? x.trim().replace(/\s+/g, " ").slice(0, n) : null);
  const out: RawWait[] = [];
  const w = d.waits && typeof d.waits === "object" && !Array.isArray(d.waits) ? d.waits : {};
  for (const v of Object.values(w as Record<string, any>).slice(0, 1000)) {
    if (!v || typeof v !== "object" || typeof v.id !== "string" || !(v.kind in LIMITS) || typeof v.since !== "number") continue;
    const more = Number.isSafeInteger(v.more) && v.more > 0 ? { more: v.more as number } : {};
    const asks = REQUESTS.has(v.kind), from = asks ? str(v.from, 160) : null, by = asks ? str(v.by, 160) : null;
    out.push({ id: v.id.slice(0, 160), kind: v.kind, since: v.since, observed: v.observed === true, what: str(v.what, 160) ?? "",
      cause: str(v.cause, 160), task: str(v.task, 200), space: str(v.space, 200), ...more, ...(from ? { from } : {}), ...(by ? { by } : {}) });
  }
  // oldest first, its stalls after: a task's own row is its oldest wait past its limit, a stop or wait before its stall
  out.sort((a, b) => a.since - b.since);
  const s = d.stalls && typeof d.stalls === "object" && !Array.isArray(d.stalls) ? d.stalls : {};
  for (const [k, v] of Object.entries(s as Record<string, any>)) {
    // as stallsOf: one without words is no stall, so no row
    if (!v || typeof v !== "object" || typeof v.since !== "number" || typeof v.words !== "string" || !v.words.trim()) continue;
    const kind = String(v.mark ?? "").startsWith("late:") ? "late" : "quiet";
    out.push({ id: `${kind}:${k}:${v.since}`, kind, since: v.since, observed: false, what: "", cause: null, task: k, space: null });
  }
  return out;
}

/** a held record's reason in plain words: tools/sync/gate.py held_words, without its "Held: " (the line says it) */
export function heldWords(rec: any): string {
  const rel = String(rec?.release?.tag || "the release");
  const blocker = String(rec?.blocker ?? "");
  const line = String(rec?.line ?? "").split(/\s+/).filter(Boolean).join(" ");
  if (blocker.startsWith("main-")) {
    const what = `our merged work (${String(rec?.head ?? "").slice(0, 12)})`;
    if (rec?.kind === "permission") return `${what} is ready to install`;
    return `${what} waits on the ${blocker.slice(5)} gate` + (line ? `: ${line}` : "");
  }
  if (rec?.kind === "permission") return `${rel.replace(/^v/, "")} is ready to install`;
  const by = /^\d+$/.test(blocker) ? `patch #${blocker}` : `the ${blocker} gate`;
  return `${rel} waits on ${by}` + (line ? `: ${line}` : "");
}

const stampMs = (s: unknown) => (typeof s === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(s) ? Date.parse(s) : NaN);

const FULL_SHA = /^[0-9a-f]{40}$/;

/** the commit a held record holds, or null: main's tip for a hold of Installing our own merges (its head; its release
 *  is only the upstream release main is on), else the release's own commit */
export function heldCommit(rec: any): string | null {
  const c = String(rec?.blocker ?? "").startsWith("main-") ? rec?.head : rec?.release?.sha;
  return typeof c === "string" && FULL_SHA.test(c) ? c : null;
}

/** what is installed here, as the install records it (bin/shepherdr's installed.json): its commit and the checkout it
 *  came from, or null when either is missing */
export function installedOf(text: string): { build: string; source: string } | null {
  let rec: any;
  try { rec = JSON.parse(text); } catch { return null; }
  const build = rec?.build, source = rec?.source;
  return typeof build === "string" && FULL_SHA.test(build) && typeof source === "string" && source.startsWith("/") ? { build, source } : null;
}

/** whether `older` is an ancestor of `newer` in the checkout `repo`: true, false, or null when git can't say */
export type Contains = (repo: string, older: string, newer: string) => Promise<boolean | null>;
const gitContains: Contains = async (repo, older, newer) => {
  const r = await capture(["git", "-C", repo, "merge-base", "--is-ancestor", older, newer]);
  return r.code === 0 ? true : r.code === 1 ? false : null;
};

/** #1089: a held record is over once a newer install carries its commit, however that install was done
 *  (the install step's own run, `shepherdr update`, an Assistant's install): its commit is a strict ancestor of the
 *  installed one. One on the installed commit itself, or newer, still holds; one git can't place is kept. Chosen
 *  here, the one reader, over a writer in tools/sync that `shepherdr update` (shipped) can't call; the install step's
 *  own healthy install still clears its records in the state file (tools/sync/install.py passed). */
export async function superseded(commits: string[], installed: { build: string; source: string } | null, contains: Contains): Promise<Set<string>> {
  const out = new Set<string>();
  if (!installed) return out;
  for (const c of new Set(commits)) {
    if (c === installed.build) continue;
    if ((await contains(installed.source, c, installed.build).catch(() => null)) === true) out.add(c);
  }
  return out;
}

/** the sync's state.json text as its held records, oldest first, each with the run that held it ({key, folder}) and
 *  the commit it holds when it names one */
export function heldOf(text: string): { id: string; what: string; since: number; run: { key: string; folder: string } | null; commit?: string }[] {
  if (!text || text.length > SYNC_MAX) return [];
  let st: any;
  try { st = JSON.parse(text); } catch { return []; }
  if (!st || typeof st !== "object" || !Array.isArray(st.held)) return [];
  const r = st.run && typeof st.run === "object" ? st.run : null;
  return st.held.slice(0, 20).flatMap((rec: any) => {
    const since = stampMs(rec?.first_seen);
    if (!rec || typeof rec !== "object" || !rec.blocker || Number.isNaN(since)) return [];
    // the run that held it: its own record says (tools/pipeline hold), else the current run when it is the one held
    const own = rec.run && typeof rec.run === "object" ? rec.run : null;
    const by = own ?? (r && r.held?.blocker === rec.blocker ? r : null);
    const run = by && typeof by.key === "string" && typeof by.folder === "string" ? { key: by.key, folder: by.folder } : null;
    const commit = heldCommit(rec);
    return [{ id: String(rec.blocker).slice(0, 80), what: heldWords(rec).slice(0, 240), since, run, ...(commit ? { commit } : {}) }];
  }).sort((a: { since: number }, b: { since: number }) => a.since - b.since);
}

/** a local file's text, at most `max` bytes (a bigger one is ""), read without blocking the service */
async function readBounded(path: string, max: number): Promise<string> {
  const f = await open(path, "r");
  try {
    const buf = Buffer.alloc(max + 1);
    const { bytesRead } = await f.read(buf, 0, max + 1, 0);
    return bytesRead > max ? "" : buf.subarray(0, bytesRead).toString("utf8");
  } finally {
    await f.close();
  }
}

type Held = ReturnType<typeof heldOf>;
/** a machine's stalls file as last read: its stalls by task key, its waits, and when */
type Read = { stalls: Map<string, TaskStall>; waits: RawWait[]; at: number };
/** a task's own waits: one row per task */
const TASK_KINDS = new Set<WaitKind>(["stopped", "waiting", "after", "quiet", "late"]);
/** #883: a task's wait its Shepherdr settles: a stall exactly while the Needs rule says it is late (its Late after,
 *  web/shared/attention.ts), its since and cause the wait's action's, never a kept row's (one may be of an earlier
 *  wait). Turned down: the list's own 5 minutes, which showed a wait still on time under a longer Late after and missed
 *  one late under a shorter */
const SETTLES = new Set<WaitKind>(["waiting"]);
/** task "Handoff rows say what": the kind a request from another space is, the only one with who asked on record */
const REQUESTS = new Set<WaitKind>(["ask"]);

/** a kept `waiting` row (shepherdr_task/overdue.py, `wait:<id>`) stands only while its task still waits on that very
 *  wait, as the snapshot says now: its open record is this one and nobody settled it (an answer or `alert --settled`
 *  leaves `up.settled`), or, with no record carried, the task still waits (under Needs you, or an action open). An
 *  answered wait whose agent moved on, a newer generation, or a task back at work is no row: the tick's kept row can
 *  lag the task by minutes, and its record stays open until the agent is seen past it. The task page keeps the history. */
function stillWaits(t: Snapshot["tasks"][number], id: string): boolean {
  if (t.wait) return `wait:${t.wait.id}` === id && !t.wait.up?.settled;
  return t.status === "need" || !!t.action;
}

export class Stalls {
  /** the last read's stamp: what changed since is told (changed()) */
  private last: string | null = null;
  /** each machine's stalls as last read (null: this one), and when */
  private there = new Map<string, Read>();
  /** this machine's stalls and the sync's held records, as last read: apply() only ever uses these, never a file */
  private here: Read | null = null;
  private held: { list: Held; at: number } | null = null;
  /** the held Stable run's open request for the developer's yes, as the sync state last said (dmalis/shepherdr#1185) */
  private card: { card: StableCard; at: number } | null = null;
  /** linked machines whose last read hasn't come back yet (past its deadline too): none is asked again until it has */
  private pending = new Set<string>();
  private reading: Promise<boolean> | null = null;
  private timer: ReturnType<typeof setInterval> | null = null;
  /** a linked machine's read is given up after this long (herdr-core's own timeout, plus room) */
  deadlineMs = (THERE_S + 2) * 1000;
  /** told when what it shows changed */
  changed: () => void = () => {};
  /** Approve Stable from a card is on (Settings › Channels): a card shows only while it is */
  cardOn: () => boolean = () => true;

  constructor(
    private on: () => boolean,
    private watched: () => boolean = () => true,
    public exec: Exec | null = null,
    public machines: () => Promise<{ name: string; state?: string; temporary?: boolean }[]> = async () => [],
    private store: () => string = () => process.env.SHEPHERDR_TASK_STORE || where().tasks,
    private syncState: () => string = () => join(HOME, ".local", "state", "shepherdr-fork", "sync", "state.json"),
    private installed: () => string = () => join(process.env.SHEPHERDR_SHARE || join(import.meta.dir, ".."), "installed.json"),
    private contains: Contains = gitContains,
  ) {}
  /** ancestry answers already had, by "<held> <installed>": a commit's history never changes, so git runs once each */
  private known = new Map<string, boolean>();

  start() {
    this.timer ??= setInterval(() => void this.read(), EVERY_MS);
  }

  /** this machine's files and every linked machine's stalls read again (never two reads at once); -> whether what it
   *  shows changed */
  read(): Promise<boolean> {
    if (!this.on() || !this.watched()) return Promise.resolve(false);
    this.reading ??= this.readAll().finally(() => { this.reading = null; });
    return this.reading;
  }

  private async readAll(now = Date.now()): Promise<boolean> {
    this.last ??= this.stamp(now);
    await Promise.all([this.readHere(now), this.exec ? this.readThere(now) : null]);
    // against the last read's: a wait that passed its limit since then changes what the list shows, its file the same
    const stamp = this.stamp(now);
    const changed = stamp !== this.last;
    this.last = stamp;
    if (changed) this.changed();
    return changed;
  }

  private async readHere(now: number) {
    const [stalls, sync] = await Promise.all([
      withDeadline(readBounded(join(this.store(), STALLS_FILE), STALLS_MAX), this.deadlineMs).catch(() => ""),
      withDeadline(readBounded(this.syncState(), SYNC_MAX), this.deadlineMs).catch(() => ""),
    ]);
    const s = stallsOf(stalls, now);
    this.here = s ? { stalls: s, waits: waitsOf(stalls, now), at: fileAt(stalls) } : null;
    let h = heldOf(sync);
    const commits = h.flatMap((x) => (x.commit ? [x.commit] : []));
    if (commits.length) {
      const inst = installedOf(await withDeadline(readBounded(this.installed(), SYNC_MAX), this.deadlineMs).catch(() => ""));
      const ask: Contains = async (repo, older, newer) => {
        const k = `${older} ${newer}`;
        if (this.known.has(k)) return this.known.get(k)!;
        const v = await withDeadline(this.contains(repo, older, newer), this.deadlineMs).catch(() => null);
        if (v !== null) this.known.set(k, v);
        return v;
      };
      const over = await superseded(commits, inst, ask);
      h = h.filter((x) => !(x.commit && over.has(x.commit)));
    }
    this.held = h.length ? { list: h, at: now } : null;
    const card = cardOf(sync);
    this.card = card ? { card, at: now } : null;
  }

  private async readThere(now: number) {
    let known: string[] = [];
    try { known = (await withDeadline(this.machines(), this.deadlineMs)).filter((m) => m && typeof m.name === "string" && !m.temporary).map((m) => m.name); }
    catch { known = []; }
    for (const m of [...this.there.keys()]) if (!known.includes(m)) this.there.delete(m);
    await Promise.all(known.map(async (m) => {
      // switched off while the machines were listed: nothing more is asked
      if (!this.on() || this.pending.has(m)) return this.dropStale(m, now);
      this.pending.add(m);
      const call = this.exec!(m, ["sh", "-c", readThereScript()], THERE_S);
      void call.catch(() => {}).finally(() => this.pending.delete(m));
      try {
        const r = await withDeadline(call, this.deadlineMs);
        const s = r.code === 0 ? stallsOf(r.stdout, now) : null;
        if (s) this.there.set(m, { stalls: s, waits: waitsOf(r.stdout, now), at: fileAt(r.stdout) }); else this.there.delete(m);
      } catch {
        // out of reach or slow: its last read stays while it is still fresh, then goes
        this.dropStale(m, now);
      }
    }));
  }

  private dropStale(m: string, now: number) {
    const was = this.there.get(m);
    if (was && now - was.at > STALE_MS) this.there.delete(m);
  }

  private stamp(now: number) {
    // each wait as it reads, and whether its kind's limit has passed (LIMITS): crossing one is a change too
    // and whether each machine's read is still fresh (from its file's own time): one going stale is a change too
    const waits = (v: Read | null) => v && now - v.at <= STALE_MS && v.waits.map((w) => [w.id, w.since, w.cause, w.what, w.more, now >= w.since + LIMITS[w.kind]]);
    return JSON.stringify([[...this.there].map(([m, v]) => [m, [...v.stalls], waits(v)]), this.here && [...this.here.stalls], waits(this.here), this.held?.list, this.card?.card.rev]);
  }

  /** dmalis/shepherdr#597: the overdue list, oldest first: each wait read (this machine's and each linked one's, while
   *  fresh) whose kind's limit has passed, named, linked to its task or its space's chat when the page can open it, and
   *  in its space. One row per task of its state's waits (stopped, waiting, quiet, late), as its row shows one, and one
   *  for each other project's task it waits on (after), each named;
   *  a stall only for a plain Working task, as its row's line */
  private waitRows(snap: Snapshot, rows: any[], now: number, fresh: (x: Read | null) => Read | null): StallWait[] {
    const byKey = new Map(rows.map((r) => [`${r.machine ?? ""}|${r.slug}#${r.id}`, r]));
    const tasks = new Map(snap.tasks.map((t) => [t.id, t]));
    const places = new Map((snap.places ?? []).map((p) => [p.id, p]));
    const sources: [string | null, RawWait[]][] = [[null, fresh(this.here)?.waits ?? []],
      ...[...this.there].map(([m, v]): [string, RawWait[]] => [m, fresh(v)?.waits ?? []])];
    const out: StallWait[] = [];
    const one = new Set<string>();
    const listed = new Set<string>();
    for (const [m, list] of sources) {
      for (const w of list) {
        const r = w.task ? byKey.get(`${m ?? ""}|${w.task}`) : null;
        const t = r ? tasks.get(r.machine ? `${r.machine}:${r.ref}` : r.ref) : undefined;
        // a wait Shepherdr settles comes from the projection below, never from its kept row; so does a statement's
        // (Statements never ask: a wait on no one, a stall only once its agent stayed idle past its limit)
        if ((t && SETTLES.has(w.kind) && (withShepherdr(t) || !!t.action?.statement)) || now < w.since + LIMITS[w.kind]) continue;
        if (TASK_KINDS.has(w.kind)) {
          // a task's own wait needs its task in the snapshot: one removed, done or archived waits on nothing
          if (!t || t.archived || t.status === "done") continue;
          if (w.kind === "waiting" && !stillWaits(t, w.id)) continue;
          if ((w.kind === "quiet" || w.kind === "late") && (!t || t.status !== "work" || t.action || t.stopped || t.accepting)) continue;
          const k = `${m ?? ""}|${w.kind === "after" ? w.id : w.task}`;
          if (one.has(k)) continue;
          one.add(k);
        }
        const sp = w.space ? [m ? `${m}/${w.space}` : w.space, w.space].find((x) => places.has(x)) : undefined;
        const place = t?.place || sp;
        let what = (TASK_KINDS.has(w.kind) && t?.name) || w.what || t?.name || "A task";
        // a message or request for an Assistant names where it goes: its space, and its machine when not this one
        const to = !w.task && sp ? places.get(sp)?.name : undefined;
        const dest = to && (m ? `${to} on ${m}` : to);
        // task "Handoff rows say what": a request with its asker on record keeps its subject as what waits, and says
        // who asked and where it goes on its own (the page's second line); one from an older shepherdr-task as before
        const req = REQUESTS.has(w.kind) && w.from ? { from: w.from, ...(w.by ? { by: w.by } : {}), ...(dest ? { to: dest } : {}) } : null;
        if (dest && !req && (w.kind === "held" || w.kind === "ask")) {
          what = w.kind === "held" ? `A message for ${dest}’s Assistant` : `${w.what || "A request"} to ${dest}`;
        }
        if (t && TASK_KINDS.has(w.kind)) listed.add(t.id);
        out.push({ id: `${m ?? ""}|${w.id}`, kind: w.kind, what, since: w.since, cause: w.cause, ...(w.observed ? { observed: true as const } : {}),
          ...(t ? { task: t.id } : {}), ...(place ? { place } : {}), ...(w.more ? { more: w.more } : {}), ...(req ? { request: req } : {}) });
      }
    }
    // #883: each late wait Shepherdr settles, from the projection: its since and its cause are its task row's (what it
    // says after "Waiting on Shepherdr since"), one row per task (its stop first). Only an open task has a wait's action.
    // #965: a stalled one's cause is what its delivery check found
    for (const t of snap.tasks) {
      // Statements never ask: its agent idle past its limit after words that asked nothing, a stall that is nobody's
      if (listed.has(t.id) || !(lateWait(t) || statementStalled(t))) continue;
      out.push({ id: `|late-wait:${t.action!.id}`, kind: "waiting", what: t.name, since: t.action!.since, cause: stallCauseOf(t) ?? (t.action!.what || null), task: t.id,
        ...(t.place ? { place: t.place } : {}) });
    }
    return out.sort((a, b) => a.since - b.since);
  }

  /** the snapshot with its quiet lines: each stalled Working task's `stall`, `stalls.held` and `stalls.waits`. Nothing
   *  while off. It reads no file and waits on nothing: only what the last read() kept, while that is fresh. */
  apply(snap: Snapshot, rows: any[], now = Date.now()): Snapshot {
    if (!this.on()) return snap;
    try {
      const fresh = <T extends { at: number }>(x: T | null) => (x && now - x.at <= STALE_MS ? x : null);
      const byId = new Map(rows.map((r) => [r.machine ? `${r.machine}:${r.ref}` : r.ref, r]));
      const here = fresh(this.here)?.stalls;
      // its machine's stalls (null: this one's), by its key "<slug>#<id>"
      const of = (m: string | null, key: string) => (m ? fresh(this.there.get(m) ?? null)?.stalls : here)?.get(key) ?? null;
      let any = false;
      const tasks = snap.tasks.map((t) => {
        // only a plain Working task: one with an action, stopped or archived already says what it waits on
        if (t.status !== "work" || t.archived || t.action || t.stopped || t.accepting) return t;
        const r = byId.get(t.id);
        const s = r ? of(r.machine ?? null, `${r.slug}#${r.id}`) : null;
        if (!s) return t;
        any = true;
        return { ...t, stall: s };
      });
      // a run is linked only while the page can open it: its task is in this snapshot
      const shown = new Set(snap.tasks.map((t) => t.id));
      const held: StallHeld[] = (fresh(this.held)?.list ?? []).map((h) => {
        const r = h.run && rows.find((x) => !x.machine && x.ref === h.run!.key && x.folder === h.run!.folder);
        return { id: h.id, what: h.what, since: h.since, ...(r && shown.has(r.ref) ? { task: r.ref } : {}) };
      });
      const waits = this.waitRows(snap, rows, now, fresh);
      const open = this.cardOn() ? fresh(this.card)?.card : undefined;
      const run = open && rows.find((x) => !x.machine && x.ref === open.run && x.folder === open.folder);
      const stableCard = open ? { ...open, ...(run && shown.has(run.ref) ? { task: run.ref } : {}) } : null;
      return { ...snap, ...(stableCard ? { stableCard } : {}), ...(any ? { tasks } : {}), ...(held.length || waits.length ? { stalls: { held, ...(waits.length ? { waits } : {}) } } : {}) };
    } catch {
      return snap;
    }
  }
}

function withDeadline<T>(p: Promise<T>, ms: number): Promise<T> {
  let t: ReturnType<typeof setTimeout> | undefined;
  return Promise.race([p, new Promise<T>((_, no) => { t = setTimeout(() => no(new Error("too slow")), ms); })]).finally(() => clearTimeout(t));
}
