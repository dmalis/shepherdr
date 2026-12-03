// The service's one link to herdr-core (hc connect): calls, plus the live event stream. When the core goes away
// the link comes back by itself (0.5 s, 1, 2, then every 5 s) and everyone listening hears "reset".
import { SESSION } from "./session.ts";
import { CHANNEL, HOME } from "./paths.ts";
import { coreProblem } from "./channel.ts";
import { CoreClient } from "./hc/client.ts";
import type { CoreNotification, CoreTerminal } from "./hc/protocol.ts";
import { inFront, NOT_TYPED, restRecord, atRest } from "../core/send.js";
import { agentMenuOf, dialogOpen, MENU_HISTORY } from "../core/screens.js";
import { DIALOG_FIRST } from "../core/asking.js";
import { agentState, type Screen, type Word } from "./agent-state.ts";
import { lastLook } from "./send-gate.ts";
import { log } from "./logs.ts";

const MENU_OPEN = "It waits on its own menu: answer that in its terminal first.";
// herdr-core sends a heartbeat every 15 s: three missed and the stream is lost, every word "not known since"
export const HEARTBEAT_LOST_MS = 45_000;

/** A terminal's word as the one subscription knows it (docs/specs/layers/6-agent-state.md, "The Hub's word"): known
 *  false while the stream is lost, its cause then saying since when. */
export type HubWord = Word & { known: boolean };

type Listener = (e: { type: string; terminal?: string; data?: any } | { type: "reset" }) => void;

/** dmalis/shepherdr#292: a terminal's title is all an agent's spinner moves (some 20 events a second across a fleet,
 *  every linked machine's too): nothing Shepherdr builds reads it, so a title alone is no news for the task list, the
 *  task tick or the secrets scan. Every other change of a terminal is, but its word: that follows a change already told. */
export const newsOf = (e: { type: string; terminal?: string }) => !!(e as any).terminal && e.type !== "title" && e.type !== "agent";

export class Hub {
  private client: CoreClient | null = null;
  private waiting: Promise<CoreClient> | null = null;
  private sweeping: ReturnType<typeof setInterval> | null = null;
  private listeners = new Set<Listener>();
  terminals = new Map<string, CoreTerminal>();
  up = false;
  clock = () => Date.now();
  // when the stream last said anything (an event, a heartbeat, a snapshot); whether its loss was told
  private heard = Date.now();
  private lost = false;
  // each terminal's word as last told to the listeners
  private told = new Map<string, string>();
  /** A terminal's open screen, for a prompt its program doesn't report (layer 6c): set by the service to its screen
   *  watch's open card (service/watch.ts), which calls retell() when one opens or closes. */
  screenOf: (address: string) => Screen = () => null;

  // Every record as it really is (core/send.js atRest): a Claude Code whose turn ended but whose background shell still
  // runs says "working" ("1 shell still running"); here it is at rest, so no chat, task list, count, glance or alert
  // takes it for a turn.
  private all(list: CoreTerminal[]) { return new Map(list.map((t) => [t.address, restRecord(t) as CoreTerminal])); }
  private put(t: string, v: CoreTerminal) { this.terminals.set(t, restRecord(v) as CoreTerminal); }

  constructor(private binary = process.env.SHEPHERDR_HC || "hc") {}

  on(fn: Listener) { this.listeners.add(fn); return () => this.listeners.delete(fn); }

  /** Whether the stream is live: something heard from it within HEARTBEAT_LOST_MS. */
  known() { return this.clock() - this.heard < HEARTBEAT_LOST_MS; }

  /** The word of the agent in a terminal (agent-state.ts) from the subscription's record of it; while the stream is
   *  lost, the last word marked not known, never as if it were live (promise 1). */
  word(address: string): HubWord {
    const k = this.terminals.get(address) ?? null;
    const w = agentState(k, k ? this.screenOf(address) : null);
    return this.known() ? { ...w, known: true } : { ...w, known: false, cause: `not known since ${new Date(this.heard).toISOString()}` };
  }

  /** Every 15 s: a stream that went silent is told, once, as every word not known. */
  sweep() {
    if (this.known() || this.lost) return;
    this.lost = true;
    this.tell(this.told.keys());
  }

  // tells the listeners each of these terminals' word that changed: {type: "agent", terminal, data: HubWord}
  private tell(addresses: Iterable<string>) {
    for (const a of [...addresses]) {
      const w = this.word(a), key = JSON.stringify([w.state, w.asks, w.cause, w.known]);
      if (this.told.get(a) === key) continue;
      if (this.terminals.has(a)) this.told.set(a, key); else this.told.delete(a);
      this.emit({ type: "agent", terminal: a, data: w });
    }
  }

  /** Tells the listeners each word that changed since it was last told (all terminals', or these): for what changes a
   *  word outside the stream, a screen card that opened or closed. */
  retell(addresses?: Iterable<string>) {
    this.tell(addresses ?? new Set([...this.told.keys(), ...this.terminals.keys()]));
  }

  // the stream said something: it is live (told so if it was lost). list: a snapshot it brought (a missed event's, or
  // the subscription's first), applied before any word is told, so a lost stream's stale word is never told as known
  private hear(list?: CoreTerminal[]) {
    this.heard = this.clock();
    const was = this.lost;
    this.lost = false;
    if (list) this.snapshot(list);
    else if (was) this.tell(this.told.keys());
  }

  // a whole list from herdr-core (a snapshot): every word that changed, those gone from it too
  private snapshot(list: CoreTerminal[]) {
    this.terminals = this.all(list);
    this.retell();
  }

  private emit(e: Parameters<Listener>[0]) { for (const fn of this.listeners) try { fn(e); } catch (err) { log.error("a listener failed", { cause: err, trace: (err as Error)?.stack }); } }

  /** The connected client, connecting (and subscribing) first when needed. */
  core(): Promise<CoreClient> {
    if (this.client) return Promise.resolve(this.client);
    if (!this.waiting) this.waiting = this.connect().finally(() => { this.waiting = null; });
    return this.waiting;
  }

  async call<T = any>(method: string, params: Record<string, unknown> = {}, timeout?: number): Promise<T> {
    return (await this.core()).call<T>(method, params, timeout);
  }

  /** The person's words into a terminal, as hc send pastes them, but with no caller: hc send names its parent process
   *  as the sender, and another machine's core wraps a message from one in <hc from="<core>/ppid:…"> ("Another agent").
   *  Sent with none, it lands as plain input from the person, here and on any machine. -> hc send's own result shape:
   *  code 0, else its error ({ error: { kind, message } }) on stderr, for core/send.js's refusal(). */
  async send(terminal: string, text: string, force = false, gated = false): Promise<{ code: number; stdout: string; stderr: string }> {
    const fail = (kind: string | null, message: string) => ({ code: 1, stdout: "", stderr: JSON.stringify({ error: { kind, message } }) });
    if (!this.client) return fail("unavailable", "herdr-core isn't answering here.");
    // SHEP-324: never into a terminal whose agent isn't in front (a plain shell would run the words), checked last thing
    const { front: f, record } = await this.look(terminal);
    if (f && f !== "agent") return fail("no_agent", NOT_TYPED[f]);
    // layer 9d, gated (a page's send and the held line): the send gate asked again on herdr-core's own record, read
    // just now, so a start or a prompt that began after the word was read is never typed into (switch safe-delivery)
    const held = gated ? lastLook(record) : null;
    if (held) return fail("blocked", held.why);
    // never-stalls 4a: never into an agent's own menu open on its screen (Codex's rate-limit switch): the send's Enter
    // would answer it, and only the person does. Read afresh, last thing, so a send before its card shows can't either;
    // refused as its own dialog ("blocked"), so a page's message waits for the answer as it does for a question.
    // (task "Messages held while a dialog is open": so is any dialog of its own, "Teach auto mode…?", for every caller)
    const open = await this.onMenu(terminal);
    if (open) return fail("blocked", open === "dialog" ? DIALOG_FIRST : MENU_OPEN);
    // it waits for a person to pause typing there (~3 s), so longer than a plain call
    try { return { code: 0, stdout: JSON.stringify(await this.call("terminal.send", { terminal, text, ...(force ? { force } : {}) }, 120_000)), stderr: "" }; }
    catch (e: any) { return fail(e?.kind ?? null, e?.message ?? String(e)); }
  }

  /** never-stalls 4a: whether its screen shows its agent's own menu open now (core/screens.js agentMenuOf), or another
   *  dialog of its own (dialogOpen); false when it can't be read (as before). Only reads. */
  async onMenu(terminal: string): Promise<"menu" | "dialog" | false> {
    // with history above the screen: a short pane's menu heading may have scrolled off its visible rows (layer 6c)
    const r = await this.call<{ text?: string }>("terminal.read", { terminal, lines: MENU_HISTORY }, 5000).catch(() => null);
    return !r?.text ? false : agentMenuOf(r.text) ? "menu" : dialogOpen(r.text) ? "dialog" : false;
  }

  /** What is in front of a terminal now (core/send.js inFront()), asked of herdr-core afresh: the live list's
   *  foreground can lag; null when it can't be told. */
  async front(terminal: string): Promise<"agent" | "shell" | "other" | "gone" | null> {
    return (await this.look(terminal)).front;
  }

  /** front(), with the record herdr-core gave just now (null when it couldn't be read: the subscription's is no fresh
   *  read). */
  async look(terminal: string): Promise<{ front: "agent" | "shell" | "other" | "gone" | null; record: any | null }> {
    let k: any = this.terminals.get(terminal), fresh: any = null;
    try {
      const d: any = await this.call("terminal.get", { terminal }, 8000);
      const got = d?.terminal ?? d;
      if (got && typeof got === "object") fresh = k = restRecord({ ...(k ?? {}), ...got });
    } catch (e: any) {
      if (e?.kind === "not_found" || e?.kind === "finished") return { front: "gone", record: null };
    }
    // no record to tell by: terminal.send's own answer decides, as before
    return { front: k && typeof k === "object" && "state" in k ? (inFront(k) as any) : null, record: fresh };
  }

  private async connect(): Promise<CoreClient> {
    let delay = 500;
    for (;;) {
      try {
        // a channel's service connects only to its own core (docs/specs/channels.md "Its own core, and only its own")
        const wrong = CHANNEL.root ? coreProblem(CHANNEL.root, SESSION, process.env, HOME) : undefined;
        if (wrong) throw new Error(`${wrong}: not connecting`);
        const c = await CoreClient.endpoint({ binary: this.binary, ...(SESSION ? { session: SESSION } : {}) });
        const snap = await c.subscribe((n) => this.event(n));
        this.hear(snap.terminals);
        if (!this.sweeping) this.sweeping = setInterval(() => this.sweep(), 15_000);
        c.onDisconnect(() => { if (this.client === c) { this.client = null; this.up = false; this.emit({ type: "reset" }); void this.core(); } });
        this.client = c;
        this.up = true;
        this.emit({ type: "reset" });
        return c;
      } catch (err) {
        log.error("herdr-core failed", { cause: err });
        await Bun.sleep(delay);
        delay = Math.min(delay * 2, 5000);
      }
    }
  }

  // As 2.1's session.ts: one combined sequence, and a missed notification carries the whole list again.
  private event(n: CoreNotification) {
    const p = n.params;
    if (n.method === "missed") {
      this.hear(Array.isArray(p.terminals) ? p.terminals : undefined);
      this.emit({ type: "reset" });
      return;
    }
    if (n.method !== "event" || !p.type) { this.hear(); return; }
    const t = p.terminal, raw: any = p.data ?? {};
    const data: any = raw.status && typeof raw.status === "object" ? { ...raw, status: atRest(raw.status) } : raw;
    const old = t ? this.terminals.get(t) : undefined;
    if (t) switch (p.type) {
      case "created": case "restarted": this.put(t, data); break;
      case "removed": this.terminals.delete(t); break;
      case "labels":
        if (data.record) this.put(t, data.record);
        else if (old) this.put(t, { ...old, labels: data.labels });
        break;
      case "finished": if (old) this.put(t, { ...old, ...data, state: "finished" }); break;
      case "lost": if (old) this.put(t, { ...old, ...data, pid: null }); break;
      case "turn": if (old) this.put(t, { ...old, turn: data.turn }); break;
      case "status": case "size": case "title": case "keep": if (old) this.put(t, { ...old, ...data }); break;
      // the program in front changed (a relaunched agent, a shell's command): its log is found by this pid (SHEP-87)
      case "foreground": if (old) this.put(t, { ...old, foreground: p.data ?? null }); break;
    }
    // heard after its change is applied: a stream back from silence tells this terminal's new word, never its old one
    this.hear();
    this.emit({ type: p.type, terminal: t, data });
    if (t && p.type !== "title") this.tell([t]);
  }
}
