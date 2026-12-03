// Needs you 4/6, exact links (dmalis/shepherdr; the design: docs/specs/needs-you.md). What the service remembers about
// its alerts, on disk (alerted.json, owner-only, in the service's folder), so a restart or a reconnect never sends one
// again and a late tap can say what came of it:
// - sent: every alert as last made (service/push.ts alertsOf), written before any of them is sent. One that went away
//   stays 10 minutes more, so an alert that blinks out and back (a card read again, a machine's link coming back) is
//   the same alert, not a new one. One about a new round of the same thing (a task Ready again) names a new action.
// - actions: each of the person's open actions (web/shared/attention.ts) and, once it closed, how: answered (the person
//   answered its card, wrote in its chat or accepted its task, anywhere in Shepherdr) or moved on by itself. Kept 7 days.
// - owed (layer 7, part 2): each alert made to go out, from the moment it is kept until its bell row is saved and its
//   push has gone (main.ts alertNew: owe, the bell, the push, then paid). One still owed after a restart is made
//   again, once: the bell (inbox.ts record's `owed`) adds no second row for it. A push that settled before its bell
//   row was confirmed leaves it owed, marked pushed: never pushed again, paid once the row is confirmed. One not made
//   now stays owed while its source can't say (its machine away, however long) and is let go only once its source,
//   reachable, has gone without it 10 minutes (Codex's audit of the rebuild, 2026-12-03).
// An alert sent goes one way to each device: to its app on screen as a notice of its own (eventOf, over the page's
// socket), else as a push.
import { readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { DATA } from "./paths.ts";
import type { Attention } from "../web/shared/attention.ts";
import type { Outcome } from "../web/shared/action-link.ts";
import type { AlertEvent } from "../web/shared/types.ts";
import { log } from "./logs.ts";

/** an alert gone this long is gone: a new one under its key is new */
export const GONE_GRACE_MS = 10 * 60_000;
/** a closed action's outcome is kept this long, at most this many */
export const KEEP_MS = 7 * 24 * 3600_000;
export const KEEP_MAX = 500;
/** an action away this long is closed */
export const CLOSE_AFTER_MS = 20_000;

/** what is kept of an alert: whether it was quiet (muted, its machine out of reach) or sent, its action, and since when
 *  it is gone (none: made now) */
export type Kept = { action?: string; muted?: true; stale?: true; sent?: true; gone?: number };
/** an action of the person's: what it was, since when this service knows it, and, once gone, since when and how */
type Rec = { what: string; kind?: string; task?: string; place?: string; chat?: string; card: string | null; seen: number; missing?: number; closed?: number; outcome?: Outcome["outcome"] };
/** at most this many owed alerts are kept: past it, the oldest not made now go (only a bound on the file: each is
 *  owed until told, or its source, reachable, cleared it) */
export const OWED_MAX = 500;

/** where an owed alert comes from (its space, its task: what main.ts's `away` asks about), the action (its round) it
 *  was owed for, and since when that source, reachable, no longer makes it. One with neither space nor task (a
 *  machine's own alert, or kept by a version that didn't note it) can't be asked: it stays owed until it is told */
type From = { place?: string; task?: string; action?: string; clear?: number };
/** what decides a source can't be read now (its machine away): main.ts alertNew's `away` */
type Away = (r: { task?: string; place?: string }) => boolean;

type File = { v: 1; sent: Record<string, Kept>; actions: Record<string, Rec>; touched: Record<string, number>; alerted?: Record<string, number>; owed?: Record<string, number>;
  pushed?: Record<string, number>; from?: Record<string, From> };

/** a made alert as push.ts alertsOf has it (only what is kept) */
type Made = { action?: string; muted?: true; stale?: true; sent?: true; place?: string; url?: string };

/** fork Needs you 6b: a wait's action (web/shared/attention.ts `wait:<id>`) */
const isWait = (action: string) => action.startsWith("wait:");

export class AlertLedger {
  private sent = new Map<string, Kept>();
  private actions = new Map<string, Rec>();
  /** a chat or a task the person acted on, and when (an answer, a message, an accept) */
  private touched = new Map<string, number>();
  /** fork Needs you 6b: each wait that reached the person, and when: a wait escalates once, so it never alerts again under
   *  any key (one question's lead task gone, Shepherdr back and then its deadline, a restart) */
  private alerted = new Map<string, number>();
  /** layer 7: each alert made to go out and not yet told (its bell row saved, its push sent), since when */
  private owed = new Map<string, number>();
  /** each owed alert whose push went before its bell row was confirmed, since when: owed still, never pushed again */
  private pushedAt = new Map<string, number>();
  /** each owed alert's source, as it was last made (none: owed by a version that didn't note it) */
  private from = new Map<string, From>();
  /** read from disk: false on the very first run (nothing is new then: what waits was there before) */
  readonly known: boolean;
  /** made once this run: from then on, what is new is new */
  private primed = false;
  private dirty = false;

  constructor(private file = join(DATA, "alerted.json"), private clock: () => number = Date.now) {
    let f: Partial<File> | null = null;
    try { f = JSON.parse(readFileSync(this.file, "utf8")); } catch {}
    this.known = !!f && f.v === 1;
    if (!this.known) return;
    // one already gone keeps its time; one open at the stop is open until the first snapshot says otherwise
    for (const [k, v] of Object.entries(f!.sent ?? {})) if (v && typeof v === "object") this.sent.set(k, v);
    for (const [k, v] of Object.entries(f!.actions ?? {})) if (v && typeof v === "object" && typeof v.seen === "number") this.actions.set(k, v);
    for (const [k, v] of Object.entries(f!.touched ?? {})) if (typeof v === "number") this.touched.set(k, v);
    for (const [k, v] of Object.entries(f!.alerted ?? {})) if (typeof v === "number") this.alerted.set(k, v);
    for (const [k, v] of Object.entries(f!.owed ?? {})) if (typeof v === "number") this.owed.set(k, v);
    for (const [k, v] of Object.entries(f!.pushed ?? {})) if (typeof v === "number" && this.owed.has(k)) this.pushedAt.set(k, v);
    for (const [k, v] of Object.entries(f!.from ?? {})) if (v && typeof v === "object" && this.owed.has(k)) this.from.set(k, v);
  }

  /** the alerts before this snapshot's, as push.ts pushChanges and the bell compare: the ones made last (or kept from
   *  before a restart) and the ones gone less than 10 minutes, or longer while their action isn't known to be closed (a
   *  machine away for long, read again with the same question: not new), less any whose key now names another action
   *  (a new round). null: the first run ever, nothing is new. */
  prior(now: Map<string, Made>): Map<string, Kept> | null {
    if (!this.known && !this.primed) return null;
    const out = new Map<string, Kept>();
    for (const [k, v] of this.sent) {
      // made but never told (a restart came between): new again, so it goes once
      if (this.expired(v) || this.owed.has(k)) continue;
      const a = now.get(k)?.action;
      if (a && v.action && a !== v.action) continue;
      out.set(k, v);
    }
    // a wait that reached the person before, under whatever key: not new
    for (const [k, m] of now) if (!out.has(k) && !this.owed.has(k) && m.action && isWait(m.action) && this.alerted.has(m.action)) out.set(k, { action: m.action });
    return out;
  }

  /** the alerts made now, kept (before any is sent): each with what pushChanges set on it; one gone since keeps
   *  10 minutes. away: a source that can't be read now (its machine away): what it owes stays owed */
  keep(now: Map<string, Made>, away: Away = () => false) {
    const at = this.clock();
    for (const [k, v] of this.sent) if (!now.has(k)) {
      if (!v.gone) { this.sent.set(k, { ...v, gone: at }); this.dirty = true; }
      else if (this.expired(v)) { this.sent.delete(k); this.dirty = true; }
    }
    for (const [, a] of now) if (a.action && isWait(a.action) && !a.muted && !a.stale && !this.alerted.has(a.action)) { this.alerted.set(a.action, at); this.dirty = true; }
    for (const [k, a] of now) {
      const v: Kept = { ...(a.action ? { action: a.action } : {}), ...(a.muted ? { muted: true as const } : {}), ...(a.stale ? { stale: true as const } : {}), ...(a.sent ? { sent: true as const } : {}) };
      const was = this.sent.get(k);
      if (!was || was.gone || was.action !== v.action || !!was.muted !== !!v.muted || !!was.stale !== !!v.stale || !!was.sent !== !!v.sent) { this.sent.set(k, v); this.dirty = true; }
    }
    // one owed stays owed while it is not made and its source can't say (its machine away, however long; a restart's
    // first read before it can see it): told when it comes back. Only its source, reachable and without it for
    // 10 minutes, clears it. One whose source can't be asked (no space, no task) stays owed until it is told.
    // The same key about another action (a task Ready again) is a new round: owed from now, its push not yet gone
    for (const [k] of this.owed) {
      const a = now.get(k);
      const f = this.from.get(k);
      if (a) {
        if (a.action && f?.action && a.action !== f.action) { this.owed.set(k, at); this.pushedAt.delete(k); this.dirty = true; }
        this.source(k, a);
        continue;
      }
      if (!f || (!f.place && !f.task)) continue;
      if (away(f)) { if (f.clear) { this.from.set(k, { ...f, clear: undefined }); this.dirty = true; } continue; }
      if (!f.clear) { this.from.set(k, { ...f, clear: at }); this.dirty = true; }
      else if (at - f.clear >= GONE_GRACE_MS) this.settle(k);
    }
    if (this.owed.size > OWED_MAX) for (const [k] of [...this.owed].filter(([k]) => !now.has(k)).sort((x, y) => x[1] - y[1]).slice(0, this.owed.size - OWED_MAX)) this.settle(k);
    if (!this.known && !this.primed) this.dirty = true;
    this.primed = true;
  }

  /** these alerts are to go out: owed until paid(), kept with the next save (before any of them goes anywhere); now:
   *  the alerts made, for where each comes from */
  owe(keys: string[], now?: Map<string, Made>) {
    const at = this.clock();
    for (const k of keys) {
      if (!this.owed.has(k)) { this.owed.set(k, at); this.dirty = true; }
      const a = now?.get(k);
      if (a) this.source(k, a);
    }
  }

  /** an owed alert's source as made now (its space, its task), the clock of its clearing reset */
  private source(k: string, a: Made) {
    const task = taskOfUrl(a.url);
    const f: From = { ...(a.place ? { place: a.place } : {}), ...(task ? { task } : {}), ...(a.action ? { action: a.action } : {}) };
    const was = this.from.get(k);
    if (!was || was.place !== f.place || was.task !== f.task || was.action !== f.action || was.clear) { this.from.set(k, f); this.dirty = true; }
  }

  /** owed no more: told, or its source cleared it */
  private settle(k: string) {
    if (this.owed.delete(k)) this.dirty = true;
    if (this.pushedAt.delete(k)) this.dirty = true;
    if (this.from.delete(k)) this.dirty = true;
  }

  /** an owed alert's push settled: paid when its bell row is confirmed on disk, else still owed (its row is told again
   *  after a restart) and never pushed again (unpushed) */
  pushed(key: string, confirmed: boolean) {
    if (!this.owed.has(key)) return;
    if (confirmed) return this.settle(key);
    if (!this.pushedAt.has(key)) { this.pushedAt.set(key, this.clock()); this.dirty = true; }
  }

  /** the alerts to push, less any whose push went already (owed only for its bell row); one about another action
   *  under the same key (a new round) goes */
  unpushed<T extends { key: string; action?: string }>(out: T[]): T[] {
    return out.filter((a) => !this.pushedAt.has(a.key) || (!!a.action && !!this.from.get(a.key)?.action && a.action !== this.from.get(a.key)!.action));
  }

  /** what is owed, since when (the bell's `owed`: a row it made since then is this alert's, not a second one) */
  owing(): Map<string, number> { return new Map(this.owed); }

  /** these alerts were told (their bell row saved and confirmed; their push settled, or none was to go): owed no more */
  paid(keys: Iterable<string>) {
    for (const k of keys) this.settle(k);
  }

  /** an alert gone 10 minutes is gone, unless its action is still open: not seen closed (its machine away) */
  private expired(v: Kept) {
    if (!v.gone || this.clock() - v.gone < GONE_GRACE_MS) return false;
    const r = v.action ? this.actions.get(v.action) : undefined;
    return !r || !!r.missing || !!r.closed;
  }

  /** alerts made but not kept (the file couldn't be written): none of them went, so they are new next time */
  unsend(keys: string[]) {
    for (const k of keys) { const a = this.sent.get(k)?.action; if (a) this.alerted.delete(a); this.sent.delete(k); this.settle(k); }
    this.dirty = true;
  }

  /** the person acted on a chat or a task (POST /api/action: an answer, a message, an accept), or on one card of a
   *  chat (`<chat>#<card>`: its answer, its secret filled in) */
  touch(keys: (string | null | undefined)[]) {
    const at = this.clock();
    for (const k of keys) if (k) { this.touched.set(k, at); this.dirty = true; }
  }

  /** the open actions now: a new one is kept; one no longer open is missing from now, and closed once it stays away
   *  20 seconds (a snapshot read while machines are still coming back can lack it a moment). How it ended is judged as
   *  it goes: answered if the person acted on its chat or task since it was first seen, else moved on. A machine that
   *  can't be read keeps its actions (Needs you 5/6's keepLast), so they don't close. */
  track(att: Attention, away: (r: { task?: string; place?: string }) => boolean = () => false) {
    const at = this.clock();
    const open = new Set<string>();
    for (const a of att.actions) {
      if (a.owner !== "you") continue;
      open.add(a.id);
      const was = this.actions.get(a.id);
      const rec: Rec = { what: a.what, kind: a.kind, ...(a.task ? { task: a.task } : {}), ...(a.place ? { place: a.place } : {}), ...(a.chat ? { chat: a.chat } : {}), card: a.card, seen: was && !was.closed ? was.seen : at };
      if (!was || was.closed || was.missing || was.what !== rec.what || was.card !== rec.card || was.chat !== rec.chat) { this.actions.set(a.id, rec); this.dirty = true; }
    }
    for (const [id, r] of this.actions) {
      if (r.closed || open.has(id)) continue;
      if (!r.missing) {
        // its machine can't say now (away, still coming back): not gone, only unread
        if (away(r)) continue;
        // a card (a question, a permission) was answered on it, or by a message or keys in its chat; anything else of a
        // task's by its chat or the task itself (an accept, a resume)
        const card = r.kind === "prompt" || r.kind === "question";
        const keys = card ? [r.chat && r.card ? `${r.chat}#${r.card}` : null, r.chat] : [r.chat, r.task];
        const acted = keys.some((k) => k && (this.touched.get(k) ?? 0) >= r.seen);
        this.actions.set(id, { ...r, missing: at, outcome: acted ? "answered" : "moved" });
      } else if (at - r.missing >= CLOSE_AFTER_MS) this.actions.set(id, { ...r, closed: r.missing });
      else continue;
      this.dirty = true;
    }
    // closed ones older than a week, the oldest past 500, and touches older than a week: gone
    const closed = [...this.actions].filter(([, r]) => r.closed).sort((x, y) => y[1].closed! - x[1].closed!);
    for (const [i, [id, r]] of closed.entries()) if (i >= KEEP_MAX || at - r.closed! > KEEP_MS) { this.actions.delete(id); this.dirty = true; }
    for (const [k, t] of this.touched) if (at - t > KEEP_MS) { this.touched.delete(k); this.dirty = true; }
    for (const [k, t] of this.alerted) if (at - t > KEEP_MS) { this.alerted.delete(k); this.dirty = true; }
  }

  /** how an action ended (GET /api/outcome), from the moment it went: null while it is open, or unknown */
  outcome(id: string): Outcome | null {
    const r = this.actions.get(id);
    const at = r?.closed ?? r?.missing;
    if (!r || !at || !r.outcome) return null;
    return { id, outcome: r.outcome, at, what: r.what, ...(r.task ? { task: r.task } : {}), ...(r.place ? { place: r.place } : {}), ...(r.chat ? { chat: r.chat } : {}), card: r.card };
  }

  /** written only when something changed. False: it couldn't be; nothing may be sent then (it would go again) */
  save(): boolean {
    if (!this.dirty) return true;
    const f: File = { v: 1, sent: Object.fromEntries(this.sent), actions: Object.fromEntries(this.actions), touched: Object.fromEntries(this.touched), alerted: Object.fromEntries(this.alerted), owed: Object.fromEntries(this.owed),
      pushed: Object.fromEntries(this.pushedAt), from: Object.fromEntries(this.from) };
    try {
      const tmp = `${this.file}.tmp`;
      writeFileSync(tmp, JSON.stringify(f), { mode: 0o600 });
      renameSync(tmp, this.file);
      this.dirty = false;
      return true;
    } catch (err) {
      log.error("alerts: couldn't keep what was sent", { cause: err });
      return false;
    }
  }
}

/** an alert sent, as the app on screen says it (its words uncut): its key, its action, its link, and whether it stays
 *  until closed (an agent's own alert, #1561: a guard's approval code must reach the person) */
export function eventOf(key: string, a: { title: string; body: string; topic?: string; url?: string; place?: string; action?: string; full?: { title: string; body: string } }, at = Date.now()): AlertEvent {
  const task = taskOfUrl(a.url);
  return { key, ...(a.action ? { action: a.action } : {}), at, title: a.full?.title ?? a.title, body: a.full?.body ?? a.body, topic: String(a.topic ?? ""),
    ...(a.url ? { url: a.url } : {}), ...(a.place ? { place: a.place } : {}), ...(task ? { task } : {}), ...(key.startsWith("alert:") ? { sticky: true as const } : {}) };
}

/** an alert link's task (none: a space's chat, found by its space) */
function taskOfUrl(url: string | undefined): string | undefined {
  if (!url) return undefined;
  try { return new URL(url, "http://x/").searchParams.get("task") ?? undefined; } catch { return undefined; }
}
