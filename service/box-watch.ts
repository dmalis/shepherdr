// Words left in the box (#965, core rebuild layer 9; VISION promise 2): a message the developer sends from the app is
// sent only once its agent took it in. Claude Code puts a message back in its box when it is stopped right after taking
// it (Esc, the app's Stop: the turn is cut before it answers, though its log keeps the words), and Codex can keep one in
// its composer. The send watched the box only about 16 s, and never Codex's, so "whats the status?" sat unsent for an
// hour, the chat said Read, and a later send glued onto it ("whats the status?a later delivery").
//
// Each app send is watched here until its agent answered after it (its log, newer than the receipt taken before it
// went), its terminal ended, or a day passed with its words not in the box. At
// each look (the agent's word changing, and a slow timer): when the box holds it on two looks STEADY apart, it is
//   - typed in once more by Shepherdr (its Enter, nothing typed) when the box holds exactly it and the agent rests at
//     its prompt, once per message;
//   - else left: the chat shows "Not sent: your words are still in …'s box since <time>", with Send again and Discard
//     (`left`, read by the chat view, service/compat.ts).
// Never typed over or merged with other words: Send again presses Enter only on exactly this message, and types it
// afresh only when the box no longer holds it and its log doesn't have it; Discard clears only exactly this message (the
// Assistant's answer, 2026-12-03: they are Shepherdr's words, and left there they hold every later delivery), and is
// refused on words changed there. A new send to that agent waits behind it: on the watch's word (blocks) and, in the
// same turn that would type it, on its screen (holds, core/send.js sendTyped). Exact means all of the box: the same
// words (whitespace aside: both CLIs wrap lines), one marker per picture and none more. Turned down: pressing Enter on any words in the box (they may be the person's own) and
// trusting the log's user item alone (Claude Code keeps it when it hands the words back).
import { join } from "node:path";
import { existsSync, readFileSync } from "node:fs";
import { AgentState } from "../web/shared/protocol-gen.ts";
import { agentState } from "./agent-state.ts";
import { boxText, inBox } from "../core/send.js";
import { dialogOpen } from "../core/screens.js";
import { kindOf } from "../core/chat-reader.js";
import { DATA } from "./paths.ts";
import { save } from "./saves.ts";

/** how the box holds it: all of it, only its markers, or its first words changed there */
export type Held = "exact" | "marked" | "edited";
/** one app send watched. prior: the log's last item with the same words before it went (priorIn), so an earlier
 *  message of the same words, answered, never counts for this one. seen: the first look that found it in the box; left: shown as Not sent since then;
 *  submitted: when Shepherdr pressed its Enter (once); discarded: the developer's Discard; logOnly (layer 12e): only its
 *  log's receipt is looked for (a started agent's first message, one a restart found may have gone in): never Entered,
 *  cleared, marked Not sent nor holding a later send, as the box may hold the developer's own new words; its kind ("":
 *  not known yet) is read from its terminal once it is up */
export type Watched = { addr: string; kind: string; cid: string; body: string; text: string; at: number; prior?: string; logOnly?: boolean; seen?: number; left?: { since: number; held: Held; busy: boolean }; submitted?: number; discarded?: number };
/** what one look saw: the box (null: none shows, undefined: unreadable), the agent's word, a dialog of its own open,
 *  whether its log has an answer after the message */
export type Look = { box: string | null | undefined; state: AgentState; dialog: boolean; replied: boolean };
/** what one look says of a watched send: taken (its agent answered after it), gone (its agent ended), unknown (the box
 *  couldn't be read), clear (not in the box), seen (in the box, once), submit (its Enter, once), left (Not sent) */
export const Verdict = { TAKEN: "taken", GONE: "gone", UNKNOWN: "unknown", CLEAR: "clear", SEEN: "seen", SUBMIT: "submit", LEFT: "left" } as const;
export type Verdict = (typeof Verdict)[keyof typeof Verdict];

/** two looks this far apart before words in the box count: Codex shows a message in its composer for a moment while it
 *  steers it in, and Claude Code while it reads its pictures */
export const STEADY = 4_000;
/** how often a watched agent's box is read when nothing changed */
export const LOOK_EVERY = 15_000;
/** how long a send is watched at most */
export const KEEP = 24 * 60 * 60_000;

/** The rule for one watched send at one look. Pure. */
export function judge(w: Watched, look: Look, now: number): Verdict {
  if (look.state === AgentState.GONE) return Verdict.GONE;
  // (12e: one watched for its log only: its receipt, else nothing to do at this look)
  if (w.logOnly) return look.replied ? Verdict.TAKEN : Verdict.CLEAR;
  const held = look.box ? inBox(look.box, w.body) : null;
  if (look.replied && !held) return Verdict.TAKEN;
  if (look.box === undefined) return Verdict.UNKNOWN;
  if (!held) return Verdict.CLEAR;
  if (w.seen === undefined || now - w.seen < STEADY) return Verdict.SEEN;
  if (held === "exact" && look.state === AgentState.RESTING && !look.dialog && !w.submitted && !w.discarded) return Verdict.SUBMIT;
  return Verdict.LEFT;
}

export type BoxIo = {
  /** hc, as the send uses it (read, keys) */
  hc: (args: string[]) => Promise<{ code: number; stdout: string; stderr: string }>;
  /** herdr-core's record of the terminal (undefined: none) */
  terminal: (addr: string) => any;
  /** its agent's log (core/chat-log.js's items) */
  items: (addr: string) => any[] | undefined;
  now: () => number;
};

const FILE = () => join(process.env.SHEPHERDR_DATA || DATA, "box-watch.json");
/** words for a Send again that can't go */
export const EDITED = "Its box has other words in it now. Send or clear them in its terminal, then Send again.";
export const ASKS = "It asks something in its terminal. Answer it there first.";
export const UNREAD = "Its box couldn't be read. Try again in a moment.";
export const GONE_WORDS = "That message isn't in its box any more.";
/** words for a Discard that can't clear them */
export const CHANGED = "Its box has other words in it now. Clear them in its terminal.";
export const STILL = "Its words are still in its box. Clear them in its terminal.";

export class BoxWatch {
  private list: Watched[] = [];
  private next = new Map<string, number>();
  /** each watched agent's log as its last look saw it (logMark) */
  private logs = new Map<string, string>();
  private restored = false;
  private timer: ReturnType<typeof setInterval> | null = null;
  private passing = false;
  /** a chat's Not sent marks changed (its pages are told: Chats publishes on markOf) */
  onChange: ((addr: string) => void) | null = null;
  /** layer 12c: a watched send its agent took in (Verdict.TAKEN), by its id */
  onTaken: ((cid: string, addr: string) => void) | null = null;
  constructor(private io: BoxIo | null = null, private file = FILE) {}
  /** the service's hc, terminals and logs (actions.ts binds them on its first send) */
  bind(io: BoxIo) { this.io = io; }

  /** watch one app send that went in (its cid, the words typed, the words the developer wrote) */
  watch(addr: string, kind: string, s: { cid: string; body: string; text: string; at: number; prior?: string; logOnly?: boolean }) {
    this.restore();
    const was = this.list.find((w) => w.cid === s.cid);
    this.list = [...this.list.filter((w) => w.cid !== s.cid), { addr, kind, ...s, ...(was?.prior !== undefined && s.prior === undefined ? { prior: was.prior } : {}) }];
    this.next.set(addr, 0);
    this.save();
    this.start();
  }

  /** the developer's words of this agent still in its box, or discarded there: what the chat marks Not sent */
  leftOf(addr: string): Watched[] {
    this.restore();
    return this.list.filter((w) => w.addr === addr && (w.left || w.discarded));
  }
  /** a message of the developer's sits in this agent's box, or was seen there: a new send waits behind it (never glued
   *  onto it) until a look finds it gone */
  blocks(addr: string) {
    this.restore();
    return this.list.some((w) => w.addr === addr && ((w.left && !w.discarded) || w.seen !== undefined));
  }
  /** Right before a send types into this agent (core/send.js sendTyped, in the same turn): its screen holds words of
   *  another watched message of the developer's (not `cid`, the one going now). Seen so, they are looked at again soon. */
  holds(addr: string, screen: string, cid?: string): boolean {
    this.restore();
    const now = this.io?.now() ?? Date.now();
    let found = false;
    for (const w of this.list) {
      if (w.addr !== addr || w.cid === cid || w.logOnly || !inBox(boxText(screen, w.kind), w.body)) continue;
      found = true;
      w.seen ??= now;
    }
    if (found) this.next.set(addr, 0);
    return found;
  }
  /** Task "Delivered once the agent acts": the agents with a send watched now, whose logs are read for its receipt
   *  whether or not a page has their chat open (service/chats.ts keeps them followed). Before, a chat's log was read
   *  only while a page showed it, so a message sent and left was never confirmed. */
  addresses(): string[] {
    this.restore();
    return [...new Set(this.list.filter((w) => !w.discarded).map((w) => w.addr))];
  }
  /** the log's receipt to keep with a send about to go (priorIn) */
  priorOf(addr: string, text: string) { return priorIn(this.io?.items(addr), text); }
  /** 12e: its log's position now, as a receipt to keep: {prior} (none: no earlier message of these words), or null
   *  when its log can't be read now (then no later message can be told apart from an earlier one) */
  positionOf(addr: string, text: string): { prior?: string } | null {
    const items = this.io?.items(addr);
    if (!Array.isArray(items)) return null;
    const prior = priorIn(items, text);
    return prior ? { prior } : {};
  }
  /** what the chat shows of this agent's left words: a page is told when it changes */
  markOf(addr: string): string {
    return JSON.stringify(this.leftOf(addr).map((w) => [w.cid, w.left?.since ?? null, w.left?.held ?? null, !!w.left?.busy, !!w.discarded]));
  }
  get(cid: string) {
    this.restore();
    return this.list.find((w) => w.cid === cid);
  }

  /** look again at this agent soon (its word changed) */
  poke(addr: string) {
    if (this.list.some((w) => w.addr === addr)) this.next.set(addr, 0);
  }

  /** One look at each watched agent that is due (all: every one now). */
  async pass(all = false) {
    this.restore();
    const io = this.io;
    if (this.passing || !io) return;
    this.passing = true;
    try {
      const now = io.now();
      const before = JSON.stringify(this.list);
      const addrs = [...new Set(this.list.map((w) => w.addr))];
      const marks = new Map(addrs.map((a) => [a, this.markOf(a)]));
      // a day at most, unless its words are still left in the box (then until they are sent, discarded or cleared)
      this.list = this.list.filter((w) => now - w.at < KEEP || (w.left && !w.discarded) || w.seen !== undefined);
      for (const addr of new Set(this.list.map((w) => w.addr))) {
        // due on its timer, or now when its log changed since its last look (its agent took the message: a call, a
        // thinking block, words), so its receipt waits for no timer
        const mark = logMark(io.items(addr));
        if (!all && (this.next.get(addr) ?? 0) > now && mark === this.logs.get(addr)) continue;
        this.logs.set(addr, mark);
        this.next.set(addr, now + LOOK_EVERY);
        const ws = this.list.filter((w) => w.addr === addr && !(w.discarded && !w.left));
        if (!ws.length) continue;
        const k = io.terminal(addr);
        // (12e: a started agent's kind, once its terminal is known; until then it waits)
        for (const w of ws) if (!w.kind) w.kind = kindOf(k) ?? "";
        if (ws[0].kind !== "claude" && ws[0].kind !== "codex") continue;
        const word = agentState(k ?? null);
        const screen = word.state === AgentState.GONE ? undefined : await this.screen(addr);
        const box = screen === undefined ? undefined : boxText(screen, ws[0].kind);
        const dialog = screen !== undefined && dialogOpen(screen);
        for (const w of ws) {
          const v = judge(w, { box, state: word.state, dialog, replied: repliedIn(io.items(addr), w) }, now);
          // layer 12c: Delivered in the store only when the log holds these very words, never a longer message that
          // starts with them (lastSaid's match is by the first words)
          // (12e's final check: its own receipt, wherever it is in the log, is taken; an answer to another message that
          // holds its words, "Do not continue" for "continue", is not: its log alone is watched on, as its box is past it)
          if (v !== Verdict.GONE && wholeIn(io.items(addr), w)) { this.onTaken?.(w.cid, addr); this.drop(w.cid); continue; }
          if (v === Verdict.TAKEN) { Object.assign(w, { logOnly: true, seen: undefined, left: undefined }); continue; }
          if (v === Verdict.GONE) this.drop(w.cid);
          else if (v === Verdict.CLEAR) { w.seen = undefined; w.left = undefined; }
          else if (v === Verdict.SEEN) { w.seen ??= now; this.next.set(addr, Math.min(this.next.get(addr) ?? Infinity, w.seen + STEADY)); }
          else if (v === Verdict.SUBMIT) {
            // its Enter, once: the box holds exactly it and nothing else
            const r = await io.hc(["keys", addr, "enter"]).catch(() => null);
            if (r?.code === 0) { w.submitted = now; w.seen = undefined; w.left = undefined; this.next.set(addr, now + STEADY); }
          } else if (v === Verdict.LEFT) {
            const held = (inBox(box, w.body) ?? "edited") as Held;
            w.left = { since: w.left?.since ?? w.seen ?? now, held, busy: word.state !== AgentState.RESTING };
          }
        }
      }
      if (JSON.stringify(this.list) !== before) this.save();
      for (const a of addrs) if (this.markOf(a) !== marks.get(a)) this.onChange?.(a);
    } finally {
      this.passing = false;
    }
  }

  /** Send again on one left in the box: its Enter when the box holds exactly it; "type" when the box no longer holds it
   *  (the caller types it afresh, by the same id); refused when its words were changed there or the agent asks. */
  async again(cid: string): Promise<"entered" | "type"> {
    const w = this.get(cid);
    // (12e's final check: one watched in its log only is never Entered nor typed again here: its box may hold the
    // developer's own new draft of the same words)
    if (!w || w.discarded || w.logOnly) throw new Error(GONE_WORDS);
    const word = agentState(this.bound().terminal(w.addr) ?? null);
    if (word.state === AgentState.GONE) throw new Error("That agent isn't running.");
    const screen = await this.screen(w.addr);
    if (screen === undefined) throw new Error(UNREAD);
    if (word.state === AgentState.ASKING || dialogOpen(screen)) throw new Error(ASKS);
    const held = inBox(boxText(screen, w.kind), w.body);
    if (held === "edited") throw new Error(EDITED);
    const now = this.bound().now();
    if (held) {
      const r = await this.bound().hc(["keys", w.addr, "enter"]).catch(() => null);
      if (r?.code !== 0) throw new Error("Its Enter didn't go. Try again in a moment.");
      Object.assign(w, { seen: undefined, left: undefined, submitted: w.submitted ?? now });
      this.next.set(w.addr, now + STEADY);
      this.save();
      this.onChange?.(w.addr);
      return "entered";
    }
    Object.assign(w, { seen: undefined, left: undefined });
    this.save();
    this.onChange?.(w.addr);
    // its log has it since it went (the developer sent it from the terminal meanwhile): typed again it would go twice
    if (loggedIn(this.bound().items(w.addr), w)) return "entered";
    return "type";
  }

  /** Discard: it is no longer sent. Its words are cleared from the box only when it holds exactly them (Ctrl+U, which
   *  both CLIs read as "delete to the line's start" and Claude Code's Ctrl+Y brings back), never other words. */
  async discard(cid: string) {
    const w = this.get(cid);
    // (12e's final check: nor cleared there)
    if (w?.logOnly) throw new Error(GONE_WORDS);
    if (!w || w.discarded) return;
    const word = agentState(this.bound().terminal(w.addr) ?? null);
    if (word.state !== AgentState.GONE) {
      let screen = await this.screen(w.addr);
      if (screen === undefined) throw new Error(UNREAD);
      const held = (s: string | undefined) => (s === undefined ? null : inBox(boxText(s, w.kind), w.body));
      // changed there: they are the developer's words now, never cleared (nor marked discarded while they hold the line)
      if (held(screen) === "edited") throw new Error(CHANGED);
      if (held(screen)) {
        if (word.state === AgentState.ASKING || dialogOpen(screen)) throw new Error(ASKS);
        // a line at a time: at most two presses a line, stopping once none of it is left
        const most = Math.min(40, w.body.split("\n").length * 2 + 2);
        for (let i = 0; i < most && held(screen) && held(screen) !== "edited"; i++) {
          if ((await this.bound().hc(["keys", w.addr, "ctrl+u"]).catch(() => null))?.code !== 0) break;
          screen = await this.screen(w.addr);
        }
        if (held(screen) === "edited") throw new Error(CHANGED);
        if (held(screen) || screen === undefined) throw new Error(STILL);
      }
    }
    Object.assign(w, { discarded: this.bound().now(), left: undefined, seen: undefined });
    this.save();
    this.onChange?.(w.addr);
  }

  /** tests: a fresh service (wipe: nothing on disk either) */
  forget(wipe = false) {
    this.list = [];
    this.next.clear();
    this.logs.clear();
    this.restored = wipe;
    if (wipe) this.save();
    if (this.timer) { clearInterval(this.timer); this.timer = null; }
  }

  private bound(): BoxIo {
    if (!this.io) throw new Error("Shepherdr isn't ready yet. Try again in a moment.");
    return this.io;
  }
  private drop(cid: string) { this.list = this.list.filter((w) => w.cid !== cid); }
  private async screen(addr: string): Promise<string | undefined> {
    const r = await this.bound().hc(["read", addr, "--lines", "0"]).catch(() => null);
    return r && r.code === 0 ? r.stdout ?? "" : undefined;
  }
  /** looks on its own timer (a test drives pass() itself: no look reaches a real hc after it) */
  auto = process.env.NODE_ENV !== "test";
  private start() {
    if (this.timer || !this.auto || typeof setInterval !== "function") return;
    this.timer = setInterval(() => {
      if (!this.list.length && this.timer) { clearInterval(this.timer); this.timer = null; return; }
      void this.pass().catch(() => undefined);
    }, 2_000);
    (this.timer as any).unref?.();
  }
  private save() {
    save("box-watch", "Messages watched in their box", this.file(), JSON.stringify(this.list), 0o600);
  }
  private restore() {
    if (this.restored) return;
    this.restored = true;
    try {
      if (!existsSync(this.file())) return;
      const kept = JSON.parse(readFileSync(this.file(), "utf8"));
      if (Array.isArray(kept)) for (const w of kept) if (w && typeof w.cid === "string" && typeof w.addr === "string" && !this.list.some((x) => x.cid === w.cid)) this.list.push(w);
    } catch {}
    if (this.list.length) this.start();
  }
}

/** the service's one watch */
export const boxWatch = new BoxWatch();

const said = (v: string) => String(v ?? "").replace(/^\s*<hc\b[^>]*\/>\s*$/gm, "").replace(/^\s*<hc task=[^\n]*<\/hc>\s*$/gm, "").replace(/\s+/g, " ").trim();
/** what the agent says in its log (core/chat-log.js item kinds): an answer after the message */
const REPLIES: ReadonlySet<string> = new Set(["agent", "tools", "ask", "artifact"]);
/** a user item's stamps (core/chat-log.js) that say its agent's turn went on after it, though no item shows it: quiet
 *  (it answered with only a reaction or a no-reply), began (it thought: a thinking block, before any call or words) */
const stamped = (x: any) => !!(x?.quiet || x?.began);
/** Its agent took its turn after the log's message at j: anything it did or said after it (a call, words, a question,
 *  an artifact), a thinking block, or an answer of only a reaction or a no-reply. A message so taken was received:
 *  Delivered as soon as its log shows it, never left Not yet confirmed while its agent works on it (the 14:17 case: a
 *  message whose agent ran two commands before it wrote a word). */
const answeredAfter = (items: any[], j: number) =>
  stamped(items[j]) || items.slice(j + 1).some((y) => y && (REPLIES.has(y.kind) || (y.kind === "user" && stamped(y))));
/** what a look last saw of an agent's log: a new item, or a stamp on its newest message, makes its next look due now */
const logMark = (items: any[] | undefined) => {
  if (!Array.isArray(items) || !items.length) return "";
  const u = items.findLast((x) => x?.kind === "user");
  return `${items.length}:${idOf(items[items.length - 1])}:${u?.quiet ?? ""}:${u?.began ?? ""}`;
};
/** how much earlier than the service's clock an agent's log may stamp a message (another machine's clock) */
const CLOCKS = 60_000;
/** 12e's final check: an agent on this machine stamps its log by the same clock, in milliseconds, after the send went
 *  (`at` is read before it is typed), so a send watched in its log only (a restored one, a first message, one past its
 *  box) counts only a message from then on: an older one of the same words its log showed late (a stale read) is
 *  never its receipt. Another machine's keeps CLOCKS. */
const SAME_CLOCK = 0;
/** from when a log's message may be this send's */
const fromOf = (w: { at: number; addr?: string; logOnly?: boolean }) => w.at - (w.logOnly && w.addr && !w.addr.includes("/") ? SAME_CLOCK : CLOCKS);
const idOf = (x: any) => String(x?.id ?? `@${x?.at ?? ""}`);
/** the log's last message of the developer's with these words (from `since` on): its place, or -1 */
function lastSaid(items: any[] | undefined, text: string, since = -Infinity): number {
  const want = said(text).slice(0, 60);
  if (!want || !Array.isArray(items)) return -1;
  for (let j = items.length - 1; j >= 0; j--) {
    const x = items[j];
    if (x?.kind === "user" && !x.from && (x.at ?? 0) >= since && said(x.text).includes(want)) return j;
  }
  return -1;
}
/** The receipt kept with a send before it goes: the log's last message with the same words (its id), so only a newer
 *  one is this send's. */
export function priorIn(items: any[] | undefined, text: string): string | undefined {
  const i = lastSaid(items, text);
  return i >= 0 ? idOf(items![i]) : undefined;
}
/** Its log has this message, newer than its receipt: it went in (taken, or queued in its CLI). */
export function loggedIn(items: any[] | undefined, w: Pick<Watched, "text" | "at" | "prior"> & Partial<Pick<Watched, "addr" | "logOnly">>): boolean {
  const i = lastSaid(items, w.text, fromOf(w));
  return i >= 0 && !(w.prior && idOf(items![i]) === w.prior);
}
/** Layer 12c: the log's message that counts for this send holds exactly its words (what was typed, or the developer's
 *  own words), not only its first ones: the receipt Delivery records as taken. (12e: a started agent's first message
 *  is watched with what its start typed, its template's words and the developer's, as its body: exactly that.) */
export function wholeIn(items: any[] | undefined, w: Pick<Watched, "text" | "body" | "at" | "prior"> & Partial<Pick<Watched, "addr" | "logOnly">>): boolean {
  // (12e's final check: the newest message of exactly these words, answered after it, however many messages that only
  // hold its words ("Do not continue") came after it)
  if (!Array.isArray(items)) return false;
  const want = [said(w.body), said(w.text)], since = fromOf(w);
  for (let j = items.length - 1; j >= 0; j--) {
    const x = items[j];
    if (x?.kind !== "user" || x.from || (x.at ?? 0) < since || !want.includes(said(x.text))) continue;
    return !(w.prior && idOf(x) === w.prior) && answeredAfter(items, j);
  }
  return false;
}
/** Its agent answered after it: the log has this message (newer than its receipt) and anything of the agent's after
 *  it. Claude Code's log keeps a message it handed back to its box, with nothing after it: that is not taken. Nor is
 *  an earlier message of the same words that was answered ("Go ahead" twice). */
export function repliedIn(items: any[] | undefined, w: Pick<Watched, "text" | "at" | "prior"> & Partial<Pick<Watched, "addr" | "logOnly">>): boolean {
  if (!loggedIn(items, w)) return false;
  const i = lastSaid(items, w.text, fromOf(w));
  return answeredAfter(items!, i);
}
