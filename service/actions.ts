// What a web page may do, each through the shared core, hc and shepherdr-task: send the
// person's words to an agent, stop it, mark an Assistant read, accept a Ready task, read a task's evidence.
// Anything else is refused. Inputs are checked here; commands run with argument lists, never a shell line.
import type { Hub } from "./hub.ts";
import { join } from "node:path";
import { DATA, HOME, WORK_HOME, appHome, writable, CHANNEL, ownCommand } from "./paths.ts";
import { assistantRefused } from "./channel.ts";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { save } from "./saves.ts";
import { homedir } from "node:os";
import { sendBody, messageBody, feedbackLine, refusal, stillStarting, reactionLine, mentionedIn, taskTag, inFront, NOT_TYPED } from "../core/send.js";
import { askingWords, WAITS_ANSWER } from "../core/asking.js";
import { kindOf } from "../core/chat-reader.js";
import { settle } from "../core/pending.js";
import * as SCREENS_ from "../core/screens.js";
const SCREENS = SCREENS_ as any;
import * as AGa from "../core/agents.js";
import { steps as answerSteps } from "../core/asks.js";
const { CHOICE_KEY, choiceOf, withChoice, speedOf, compactOf } = AGa as any;
import * as SP from "../core/spaces.js";
import { iconValue } from "../core/space-icon.js";
import { withGroupSlots } from "../core/group-slots.js";
const { READ, assistantOf, withMove, withSection, withoutSection, withSectionName, withIcon, withMachineLook, withOrder, withMachineOrder, DELETED, deletedSection, withRestoredSection } = SP as any;
import { type Compat } from "./compat.ts";
import { failedFor, noteFailed, noteWent, once, release, wentIn } from "./send-once.ts";
import { execTemplate, ownId, withoutSpace } from "./spaces.ts";
import * as MA from "../core/machine-add.js";
import { exec } from "./model.ts";
import { FIND } from "../core/chat-log.js";
import { spawn } from "./spawn.ts";
import { midTurn } from "./agent-state.ts";
import { gate, safeDelivery } from "./send-gate.ts";
import { rowTerminals } from "./alert-rows.ts";
import { askRecap } from "./recap.ts";
import { answerAsk } from "./person-asks.ts"; // dmalis/shepherdr#756
import { tipCopied } from "./trust-tip.ts";
import { causeOf, HeldCause, MAY_HAVE_GONE, maybeGoneOf, notSentOf, replayOf, sends } from "./sends.ts";
import { visionPairArgs } from "../web/shared/vision-changes.ts";
import { cardArgs } from "../web/shared/landing.ts";  // dmalis/shepherdr#882
import { feedback } from "./feedback.ts";
import { answerTooLong } from "./answer-size.ts";
import { work } from "./restart-when-free.ts";
import { ASKS, boxWatch, GONE_WORDS } from "./box-watch.ts";

const attachDir = () => join(appHome(), "data", "chat-attach");
/** files in one message at most (the page says so before it sends: web/plugins/chat/client.tsx) */
export const MAX_FILES = 50;
const ADDR = /^([\w.-]+\/)?t[0-9a-z]+$/;
const REF = /^[A-Z][A-Z0-9]*-\d+$/;
const MACHINE = /^[\w.-]+$/;
const liveSends = new Map<string, number>();

/** A regular app send must never type into a picker another page opened to answer a card. */
async function sendFromChat(...args: Parameters<typeof sendBody>) {
  const a = args[1];
  liveSends.set(a, (liveSends.get(a) ?? 0) + 1);
  try { return await sendBody(...args); }
  finally {
    const left = (liveSends.get(a) ?? 1) - 1;
    if (left) liveSends.set(a, left);
    else liveSends.delete(a);
  }
}

/** dmalis/shepherdr#59: an agent's open question shows as a card in its chat (a hook ask: service/asks.ts), so the
 *  person answers it there, not in its terminal. */
export const carded = (compat: Compat, addr: string) => (compat.asks?.of(addr).length ?? 0) > 0;
/** its agent waits on its own question: a card in its chat, or blocked on one only its terminal shows (a permission,
 *  a menu). A message sent now waits for the answer (dmalis/shepherdr#59). */
export const asking = (hub: Hub, compat: Compat, addr: string) => carded(compat, addr) || (hub.terminals.get(addr) as any)?.status?.state === "blocked" ||
  onOwnMenu(compat, addr) || heldAtStart(hub, compat, addr);
/** dmalis/shepherdr#560: its task's startup wait names it and it has reported no status yet: its CLI's start screen
 *  (a trust or imports Yes/No) or its shell's prompt holds it, and a message typed now would answer that (hc send's
 *  Enter picks the highlighted choice), so it waits until the person answers there and the agent begins. */
export const heldAtStart = (hub: Hub, compat: Compat, addr: string) =>
  !!(compat as any).startupWaitOn?.(addr) && !(hub.terminals.get(addr) as any)?.status?.state;
/** never-stalls 4a: its agent waits on its own menu (Codex's rate-limit switch), its open card says: a message typed
 *  now would answer it (hc send's Enter), so it waits for the person's answer in the terminal */
export const onOwnMenu = (compat: Compat, addr: string) => {
  const c = (compat as any).watch?.openCard?.(addr);
  return !!(c && SCREENS.agentMenuOf(c));
};

/** core/send.js's io for typing into one agent's terminal from the app (cid: the message going, see BoxWatch.holds);
 *  layer 9c: the send gate (switch safe-delivery) asked again at the moment of typing, as its question is */
const typeIo = (hub: Hub, compat: Compat, a: string, cid?: string) =>
  ({ hc: asPerson(hub), sleep: (ms: number) => Bun.sleep(ms), status: () => (hub.terminals.get(a) as any)?.status?.state ?? null, card: () => carded(compat, a), asking: () => asking(hub, compat, a) || !!gate(hub, a), boxed: boxedIn(a, cid) });
/** #965: the screen right before a send types (in its turn) holds another message of the developer's: nothing is typed */
const boxedIn = (a: string, cid?: string) => (screen: string) => boxWatch.holds(a, screen, cid);
/** what a page's message types: its reply-to and task lines, its words, then its files' paths (as they are on its
 *  agent's machine) */
const bodyOf = (b: any, text: string, files: string[]) =>
  [messageBody({ text, quote: typeof b.quote === "string" ? b.quote.slice(0, 2000) : null, tags: typeof b.tags === "string" ? b.tags : "", task: typeof b.quoteTask === "string" ? b.quoteTask : null, feedback: b.feedback ?? null }), ...files].filter(Boolean).join("\n\n");
/** One page's message to its agent, its files' paths after its words. -> { ok, at } once it is in the agent's terminal
 *  (Claude Code's box clear: core/send.js settleBox), or { waiting } held for the agent's turn or for the answer to
 *  its question; else it throws. */
async function sendNow(hub: Hub, b: any, compat: Compat, again = false) {
  const a = addr(b.addr);
  const text = str(b.text ?? "").trim();
  if (!text && !(Array.isArray(b.attachments) && b.attachments.length)) throw new Error("nothing to send");
  const t = hub.terminals.get(a);
  if (!t || t.state !== "live") throw new Error("That agent isn't running.");
  // dmalis/shepherdr#59: asking, checked again right before it goes (it may have waited behind another send): its agent
  // asks something, so nothing is typed; card: a card in its chat shows the question
  const asks = () => asking(hub, compat, a);
  // files sent with it: their paths after the words (copied first to another machine)
  const sent: string[] = Array.isArray(b.attachments) ? b.attachments : [];
  // never some of them quietly
  if (sent.length > MAX_FILES) throw new Error(`At most ${MAX_FILES} files in one message.`);
  for (const p of sent) if (typeof p !== "string" || !p.startsWith(attachDir() + "/") || p.includes("/../")) throw new Error("That file isn't one sent from here.");
  // all at once
  const files = await Promise.all(sent.map(async (p) => {
    if (!a.includes("/")) return p;
    const put = await hc(["put", a, p, "--json"]);
    let landed: string | null = null;
    try { landed = JSON.parse(put.stdout || "{}").path ?? null; } catch {}
    if (put.code !== 0 || !landed) throw new Error("A file didn't reach that machine.");
    return landed;
  }));
  const body = bodyOf(b, text, files);
  // held on purpose (Ctrl+Enter, a long press): it goes once the agent stops working
  const cid = typeof b.cid === "string" ? b.cid.slice(0, 80) : undefined;
  // layer 12c (switch Conversations and marks): recorded in Delivery's store before it is held or typed; a refusal is
  // the send's, and nothing goes (service/sends.ts)
  // (its record keeps the message as sent from here, this machine's file paths: the same message whichever machine
  // its agent is on, so an ended Assistant's record made before its restart is this one, sendToEnded)
  const kept = await sends.record(b.chat, cid, bodyOf(b, text, sent));
  // 12d: one that went in is never typed again under its id (a Retry of one stuck in its box presses its Enter only),
  // nor one that may have gone in (sends.ts replayOf)
  const replay = replayOf(kept, again);
  if (replay) return replay;
  // once it goes: the chat knows it again by its words (its id and files), so the page sees it went in
  const note = () => { if (cid) compat.noteSend?.(a, { cid, text, files: sent, at: Date.now() }); };
  // starting: hc said its agent is still starting (dmalis/shepherdr#921): held the same way, tried again by the held
  // line until the start settles
  // gated: the send gate held it (layer 9c): one sent after it to that agent goes behind it
  // (again: a Retry of one stuck in Claude Code's box keeps it, so the held line presses only its Enter, never a second
  // paste; a gated one is kept on disk, as one waiting for an answer is, and restored by a restart)
  const forTurn = (starting = false, gated = false) => {
    void sends.move(cid, "held", { cause: starting ? HeldCause.STARTING : gated ? causeOf(gate(hub, a)) : boxWatch.blocks(a) ? HeldCause.DEVELOPER_TYPING : HeldCause.WORKING });
    // 12d (#598): with its record in the store, a turn hold is kept on disk as well, so a restart never leaves it held
    const turn = !!kept && !starting && !gated;
    const row: Held = { addr: a, kind: kindOf(t) ?? "", body, hub, cid, note, asks, card: () => carded(compat, a), at: Date.now(), ...(starting ? { starting } : {}), ...(gated || turn || (starting && safeDelivery()) ? { text, files: sent } : {}), ...(gated ? { gated } : {}), ...(turn ? { turn } : {}), ...(again ? { again: true } : {}) };
    held.push(row);
    // (layer 9d, safe-delivery on: one held for its start by herdr-core's refusal is kept on disk too, and only one
    // kept is acknowledged as waiting)
    if (gated || turn || (starting && safeDelivery())) keptOrRefused(row);
    watchHeld(row, text);
    drain();
    return { ok: true, waiting: true, waitsFor: "turn" };
  };
  if (b.hold && midTurn(hub.terminals.get(a))) return forTurn();
  // #965: an earlier message of the developer's sits unsent in its box: this one waits behind it (typed now, it would
  // be glued onto those words), and goes by itself once they are sent, discarded or cleared
  if (boxWatch.blocks(a)) return forTurn();
  // dmalis/shepherdr#59: its agent asks something (a card in its chat, or its own menu): nothing is typed and no key
  // closes it, so the message waits until it is answered and then goes by itself, never refused. One sent after
  // another that waits so goes after it, never before
  // dialog: its screen showed a dialog of its own right before it was typed (core/send.js sendTyped): not delivered, since then
  const afterAnswer = (dialog?: number, why?: string) => {
    void sends.move(cid, "held", { cause: HeldCause.PROMPT_OPEN });
    const row: Held = { addr: a, kind: kindOf(t) ?? "", body, hub, cid, note, asks, card: () => carded(compat, a), answer: true, text, files: sent, at: Date.now(), ...(why ? { why } : {}), ...(heldAtStart(hub, compat, a) || held.some((h) => h.addr === a && h.atStart) ? { atStart: true } : {}), ...(dialog ? { dialog } : {}), ...(again ? { again: true } : {}) };
    held.push(row);
    keptOrRefused(row);
    watchHeld(row, text);
    drain();
    return { ok: true, waiting: true, waitsFor: WAITS_ANSWER, ...(dialog ? { dialogSince: dialog } : {}) };
  };
  // #833 (Feedback 35ab48e91f): one held behind another that waits on its agent's own dialog says that dialog and since
  // when it was seen, though no screen is read for it
  if (asks() || held.some((h) => h.addr === a && h.answer) || inFlight.has(a)) return afterAnswer(held.find((h) => h.addr === a && h.dialog)?.dialog);
  // one waits for its agent's start: this one goes behind it, never ahead; so does its first message, held here until
  // its agent is past its start screen (firstWhenIdle: its template's words go first)
  if (held.some((h) => h.addr === a && h.starting) || startingIn.has(a) || firstHeld(a)) return forTurn(true);
  // layer 9c, the send gate (switch safe-delivery): its agent's word says starting, asking or not known now, so nothing
  // is typed: held, and the held line types it once the word says it may be; one sent meanwhile goes behind it
  if (gate(hub, a) || held.some((h) => h.addr === a && h.gated)) return forTurn(false, true);
  // when it began to go in, by this clock: the page knows it again in the chat by it (web/src/outbox.ts sameAs)
  const at = Date.now();
  // what it was, so the chat knows it again while it waits in the CLI's queue
  if (cid) compat.noteSend?.(a, { cid, text, files: sent, at });
  // its log's receipt from before it goes: only a newer message of these words is this one (box-watch.ts priorIn)
  const prior = boxWatch.priorOf(a, text);
  const r: any = await sendFromChat(typeIo(hub, compat, a, cid), a, kindOf(t) ?? "", body, again);
  // #965: the developer's earlier words showed in its box right before it was typed: nothing typed, it waits behind them
  if (r.code !== 0 && r.boxed) return forTurn();
  // it began to ask meanwhile (hc saw its question before its status said so): it waits for the answer too
  if (r.code !== 0 && r.asking) return afterAnswer(r.dialog ? Date.now() : undefined, whyBack(r));
  // its agent is still starting: nothing was typed, so it waits its turn as a busy one's does
  if (stillStarting(r)) return forTurn(true);
  // (stuck: it stayed in Claude Code's box; sent again with this id it gets only its Enter: send-once.ts)
  // (watched too: still in its box, it is found there as any left words are)
  if (r.code === 0 || r.stuck) watchBox(a, kindOf(t) ?? "", cid, body, text, at, prior);
  // (a try, not a delivery: taken only on box-watch's receipt; one that stayed in its box was tried too)
  void sends.move(cid, r.code === 0 || r.stuck ? "typed" : "failed", { why: refusal(r).message });
  if (r.code !== 0) throw Object.assign(new Error(refusal(r).message), { stuck: !!r.stuck });
  return { ok: true, at };
}

/** Retry on one that went in but didn't show up in the chat (b.was: its first id; SHEP-312): when the agent's log has
 *  it after all (it came back late, or without its id), it is not sent twice: its answer is the first's, and the chat
 *  gives the log's message the new id. -> that answer, or null: send it. */
export function arrived(b: any, compat: Compat): { ok: true; at: number; already: true } | null {
  const at = wentIn(String(b.was).slice(0, 80));
  if (at === null) return null;
  const a = addr(b.addr), text = said(str(b.text ?? ""));
  const items: any[] = compat.reader?.(a)?.conv?.items ?? [];
  const sent: string[] = Array.isArray(b.attachments) ? b.attachments : [];
  const x = items.find((x) => x.kind === "user" && !x.from && (x.at ?? 0) >= at - 60_000 && said(String(x.text ?? "").split("\n").filter((l) => !(/^[/~]\S+$/.test(l.trim()) && sent.some((p) => p.split("/").pop() === l.trim().split("/").pop()))).join("\n")) === text);
  if (!x) return null;
  // the first's id never takes it again: the new one does
  compat.sends?.set(a, (compat.sends.get(a) ?? []).filter((s: any) => s.cid !== b.was));
  compat.noteSend?.(a, { cid: String(b.cid).slice(0, 80), text: str(b.text ?? "").trim(), files: sent, at: x.at ?? at });
  return { ok: true, at: x.at ?? at, already: true };
}
const said = (v: string) => v.replace(/\s+/g, " ").trim();

// Messages held until their agent is free, sent in order, each once.
// asks: its agent asks something now (dmalis/shepherdr#59): none goes then, Send now or not, as it would be typed into
// its question. answer: one sent while it asked: it waits only while that is so, then goes at once (a working agent
// takes it mid-turn, as any message; an answer that ended its turn gets it as the next message)
// turn (12d, switch Conversations and marks): held for its agent's turn with its record in the store, kept on disk too
// why: what turned it back at its last try (a refusal's words), shown once it is held past its limit (promise 1)
type Held = { addr: string; kind: string; body: string; hub: Hub; cid?: string; prior?: string; logged?: boolean; now?: boolean; note?: () => void; asks: () => boolean; card: () => boolean; answer?: boolean; text?: string; files?: string[]; at?: number; atStart?: boolean; dialog?: number; again?: boolean; starting?: boolean; gated?: boolean; turn?: boolean; why?: string };
const held: Held[] = [];
/** agents whose question went at the last look: what waited for its answer may go now (dmalis/shepherdr#59) */
const cleared = new Set<string>();

// dmalis/shepherdr#59: ones waiting for an answer are kept on disk (a day at most), so a service restart sends them
// still once the card is answered, page open or not: the first action after the restart (an answer, any page) takes
// them up again
const HELD_FILE = () => join(process.env.SHEPHERDR_DATA || DATA, "held.json");
const KEEP_HELD = 24 * 60 * 60_000;
/** past this a held message reads stalled, since it was held, with why (service/stalls.ts's held; promise 1) */
export const HELD_LIMIT_MS = 5 * 60_000;
/** what a message held past its limit says when nothing names what holds it */
export const CAUSE_UNKNOWN = "cause unknown";
export { MAY_HAVE_GONE };
// layer 9d (#921, "A restart mid-send replays"), safe-delivery on: a held message leaving the line is kept on disk as
// going in (`going`) before it is typed, until its answer is noted; a restart that finds one never types it again, and
// keeps it as may-have-gone-in (`unsure`), refused under its id
// (kept whatever the switch says once there: a switch turned off before a restart never makes one typed again)
const going = new Map<string, Held & { going: number }>();
const unsure = new Map<string, Held & { going: number }>();
// layer 9d (safe-delivery on): one the held line refused for good (its agent ended): failed, and so after a restart too
// (send-once.ts keeps failures in memory only), never unknown; a day at most
const refusedRows = new Map<string, Held & { failed: string }>();
const onDisk = ({ addr, kind, body, cid, prior, logged, text, files, at, atStart, dialog, again, gated, starting, turn, going: g, failed }: Held & { going?: number; failed?: string }) => ({ addr, kind, body, cid, ...(prior ? { prior } : {}), ...(logged ? { logged } : {}), text, files, at, ...(atStart ? { atStart } : {}), ...(dialog ? { dialog } : {}), ...(again ? { again } : {}), ...(gated ? { gated } : {}), ...(starting ? { starting } : {}), ...(turn ? { turn } : {}), ...(g ? { going: g } : {}), ...(failed ? { failed } : {}) });
function saveHeld() {
  const on = safeDelivery();
  for (const [cid, r] of refusedRows) if (Date.now() - (r.at ?? 0) > KEEP_HELD) refusedRows.delete(cid);
  const list = held.filter((h) => (h.answer || h.gated || h.turn || (on && h.starting)) && h.cid).map(onDisk);
  list.push(...[...going.values(), ...unsure.values(), ...refusedRows.values()].map(onDisk));
  return save("held", "Held messages", HELD_FILE(), JSON.stringify(list), 0o600); // dmalis/shepherdr#599
}
/** layer 9d: what a hold that couldn't be kept on disk says (safe-delivery on): never acknowledged as waiting */
export const NOT_KEPT = "Not saved: Shepherdr couldn't keep it to wait for its agent. Send it again in a moment.";
/** A new hold, saved; with safe-delivery on, one whose save failed is taken back and refused (a restart would lose it). */
function keptOrRefused(row: Held) {
  // (12d: a turn hold kept for its record is refused the same way: its record says failed, never held for ever)
  if (saveHeld() !== "not saved" || !(safeDelivery() || row.turn)) return;
  const i = held.indexOf(row);
  if (i >= 0) held.splice(i, 1);
  if (row.cid) noteFailed(row.addr, row.cid, NOT_KEPT);
  void sends.move(row.cid, "failed", { why: NOT_KEPT, at: row.addr });
  throw new Error(NOT_KEPT);
}
/** herdr-core's list has been read (the subscription's first snapshot): before it, no terminal is known not to run */
const listed = (hub: Hub) => hub.up || hub.terminals.size > 0;
let restored = false;
function restoreHeld(hub: Hub, compat: Compat) {
  if (restored) return;
  restored = true;
  const on = safeDelivery();
  try {
    if (!existsSync(HELD_FILE())) return;
    for (const h of JSON.parse(readFileSync(HELD_FILE(), "utf8")) as (Held & { going?: number })[]) {
      // layer 9d (on): a hold of any age comes back (stalled, since it was held); off: a day at most, as before
      // (12d: a turn hold kept for its record comes back at any age too, stalled while it waits)
      if (!h.cid || held.some((x) => x.cid === h.cid) || (!on && !h.turn && Date.now() - (h.at ?? 0) > KEEP_HELD)) continue;
      // layer 9d: one that was going in when the service stopped may have gone: never typed again (switch or not)
      // (12d: its record says so too, unknown: never delivered nor not delivered, as nobody knows)
      // (12e: and still taken once its agent's log shows it: its log alone is watched, from when it was going in and
      // past its log position read then; one whose log couldn't be read then stays unknown, as no message there can be
      // told apart from an earlier one of the same words)
      if (h.going) {
        unsure.set(h.cid, { ...h, hub, going: h.going } as any);
        void sends.move(h.cid, "unknown", { why: MAY_HAVE_GONE, at: h.addr });
        if (sends.recording() && h.logged && (h.kind === "claude" || h.kind === "codex")) boxWatch.watch(h.addr, h.kind, { cid: h.cid, body: h.body, text: h.text ?? h.body, at: h.going, prior: h.prior, logOnly: true });
        continue;
      }
      // layer 9d: one refused for good stays failed
      const failed = (h as any).failed;
      if (failed) { refusedRows.set(h.cid, { ...h, hub, failed } as any); noteFailed(h.addr, h.cid, failed); continue; }
      const { addr: a, cid, text = "", files = [] } = h;
      delete h.going;
      // a gated one (layer 9c) waits for its agent's word again, not for an answer; so does one held for its start, and
      // one held for its agent's turn (12d)
      const row: Held = { ...h, hub, answer: !h.gated && !h.starting && !h.turn, asks: () => asking(hub, compat, a), card: () => carded(compat, a), note: () => compat.noteSend?.(a, { cid, text, files, at: Date.now() }) };
      held.push(row);
      // (task "Delivered once the agent acts": its receipt watched again, as when it was held)
      watchHeld(row, text || h.body, { at: h.at, prior: h.prior });
    }
  } catch {}
  if (held.length) drain();
}
/** Layer 9d (#921, "No resume without a page"): the service's start takes up what the held line kept on disk once
 *  herdr-core's list is read (never failed as "not running" before), with no page open and no action. Whatever
 *  safe-delivery says (task "Held first message after a dialog": off, only the first action after a restart took them
 *  up, so one held for a space nobody touched again stayed held); off, a day at most still comes back, as before. */
export function resumeHeld(hub: Hub, compat: Compat, every = 1000) {
  const go = () => {
    if (!hub.up && !hub.terminals.size) return false;
    restoreHeld(hub, compat);
    return true;
  };
  if (go()) return;
  const timer = setInterval(() => { if (go()) clearInterval(timer); }, every);
}
/** tests: a service restart (what waits is read from disk again); wipe: and nothing on disk either */
export function forgetHeld(wipe = false) {
  held.length = 0;
  boxWatch.forget(wipe);
  cleared.clear();
  onItsWay.clear();
  going.clear();
  unsure.clear();
  refusedRows.clear();
  // a restart: the line's timer and a send it was inside are gone with the old process
  if (draining) { clearInterval(draining); draining = null; }
  busy = false;
  restored = false;
  if (wipe) saveHeld();
}
/** a page asking about its send by its id (dmalis/shepherdr#59): waiting here, on its way in now (sending), went in,
 *  failed, or unknown (a restart that lost it). Never sends anything itself, so no Enter goes for a stuck one. */
export function sendState(cid: string) {
  // a new Assistant's first message, held until it is idle: past its limit, stalled since it was held
  const f = firstOf(cid);
  if (f) return { ok: true, state: "waiting", waitsFor: "start", ...(Date.now() - f.at >= FIRST_LIMIT_MS ? { stalledSince: f.at } : {}) };
  // layer 9d: the service stopped while typing it: it may have gone in (never typed again under its id)
  if (unsure.has(cid)) return { ok: true, state: "failed", error: MAY_HAVE_GONE };
  const h = held.find((x) => x.cid === cid);
  // why: what the send gate holds it for now (layer 9c, switch safe-delivery), in words
  const g = h && gate(h.hub, h.addr);
  // past its limit, stalled since it was held, still waiting (never dropped), and why: the gate's word, what turned it
  // back at its last try, its first message still held, or "cause unknown" (task "Held first message after a dialog":
  // one held for an answer said nothing past its limit, so a hold nobody would end looked like a card to answer)
  const over = !!(h && h.at && Date.now() - h.at >= HELD_LIMIT_MS);
  const why = g?.why ?? (h && firstHeld(h.addr) ? FIRST_AHEAD : h?.why) ?? (over ? CAUSE_UNKNOWN : undefined);
  if (h) return { ok: true, state: "waiting", waitsFor: h.answer ? WAITS_ANSWER : "turn", ...(h.dialog ? { dialogSince: h.dialog } : {}), ...(why ? { why } : {}), ...(over ? { stalledSince: h.at } : {}) };
  // dmalis/shepherdr#671: out of the held line, not yet noted as went in: it is going in now
  if (onItsWay.has(cid)) return { ok: true, state: "sending" };
  const went = wentIn(cid);
  if (went !== null) return { ok: true, state: "went", at: went };
  const failed = failedFor(cid);
  if (failed) return { ok: true, state: "failed", error: failed };
  return { ok: true, state: "unknown" };
}
/** what turned a held message back at its try, in words (core/send.js sendBody's cause), if anything said */
const whyBack = (r: any): string | undefined => (typeof r?.cause === "string" && r.cause ? r.cause : undefined);
/** agents a held message is going to right now: a new send waits behind it (dmalis/shepherdr#59) */
const inFlight = new Set<string>();
/** agents a message held for their start is going to right now (dmalis/shepherdr#921): a new send waits behind it */
const startingIn = new Set<string>();
/** the ids of held messages going in right now (dmalis/shepherdr#671): asked about meanwhile, they say so */
const onItsWay = new Set<string>();
let draining: ReturnType<typeof setInterval> | null = null, busy = false;
function drain() {
  draining ??= setInterval(async () => {
    // one pass at a time: a slow send never overlaps the next tick
    if (busy) return;
    busy = true;
    // agents whose first waiting message can't go yet this pass: the rest of theirs wait behind it, in order
    const behind = new Set<string>();
    try {
      for (const m of [...held]) {
        const st = (m.hub.terminals.get(m.addr) as any)?.status?.state;
        const alive = m.hub.terminals.get(m.addr)?.state === "live";
        // layer 9d (safe-delivery on): before herdr-core's list is read, its agent isn't known not to run: it waits
        if (!alive && safeDelivery() && !listed(m.hub)) { behind.add(m.addr); continue; }
        if (alive && m.asks()) { cleared.delete(m.addr); behind.add(m.addr); continue; }
        // its agent's first message still held here (firstWhenIdle): that goes first, the rest of its agent's behind it
        if (alive && firstHeld(m.addr)) { behind.add(m.addr); continue; }
        // #560: held at its start (a prompt before it began): it goes only once that agent reports a status, never because
        // its task's wait was cleared (Mark as done, a news pass) while the prompt may still be open
        if (alive && m.atStart && !st) { behind.add(m.addr); continue; }
        // layer 9c, the send gate (switch safe-delivery): its word says starting, asking or not known now: not typed,
        // Send now or not, and the rest of its agent's wait behind it
        if (alive && gate(m.hub, m.addr)) { behind.add(m.addr); continue; }
        if (alive && behind.has(m.addr)) continue;
        // its question just went: one more look first, so the hook has read its answer before anything is typed
        if (alive && m.answer && !m.now && !cleared.has(m.addr)) { cleared.add(m.addr); behind.add(m.addr); continue; }
        if (alive && !m.answer && !m.now && midTurn(m.hub.terminals.get(m.addr))) continue;
        // #965: the developer's earlier words still in its box: this one waits until they are gone
        if (alive && boxWatch.blocks(m.addr)) { behind.add(m.addr); continue; }
        const i = held.indexOf(m);
        if (i < 0) continue;
        // the ones ahead of it as it leaves: put back, it goes after those of its agent and before any sent since, wherever
        // the line has moved meanwhile (another agent's taken back or gone in)
        const ahead = new Set(held.slice(0, i));
        held.splice(i, 1);
        // layer 9d (safe-delivery on): on disk as going in before it is typed (#921: a restart never types it again);
        // a mark that couldn't be saved keeps it in its place, untyped, for the next pass
        // (12d: also every hold the store keeps a record of, safe delivery or not: a restart never types it twice)
        // (12e: with its log position read now, so a restart that finds it unknown still knows its receipt)
        const pos = boxWatch.positionOf(m.addr, m.text ?? m.body), prior = pos?.prior;
        if (alive && m.cid && (safeDelivery() || sends.recording())) {
          going.set(m.cid, { ...m, going: Date.now(), ...(pos ? { logged: true } : {}), ...(prior ? { prior } : {}) });
          if (saveHeld() === "not saved") { going.delete(m.cid); held.splice(i, 0, m); behind.add(m.addr); continue; }
        }
        // one that can't go now is told to its page (Chat.failed: Not sent, with Retry), never dropped quietly
        if (alive) m.note?.();
        if (alive && m.answer) inFlight.add(m.addr);
        if (alive && m.starting) startingIn.add(m.addr);
        if (m.cid) onItsWay.add(m.cid);
        // task "Delivered once the agent acts": its agent's kind as it is now: one held while its agent was starting
        // (a trust screen first) was held with none known, and its receipt was then never watched
        m.kind = (alive ? kindOf(m.hub.terminals.get(m.addr)) : null) ?? m.kind;
        const at = Date.now();
        const r: any = alive
          ? await work(() => sendFromChat({ hc: asPerson(m.hub), sleep: (ms: number) => Bun.sleep(ms), status: () => (m.hub.terminals.get(m.addr) as any)?.status?.state ?? null, card: m.card, asking: () => m.asks() || !!gate(m.hub, m.addr), boxed: boxedIn(m.addr, m.cid) }, m.addr, m.kind, m.body, !!m.again)).catch((e: Error) => ({ code: 1, stderr: e.message })).finally(() => { if (m.answer) inFlight.delete(m.addr); if (m.starting) startingIn.delete(m.addr); })
          : { code: 1, stderr: "That agent isn't running." };
        // (what follows is noted before anything else runs: back in the held line, failed, or went in)
        if (m.cid) onItsWay.delete(m.cid);
        if (m.cid) going.delete(m.cid);
        // it asks again (a next question right after the answer): back in its place, waiting for that answer too
        // (or its own dialog is open: not delivered, since the first look that saw it)
        if (r.code !== 0 && r.asking) { void sends.move(m.cid, "held", { cause: HeldCause.PROMPT_OPEN, at: m.addr }); held.splice(Math.min(i, held.length), 0, { ...m, now: false, answer: m.answer || !!r.dialog, dialog: r.dialog ? m.dialog ?? Date.now() : undefined, why: whyBack(r) }); cleared.delete(m.addr); behind.add(m.addr); continue; }
        // its agent is still starting (dmalis/shepherdr#921), or the developer's earlier words showed in its box (#965):
        // nothing was typed, back in its place until that settles
        if (stillStarting(r) || (r.code !== 0 && r.boxed)) {
          void sends.move(m.cid, "held", { cause: r.boxed ? HeldCause.DEVELOPER_TYPING : HeldCause.STARTING, at: m.addr });
          const j = held.findIndex((h) => h.addr === m.addr && !ahead.has(h));
          held.splice(j < 0 ? held.length : j, 0, { ...m, ...(r.boxed ? {} : { starting: true }), why: whyBack(r) });
          behind.add(m.addr);
          continue;
        }
        if (r.code !== 0 && m.cid) noteFailed(m.addr, m.cid, refusal(r).message, !!r.stuck);
        // layer 9d (on): refused for good (nothing typed): failed after a restart too
        if (r.code !== 0 && m.cid && !r.stuck && safeDelivery()) refusedRows.set(m.cid, { ...m, at: Date.now(), failed: refusal(r).message });
        // it went: asked again with its id (a page that lost its answer, or checking on it), it says so, across a restart
        if (r.code === 0 && m.cid) noteWent(m.cid, at);
        if (r.code === 0 || r.stuck) watchBox(m.addr, m.kind, m.cid, m.body, m.text ?? m.body, at, prior);
        void sends.move(m.cid, r.code === 0 || r.stuck ? "typed" : "failed", { why: refusal(r).message, at: m.addr });
      }
    } finally {
      busy = false;
      saveHeld();
    }
    if (!held.length && draining) { clearInterval(draining); draining = null; }
  }, 1000);
}

// An Assistant's first message for a space whose machine is offline (the window's chat does the same): kept here and
// sent again, so the Assistant starts there once the machine is back. One per space, the latest words; a day at most.
const starts = new Map<string, { b: any; hub: Hub; compat: Compat; at: number }>();
let startTimer: ReturnType<typeof setInterval> | null = null;
function startWhenBack() {
  startTimer ??= setInterval(async () => {
    const up = new Set((await addedMachines()).filter((m: any) => m.state === "connected").map((m: any) => m.name));
    for (const [space, w] of [...starts]) {
      const machine = space.split("/")[0];
      if (Date.now() - w.at > 86_400_000) starts.delete(space);
      // (its first answer, waiting for the machine, was kept under its id: let go, so this start is the send's)
      else if (up.has(machine)) { starts.delete(space); if (typeof w.b.cid === "string") release(w.b.cid.slice(0, 80)); await work(() => act(w.hub, w.b, w.compat)).catch(() => null); }
    }
    if (!starts.size && startTimer) { clearInterval(startTimer); startTimer = null; }
  }, 15_000);
}

// An Assistant whose CLI showed a screen of its own (trust this folder) before hc could hand it its first message: the
// template's words and the task go once it is idle past that screen, as the window's chat does (mods/chat follow()).
// It took a turn already (hc got the message in after all, or the person typed in its terminal): nothing is sent. A turn
// alone doesn't say so: Codex counts one for coming up, before any message, so past its own screens ("Update
// available", "Hooks need review") its first message was dropped and it sat idle without its instructions (SHEP-263).
// A turn counts only once its session log is there (core/chat-log.js FIND: a conversation was written).
// It is kept until a send goes (layer 6c): one refused (its own menu open, the Auto mode screen: only the developer
// answers it) is tried again at the next look.
// Layer 7 (Codex's audit of the rebuild, 2026-12-03): no time limit drops it (one busy past 15 minutes was dropped
// before its wait could be extended). It is kept on disk (first-held.json) until it goes, its Assistant ends, or a send
// fails midway (it may have gone: never twice); a restart takes it up again (restoreFirsts). The page asks about it by
// its id (sendState): waiting for its start, and past FIRST_LIMIT_MS stalled since it was held (VISION promise 1).
// Turned down: moving it into the held line (`held`): that line types through core/send.js's checks for a running
// agent's box, while this one must first tell whether the CLI took a turn of its own.
/** past this, a first message still held shows as stalled, since when it was held (it still goes once it can) */
export const FIRST_LIMIT_MS = 15 * 60_000;
/** a held first message whose Assistant took a turn of its own first: not yet confirmed */
export const FIRST_TURN = "Its Assistant took a turn of its own before this went in: send it again if its chat doesn't show it.";
type First = { addr: string; text: string; at: number; cid?: string };
const firsts: First[] = [];
const firstTimers = new Map<First, ReturnType<typeof setInterval>>();
const FIRST_FILE = () => join(process.env.SHEPHERDR_DATA || DATA, "first-held.json");
/** the list on disk isn't the one in memory (its last save failed): saved again at each look until it is. A failed
 *  save shows in the warnings line meanwhile (saves.ts), naming "First messages held" */
let firstsUnsaved = false;
function saveFirsts() {
  firstsUnsaved = save("first-held", "First messages held", FIRST_FILE(), JSON.stringify(firsts), 0o600) === "not saved";
}
/** the held first message of this page's send (its id), if any */
const firstOf = (cid: string) => firsts.find((f) => f.cid === cid);
/** its agent's first message is still held here: what is sent to it meanwhile goes after it (the held line) */
const firstHeld = (addr: string) => firsts.some((f) => f.addr === addr);
/** why one held behind its agent's first message waits, past its limit */
export const FIRST_AHEAD = "its Assistant's first message hasn't gone in yet; it goes right after";
/** a first message held for its Assistant, from `at` (a restart's: when it was first held) */
function holdFirst(hub: Hub, f: First, every: number) {
  firsts.push(f);
  let busy = false;
  const done = (went: boolean, why = "") => {
    clearInterval(timer);
    firstTimers.delete(f);
    const i = firsts.indexOf(f);
    if (i >= 0) { firsts.splice(i, 1); saveFirsts(); }
    if (f.cid && went) noteWent(f.cid, Date.now());
    // 12e: its log is watched for its receipt (Delivered), from its log position read before it went
    if (went) watchFirst(f.addr, f.cid, f.text, f.text, sentAt, prior);
    else if (f.cid && why) noteFailed(f.addr, f.cid, why, false);
    // 12d: its record moves with it: typed; it took a turn of its own first, unknown (it may have gone in); else failed
    if (went) void sends.move(f.cid, "typed", { at: f.addr });
    else if (why) void sends.move(f.cid, why === FIRST_TURN ? "unknown" : "failed", { why, at: f.addr });
  };
  let sentAt = 0, prior: string | undefined;
  const timer = setInterval(async () => {
    if (firstsUnsaved) saveFirsts();
    const t: any = hub.terminals.get(f.addr);
    // not known here (a restart's first look, its machine away): it waits
    if (!t || busy) return;
    if (t.state !== "live") return done(false, "Its Assistant ended before its first message went in.");
    if (t.status?.state !== "idle") return;
    busy = true;
    try {
      if ((t.turn ?? 0) > 0) {
        const kind = kindOf(t), pid = t.foreground?.pid;
        const found = kind && pid ? await exec(hub, ["sh", "-c", FIND, "chat", kind, String(pid)], f.addr.includes("/") ? f.addr.split("/")[0] : null).catch(() => null) : null;
        // (its log couldn't be looked for now: asked again at the next look)
        if (kind && pid && !found) return;
        const path = String(found?.stdout ?? "").trim().split("\n").pop() ?? "";
        // it took a turn (hc got it in after all, or the person typed): nothing is sent, never twice. Nothing says which,
        // so it is never let go silently: the page shows it not yet confirmed, its words kept to send again (review
        // round 1); the chat shows it too if it went
        if (path && path !== "pending") return done(false, FIRST_TURN);
      }
      // only a refusal that typed nothing is tried again (a call that failed midway may have gone: never twice)
      prior = boxWatch.priorOf(f.addr, f.text);
      sentAt = Date.now();
      const r = await work(() => hub.send(f.addr, f.text)), kind = r.code === 0 ? null : refusal(r).kind;
      if (r.code === 0) done(true);
      else if (!["blocked", "no_agent", "unavailable"].includes(kind as string)) done(false, refusal(r).message);
    } finally { busy = false; }
  }, every);
  firstTimers.set(f, timer);
  return timer;
}
/** An Assistant's first message, held until it is idle past its own screens; cid: the page's id for the send */
export function firstWhenIdle(hub: Hub, addr: string, text: string, every = 2000, cid?: string) {
  const timer = holdFirst(hub, { addr, text, at: Date.now(), ...(cid ? { cid } : {}) }, every);
  saveFirsts();
  return timer;
}
let firstsRestored = false;
/** the first messages a stopped service held, taken up again (its start, and the first action after it) */
export function restoreFirsts(hub: Hub, every = 2000) {
  if (firstsRestored) return;
  firstsRestored = true;
  try {
    if (!existsSync(FIRST_FILE())) return;
    for (const f of JSON.parse(readFileSync(FIRST_FILE(), "utf8")) as First[]) {
      if (!f || typeof f.addr !== "string" || typeof f.text !== "string" || typeof f.at !== "number") continue;
      if (firsts.some((x) => x.addr === f.addr && x.at === f.at)) continue;
      holdFirst(hub, { addr: f.addr, text: f.text, at: f.at, ...(typeof f.cid === "string" ? { cid: f.cid } : {}) }, every);
    }
  } catch {}
}
/** tests: a service restart (what is held is read from disk again); wipe: and nothing on disk either */
export function forgetFirsts(wipe = false) {
  for (const t of firstTimers.values()) clearInterval(t);
  firstTimers.clear();
  firsts.length = 0;
  firstsRestored = false;
  if (wipe) saveFirsts();
}

async function run(cmd: string[]) {
  // a program that isn't there fails as any other: its code, not a throw
  let p: ReturnType<typeof spawn<"ignore", "pipe", "pipe">>;
  try { p = spawn(cmd, { stdout: "pipe", stderr: "pipe", stdin: "ignore" }); }
  catch (e) { return { code: 127, stdout: "", stderr: String(e) }; }
  const [stdout, stderr] = await Promise.all([new Response(p.stdout).text(), new Response(p.stderr).text()]);
  return { code: await p.exited, stdout, stderr };
}

export const hc = (args: string[]) => run([process.env.SHEPHERDR_HC || "hc", ...args]);

/** The person's last message to an agent, on its terminal (ms): shepherdr-task's news.SAID. */
export const SAID = "shepherdr.said";
/** A send from a task's own chat (its worker's), not a space's Assistant's. */
export const toWorker = (b: any, compat: Compat) =>
  typeof b?.chat === "string" && b.chat.endsWith("/worker") && !!compat.taskOf(b.chat.split("/")[0]);
/** dmalis/shepherdr#741: the person wrote to that task's worker (sent, or waiting for its turn or an answer): its
 *  terminal is labelled with when, so shepherdr-task carries on a review wake their Stop held (reviewers.said_since).
 *  Best effort: a label that didn't take only leaves the wake held until their next message or Resume. */
export async function saidTo(a: string) {
  try { await hc(["label", a, `${SAID}=${Date.now()}`]); } catch {}
}

/** Settings › Machines › Find machines (#967): what it would try (go false: contacts nothing), or one run now, as
 *  shepherdr-task machines find gives it on this machine; its refusals (add-on off, ran recently) come back as error */
export async function findMachines(go: boolean) {
  const r = await run([ownCommand("shepherdr-task"), "machines", "find", "--json", ...(go ? ["--go"] : [])]);
  try { return JSON.parse(r.stdout.trim().split("\n").pop() || ""); }
  catch { return { hosts: [], last: null, wait_ms: 0, error: r.stderr.trim().split("\n").pop() || "Find machines failed." }; }
}

// hc for core/send.js, its sends as the person's (Hub.send: no <hc from=…> tag on another machine)
const asPerson = (hub: Hub) => (args: string[]) => args[0] === "send" ? hub.send(args[1], args[2], false, true) : hc(args);

/** The machines added (hc machine ls), as Add machine marks them: not the temporary ones. */
async function addedMachines() {
  const r = await hc(["machine", "ls", "--json"]).catch(() => null);
  try { return r?.code === 0 ? (JSON.parse(r.stdout).machines ?? []).filter((m: any) => !m.temporary) : []; } catch { return []; }
}
// still running there after a slow or dropped link: its real result, followed (core/pending.js, SHEP-227)
export const runTask = async (args: string[], folder: string, machine: string | null) =>
  settle((a: string[]) => run([ownCommand("shepherdr-task"), ...a]), await run([ownCommand("shepherdr-task"), ...(machine ? ["--on", machine] : []), ...args, "--folder", folder, "--json"]));
const task = runTask;

function str(v: unknown, max = 100_000) {
  if (typeof v !== "string" || v.length > max) throw new Error("bad input");
  return v;
}
function addr(v: unknown) {
  const a = str(v, 80);
  if (!ADDR.test(a)) throw new Error("bad terminal");
  return a;
}
/** #883: shepherdr-task answer --land's choices (cli.py), the only ones a landing card's direct answer runs, and the
 *  words each takes (landing.answer: none for merge) */
const LAND_HOWS: Record<string, string> = { merge: "", "follow-up": "the finding to file", fix: "the one fix", hold: "why" };
/** a shepherdr-task call that didn't go through: its own error, else its last stderr line, else `words`; else null */
function failed(r: { code: number; stdout: string; stderr: string } | null, words: string): string | null {
  let out: any = null;
  try { out = r && JSON.parse(r.stdout); } catch {}
  return !r || r.code !== 0 || out?.error ? String(out?.error || r?.stderr.trim().split("\n").pop() || words || "failed") : null;
}
/** A shepherdr-task call's answer to the page: { ok: true }, or { ok: false, error } in its words (failed's). */
function done(r: { code: number; stdout: string; stderr: string }, words: string) {
  const error = failed(r, words);
  return error ? { ok: false, error } : { ok: true };
}

function taskOf(b: any) {
  const ref = str(b.ref, 40), folder = str(b.folder, 4096), machine = b.machine == null ? null : str(b.machine, 80);
  if (!REF.test(ref) || !folder.startsWith("/") || (machine && !MACHINE.test(machine))) throw new Error("bad task");
  return { ref, folder, machine };
}

/** A space's Assistant chat with no Assistant yet: the first message starts it (the assistant template) with the
 *  message as its task, labelled for its space. -> { ok, started, at, addr } (waiting for its start too, when hc
 *  couldn't hand it its first message yet: firstWhenIdle), or { waiting } for an offline machine. */
async function startFresh(hub: Hub, b: any, compat: Compat, recorded = false): Promise<any> {
  // a space's Assistant chat with no Assistant yet: the first message starts it (the assistant template) with the
  // message as its task, labelled for its space
  const space = b.chat.slice(2).replace(":", "/"), sp = compat.spaceOf(space);
  if (!sp) throw new Error("That space isn't here any more.");
  const refused = await assistantRefused(CHANNEL, sp, WORK_HOME, HOME);
  if (refused) throw new Error(refused);
  const bare = String(sp.id).split("/").pop()!;
  const text = str(b.text ?? "").trim();
  if (!text) throw new Error("nothing to send");
  const files = Array.isArray(b.attachments) && !sp.machine ? b.attachments.filter((p: unknown) => typeof p === "string" && p.startsWith(attachDir() + "/") && !p.includes("/../")) : [];
  const task = [feedbackLine(b.feedback) + text, ...files].join("\n\n");
  // its machine offline: it waits (the web shows it waiting to be reached) and starts once the machine is back
  if (sp.machine && !(await addedMachines()).some((m: any) => m.name === sp.machine && m.state === "connected")) {
    const was = starts.get(space)?.b.text;
    starts.set(space, { b: { ...b, text: was ? `${was}\n\n${text}` : text }, hub, compat, at: Date.now() });
    startWhenBack();
    return { ok: true, waiting: true };
  }
  const cid = typeof b.cid === "string" ? b.cid.slice(0, 80) : undefined;
  // 12d (switch Conversations and marks): recorded before its Assistant starts, Waiting (starting) meanwhile, Not yet
  // confirmed once hc handed it its first message; one that waits for its start moves on with it (holdFirst).
  // recorded: an ended Assistant's send recorded it already (sendToEnded)
  const go = () => startNew(hub, b, compat, sp, bare, text, files, task, cid);
  return recorded ? go() : sends.starting(b.chat, cid, task, go, (r: any) => !r.waiting);
}
async function startNew(hub: Hub, b: any, compat: Compat, sp: any, bare: string, text: string, files: string[], task: string, cid: string | undefined): Promise<any> {
  const labels = ["--label", "shepherdr.role=coordinator", "--label", `shepherdr.coordinator.space=${bare}`, "--label", `shepherdr.space=${bare}`];
  // (12e: a failure before hc run started anything is a refusal: Not delivered, with Send again)
  const tpl = await execTemplate(hub, "assistant", sp.machine ?? null, compat.assistantPick?.(sp.id) ?? null).catch((e) => { throw notSentOf(e); });
  // when it began to go in, by this clock: the page knows its message again in the chat by it, as any send's
  const at = Date.now();
  const r = await hc(["run", "--bg", "--json", "--no-parent", "--keep", ...(sp.machine ? ["--on", sp.machine] : []), ...(sp.folder ? ["--cwd", sp.folder] : []), ...labels, tpl.name, task]);
  tpl.done();
  let out: any = {};
  try { out = JSON.parse(r.stdout || "{}"); } catch {}
  if (r.code !== 0 || !out.address) {
    const e = new Error((r.stderr || r.stdout).trim().split("\n").pop() || "The Assistant didn't start.");
    // 12e: here, hc said no and nothing started; on another machine a lost link may have started it there
    throw sp.machine ? maybeGoneOf(e) : notSentOf(e);
  }
  // what the person asked, for its chat to show apart from the template (data/chat-first)
  const first = join(appHome(), "data", "chat-first");
  const addr = sp.machine && !String(out.address).includes("/") ? `${sp.machine}/${out.address}` : String(out.address);
  // not sent yet (a screen of its own came first): held until it is idle, and the page told it waits for its start
  const holding = out.first_message?.sent === false && !!tpl.words;
  if (holding) firstWhenIdle(hub, addr, `${tpl.words}\n\n${task}`, 2000, cid);
  // 12e: handed in at its start, its log is watched for its receipt (Delivered): what its start typed, its template's
  // words before the developer's; a template whose words aren't known here (herdr-core's own) leaves it Not yet confirmed
  // (12e's final check: found in its log by all of it too, never by the developer's words alone)
  else if (tpl.words) watchFirst(addr, cid, `${tpl.words}\n\n${task}`, `${tpl.words}\n\n${task}`, at);
  try { mkdirSync(first, { recursive: true }); writeFileSync(writable(join(first, `${String(addr).replace(/[^\w.-]/g, "_")}.txt`)), text); } catch {}
  // it started on the choice made in its chat (assistantPick): that choice is spent, the next start is Settings' again
  if (compat.shared && choiceOf(compat.shared.value(CHOICE_KEY), sp.id)) void compat.shared.set(CHOICE_KEY, withChoice(compat.shared.value(CHOICE_KEY), sp.id, null)).catch(() => null);
  // the page's own id for it (SHEP-263): the chat gives its message back with that id, so the page's pending copy
  // goes once the log has it (it stayed under the reply, said twice, until it gave up on it two minutes later)
  if (cid) compat.noteSend?.(addr, { cid, text, files, at });
  return { ok: true, started: true, at, addr, ...(holding && cid ? { waiting: true, waitsFor: "start" } : {}) };
}

// A space's Assistant that ended, started again for its next message (SHEP-297): one start per space at a time, so
// two messages sent meanwhile (two devices, a send and a voice call) reach the same new Assistant.
/** What a send quotes and the task tag lines it carries: the message it replies to (by its id), or the task it replies
 *  to (replyTask, a task row's Reply in chat: its tag line first, so "status?" is about that task, from any space or
 *  machine), then the tasks its words mention (the chat's folder's, that one not twice). */
export function quoteOf(b: any, compat: Compat, r: any): { quote: string | null; tags: string; quoteTask: string | null } {
  const id = typeof b.replyTask === "string" ? b.replyTask.slice(0, 200) : null;
  const t = id ? compat.replyTaskOf(id) : null;
  const quote = t ? String(t.title ?? t.ref) : typeof b.reply === "string" ? r?.conv?.items?.find((x: any) => x.id === b.reply)?.text ?? null : null;
  const said = [...mentionedIn(String(b.text ?? ""), compat.tasksFor(b.chat)), ...(compat.pickedFor?.(b.chat, String(b.text ?? "")) ?? [])]
    .filter((x: any, i, all) => (!t || x.on || x.ref !== t.ref || x.folder !== t.folder) && all.findIndex((y: any) => y.ref === x.ref && y.folder === x.folder && (y.on ?? "") === (x.on ?? "")) === i);
  const tags = [...(t ? [t] : []), ...said].map((x: any) => taskTag(x, x.ref ?? `#${x.id}`)).join("");
  return { quote, tags, quoteTask: t ? id : null };
}

const reviving = new Map<string, Promise<{ addr: string; mine?: symbol; result?: unknown }>>();
/** how long a restarted Assistant may take to come up before its message is given up on (the page's Retry) */
export const REVIVE_WAIT = { ms: 120_000, every: 500 };

/** #1545: an alert's Restart all: each Assistant a restart of its machine left stopped (shepherdr-task revive.py
 *  cut_alert_pass lists them on the alert), started again on its own conversation as the Stopped card's Restart. One
 *  started meanwhile (a message to it, its own Restart) is skipped; the alert goes at that machine's next tick. */
export async function restartAll(hub: Hub, id: string, compat: Compat) {
  const alertOf = (t: any) => { try { return JSON.parse(t?.labels?.["shepherdr.alert"] ?? "null"); } catch { return null; } };
  // layer 7: a restart notice kept as a row (service/alert-rows.ts) is found as its label is
  const k: any = [...hub.terminals.values(), ...rowTerminals(hub.terminals)].find((t: any) => alertOf(t)?.id === id);
  const list = alertOf(k)?.restart;
  if (!k || !Array.isArray(list)) throw new Error("That alert isn't here any more.");
  if (!compat.agents?.revive) throw new Error("Restart isn't available here.");
  const at = String(k.address).includes("/") ? String(k.address).slice(0, String(k.address).indexOf("/") + 1) : "";
  let started = 0, failed = 0;
  for (const x of list) {
    const addr = at + String(x), t: any = hub.terminals.get(addr);
    // still stopped: a plain shell, or ended at once (cut_alert_pass); restarted meanwhile, it is gone or runs
    if (!t || (t.state === "live" && inFront(t) !== "shell")) continue;
    try { await compat.agents.revive(addr, compat.reader?.(addr) ?? null); started++; } catch { failed++; }
  }
  if (failed) throw new Error(`${failed} didn't start again: open its chat and press Restart.`);
  return { ok: true, started };
}

/** A message to a space whose Assistant ended: it starts again on its own conversation (Agents.revive, the Stopped
 *  card's Restart), and the message goes to the new one once it is up, held for its turn if it is busy. One that can't
 *  start again (its record gone, no log to resume) gives way to a fresh Assistant with the message as its task. */
async function sendToEnded(hub: Hub, b: any, compat: Compat, old: string): Promise<unknown> {
  const place = b.chat.slice(2).replace(":", "/"), sp = compat.spaceOf(place);
  if (!sp) throw new Error("That space isn't here any more.");
  const text = str(b.text ?? "").trim();
  if (!text && !(Array.isArray(b.attachments) && b.attachments.length)) throw new Error("nothing to send");
  // what it replies to and the tasks it mentions, from the chat as it shows (the old one's)
  const r = compat.reader?.(old);
  const { quote, tags, quoteTask } = quoteOf(b, compat, r);
  // 12d (switch Conversations and marks): recorded before it starts again, as sendNow will type it (this machine's
  // files are where they are), Waiting (starting) meanwhile; one that didn't start is Not delivered, with why
  const cid = typeof b.cid === "string" ? b.cid.slice(0, 80) : undefined;
  const kept = await sends.record(b.chat, cid, bodyOf({ ...b, quote, tags, quoteTask }, text, Array.isArray(b.attachments) ? b.attachments : []));
  const replay = replayOf(kept);
  if (replay) return replay;
  // (12e's final check: Waiting (starting) is in the store before its Assistant starts again, or nothing starts: Not
  // delivered, with Send again; its own Waiting (starting), met again as sendNow records it after the restart, is no
  // lost start)
  if (kept && !(await sends.move(cid, "held", { cause: HeldCause.STARTING }))) throw notSentOf(new Error(NOT_KEPT));
  if (kept && cid) sends.startingNow.add(cid);
  try { return await startedAgain(hub, b, compat, old, sp, place, r, { quote, tags, quoteTask }, !!kept, cid); }
  catch (e) {
    // 12e: as sure as its failure says (sends.starting): one that may have started is unknown, never sent again under
    // its id; a refusal (notSent) is Not delivered with Send again; else failed, its error as it was
    if (kept) void sends.move(cid, (e as { maybe?: boolean })?.maybe ? "unknown" : "failed", { why: (e as Error)?.message || "The Assistant didn't start." });
    throw e;
  } finally { if (cid) sends.startingNow.delete(cid); }
}
async function startedAgain(hub: Hub, b: any, compat: Compat, old: string, sp: any, place: string, r: any, q: { quote: string | null; tags: string; quoteTask: string | null }, recorded: boolean, cid: string | undefined): Promise<unknown> {
  const { quote, tags, quoteTask } = q;
  const me = Symbol("send");
  let p = reviving.get(place);
  if (!p) {
    p = (async () => {
      // one started meanwhile (another device's message, the Restart card): that one
      const live = assistantOf(sp, [...hub.terminals.values()]);
      if (live && live.address !== old && inFront(live) !== "shell") return { addr: live.address as string };
      try {
        if (!compat.agents?.revive) throw new Error("no restart here");
        return { addr: await compat.agents.revive(old, r ?? null) };
      } catch {
        // it couldn't start again: a fresh Assistant, this message its task (its record kept: the same message)
        const result: any = await startFresh(hub, b, compat, recorded);
        if (recorded && !result?.waiting) void sends.move(cid, "typed");
        return { addr: result.addr, mine: me, result };
      }
    })().finally(() => reviving.delete(place));
    reviving.set(place, p);
  }
  const got = await p;
  if (got.mine === me) return got.result;
  if (!got.addr) throw new Error("The Assistant didn't start.");
  // up once it reports a status (Claude Code's or Codex's screen is drawn); a busy one gets it at its turn
  const until = Date.now() + REVIVE_WAIT.ms;
  while (!((hub.terminals.get(got.addr) as any)?.state === "live" && (hub.terminals.get(got.addr) as any)?.status?.state)) {
    if (Date.now() > until) throw notSentOf(new Error("The Assistant started again but isn't ready yet. Send it again in a moment."));
    await Bun.sleep(REVIVE_WAIT.every);
  }
  return sendNow(hub, { ...b, addr: got.addr, quote, tags, quoteTask, hold: true }, compat);
}

/** #965: the watch of the developer's words left in a box reads this service's terminals, screens and logs; it looks
 *  again whenever an agent's word changes (the Hub's events) */
let boxHub: Hub | null = null;
export function bindBox(hub: Hub, compat: Compat) {
  if (boxHub === hub) return;
  boxHub = hub;
  boxWatch.bind({ hc, terminal: (a) => hub.terminals.get(a), items: (a) => compat.reader?.(a)?.conv?.items, now: () => Date.now() });
  // a Not sent mark found or gone: the chat's open pages are told at once
  boxWatch.onChange = (a) => { void compat.refreshChat?.(a)?.catch(() => undefined); };
  // layer 12c: its agent answered after it (its log, newer than the receipt): taken, the bare chat's evidence
  // (task "Delivered once the agent acts": one still held here went in by another way: never typed a second time)
  boxWatch.onTaken = (cid, a) => { takenWhileHeld(cid); void sends.move(cid, "taken", { at: a }); };
  hub.on?.((e: any) => { if (e?.type === "agent" && typeof e.terminal === "string") boxWatch.poke(e.terminal); });
}
/** watch one that went in, from the app, to an agent whose box Shepherdr can read */
/** layer 12c: a send refused before anything was typed (Delivery's record refused it): said so, never kept as its
 *  answer (once keeps no failure), so Send again under the same id tries afresh */
const notSentAnswer = (p: Promise<unknown>) => p.catch((e) => {
  if ((e as { notSent?: boolean })?.notSent) return { ok: false, notSent: true, error: (e as Error).message };
  throw e;
});
const watchBox = (a: string, kind: string, cid: string | undefined, body: string, text: string, at: number, prior?: string) => {
  if (cid && (kind === "claude" || kind === "codex")) boxWatch.watch(a, kind, { cid, body, text, at, prior });
};
/** Task "Delivered once the agent acts": a held message's receipt is watched in its agent's log while it waits (its
 *  log only, from when it was held), so one that reached its agent by any other way (its start took it, a restart
 *  typed it before its mark moved, the developer typed the same words there) shows Delivered, and is never typed again
 *  (takenWhileHeld). Its own typing later watches it as any send (watchBox, the same id). Only with its record in the
 *  store: the mark is what this confirms. */
function watchHeld(row: Held, text: string, from?: { at?: number; prior?: string }) {
  if (!row.cid || !sends.recording() || boxWatch.get(row.cid)) return;
  const kind = row.kind || (kindOf(row.hub.terminals.get(row.addr)) ?? "");
  if (kind && kind !== "claude" && kind !== "codex") return;
  // (a restart's: from when it was first held, so a receipt logged before the restart counts)
  const at = from?.at ?? Date.now(), prior = from ? from.prior : boxWatch.priorOf(row.addr, text);
  boxWatch.watch(row.addr, kind, { cid: row.cid, body: row.body, text, at, ...(prior ? { prior } : {}), logOnly: true });
}
/** its receipt came while it was held: out of the held line, noted as went in (sendState), never typed */
function takenWhileHeld(cid: string) {
  const i = held.findIndex((h) => h.cid === cid);
  if (i < 0) return;
  held.splice(i, 1);
  noteWent(cid, Date.now());
  saveHeld();
}
/** layer 12e (switch Conversations and marks): a started agent's first message, its log watched for its receipt
 *  (Delivered), as any send that went in; its kind is read once its terminal is up */
function watchFirst(a: string, cid: string | undefined, body: string, text: string, at: number, prior?: string) {
  if (!cid || !sends.recording()) return;
  const kind = kindOf(boxHub?.terminals.get(a)) ?? "";
  if (!kind || kind === "claude" || kind === "codex") boxWatch.watch(a, kind, { cid, body, text, at, prior, logOnly: true });
}

export async function act(hub: Hub, b: any, compat: Compat): Promise<unknown> {
  bindBox(hub, compat);
  // what waited for an answer before a restart goes on waiting (dmalis/shepherdr#59), and a first message held
  restoreHeld(hub, compat);
  restoreFirsts(hub);
  if (b?.type === "send-state" && typeof b.cid === "string") return sendState(b.cid.slice(0, 80));
  // 2.1's screen names a chat by its key (compat.ts): its terminal here.
  const chat = (key: unknown) => {
    const a = typeof key === "string" ? compat.addrOf(key) : null;
    if (!a) throw new Error("That chat isn't here any more.");
    return a;
  };
  if (b?.type === "answer" && typeof b.question === "string" && /^(scr-|cq:|cqa:)/.test(b.question)) {
    // a CLI's start or trust screen, or Codex's own question: Shepherdr never presses keys in an agent's menus (Nothing
    // that risks a ban): its card opens the terminal, where the person answers it
    if (b.terminal === true) return { ok: true };
    throw new Error("Answer it in its terminal.");
  }
  if (b?.type === "answer" && typeof b.question === "string") {
    // a hook ask's card (its id is the request's): answered as the window's card answers it
    if (!compat.asks) throw new Error("No questions here.");
    const long = answerTooLong(b);   // dmalis/shepherdr#598: refused, never sent cut
    if (long) throw new Error(long);
    await (compat.asks as any).answer(str(b.question, 200), { choice: typeof b.choice === "number" ? b.choice : undefined,
      choices: Array.isArray(b.choices) ? b.choices.filter((n: unknown) => typeof n === "number") : undefined,
      note: typeof b.note === "string" ? b.note.slice(0, 4000) : undefined, other: typeof b.other === "string" ? b.other.slice(0, 4000) : undefined,
      answers: Array.isArray(b.answers) ? answerSteps(b.answers) : undefined,
      terminal: b.terminal === true, talk: b.talk === true, dismiss: b.dismiss === true });
    return { ok: true };
  }
  if (b?.type === "react" && typeof b.chat === "string" && typeof b.message === "string" && typeof b.emoji === "string" && b.emoji.length <= 16) {
    // a reaction toggles, as the window's: added unless it is yours already; the agent reads the core's reaction line
    const a = chat(b.chat), r = compat.reader?.(a);
    const item = r?.conv?.items?.find((x: any) => x.id === b.message);
    if (!item?.text) throw new Error("That message isn't in the chat any more.");
    const mine = (r.conv.reactions.get(b.message) ?? []).some((x: any) => x.by === "you" && x.emoji === b.emoji);
    if ((hub.terminals.get(a) as any)?.status?.state === "blocked") throw new Error(askingWords(carded(compat, a)));
    // layer 9c, the send gate (switch safe-delivery): never typed into a starting agent's screen either
    const g = gate(hub, a);
    if (g) throw new Error(`Not sent: ${g.why.replace(/; it goes once.*$/, "")}.`);
    const res = await hub.send(a, reactionLine(b.emoji, item.text, !mine));
    if (res.code !== 0) throw new Error(refusal(res).message);
    return { ok: true };
  }
  // the person's shared choices (the spaces, pins, groups, icons, order): in the service's document
  const sh = compat.shared;
  if (b?.type === "pin" && typeof b.chat === "string" && b.chat.endsWith("/worker") && sh) {
    const t = compat.taskOf(b.chat.slice(0, -7));
    if (!t) throw new Error("That task isn't here any more.");
    const now = new Set<string>(Array.isArray(sh.value("tasks.pinned")) ? sh.value("tasks.pinned") : []);
    if (b.on) now.add(t.pin); else now.delete(t.pin);
    await sh.set("tasks.pinned", [...now]);
    return { ok: true };
  }
  const bar = () => sh!.value("spaces-chat") ?? {};
  const sec = (id: unknown) => (typeof id === "string" && id.startsWith("s:") ? id.slice(2) : null);
  if (b?.type === "move" && typeof b.id === "string" && typeof b.to === "string" && sh) {
    const to = sec(b.to);
    await sh.set("spaces-chat", withMove(bar(), b.id, to, typeof b.before === "string" ? b.before : null));
    return { ok: true };
  }
  if (b?.type === "order" && sh && typeof b.under === "string" && Array.isArray(b.ids)) {
    // a dragged sidebar list: each group's spaces, the groups' order, a machine's spaces and the machines, all in the
    // shared sidebar data ("spaces-chat")
    const ids = b.ids.filter((x: unknown) => typeof x === "string").slice(0, 500) as string[];
    const d = structuredClone(bar());
    d.sections ??= [];
    const same = (a: string[], c: string[]) => a.length === c.length && a.every((x) => c.includes(x));
    if (sec(b.under)) {
      const x = d.sections.find((y: any) => y.id === sec(b.under));
      if (!x || !same(ids, x.spaces ?? [])) throw new Error("That section changed meanwhile.");
      x.spaces = ids;
    } else if (b.under === "sections" || b.under.startsWith("sections:")) {
      // the groups at the top or a machine's: their new order
      const order = ids.map(sec).filter(Boolean) as string[];
      d.sections = [...order.map((id) => d.sections.find((y: any) => y.id === id)).filter(Boolean), ...d.sections.filter((y: any) => !order.includes(y.id))];
    } else if (b.under.startsWith("m:")) {
      // the order is the sidebar's own (core/spaces.js withOrder), so it holds on every device; the rest of the
      // machine's stay where they were. Its groups (s:<id>) may be among them: one order for both (core/group-slots.js)
      const key = b.under.slice(2), machine = key === compat.host ? null : key;
      const all: any[] = compat.allSpaces?.() ?? [];
      const now = all.filter((s) => (s.machine ?? null) === machine).map((s) => s.id);
      const next = withOrder(bar(), machine, ids.filter((id) => !sec(id)), now);
      await sh.set("spaces-chat", ids.some((id) => sec(id)) ? withGroupSlots(next, machine, ids.map((id) => (sec(id) ? { group: sec(id) } : id)), next.order?.[machine ?? ""] ?? now) : next);
      return { ok: true };
    } else if (b.under === "all") {
      // the machines (m:<key>, this computer by its name): their order in the sidebar's data, "" for this computer, so
      // every device shows it (core/spaces.js withMachineOrder, SHEP-153)
      const keys = ids.filter((id) => id.startsWith("m:")).map((id) => (id.slice(2) === compat.host ? "" : id.slice(2)));
      await sh.set("spaces-chat", withMachineOrder(bar(), keys));
      return { ok: true };
    } else throw new Error("That list keeps its order.");
    await sh.set("spaces-chat", d);
    return { ok: true };
  }
  if (b?.type === "section" && sh) {
    if (b.op === "new" && typeof b.name === "string" && b.name.trim()) {
      const machine = typeof b.machine === "string" && b.machine !== compat.host ? b.machine : null;
      const id = `sec-${Date.now().toString(36)}`;
      await sh.set("spaces-chat", withSection(bar(), { id, name: b.name.trim().slice(0, 60), machine, icon: typeof b.emoji === "string" ? b.emoji.slice(0, 16) : null }));
      // its id as the list names it, so a space can be moved straight into it (Move to group › New group…)
      return { ok: true, id: `s:${id}` };
    }
    if (b.op === "delete" && sec(b.id)) {
      // at once, kept for its toast's Undo (shared "spaces-chat.deleted")
      const gone = deletedSection(bar(), sec(b.id));
      if (gone) await sh.set(DELETED, gone);
      await sh.set("spaces-chat", withoutSection(bar(), sec(b.id)));
      return { ok: true };
    }
    if (b.op === "restore") {
      const gone = sh.value(DELETED);
      if (!gone?.section) return { ok: false, error: "There is nothing to undo." };
      await sh.set(DELETED, null);
      await sh.set("spaces-chat", withRestoredSection(bar(), gone));
      return { ok: true };
    }
  }
  if (b?.type === "rename" && typeof b.id === "string" && typeof b.name === "string" && sh) {
    const name = b.name.trim().slice(0, 80);
    const icon = typeof b.emoji === "string" ? b.emoji.slice(0, 16) || null : undefined;
    // a space's icon may be a picture too (core/space-icon.js checks it); a group's or a machine's is an emoji
    const spaceIcon = b.emoji === undefined ? undefined : iconValue(b.emoji);
    if (sec(b.id)) { await sh.set("spaces-chat", withSectionName(bar(), sec(b.id), name, icon)); return { ok: true }; }
    if (b.id.startsWith("m:")) {
      // a machine's own name and emoji in the sidebar (this computer is the snapshot's host)
      const key = b.id.slice(2);
      await sh.set("spaces-chat", withMachineLook(bar(), key === compat.host ? null : key, name, icon));
      return { ok: true };
    }
    // a space: its icon in the sidebar's data, its name in the list of spaces (shared "spaces")
    if (spaceIcon !== undefined) await sh.set("spaces-chat", withIcon(bar(), b.id, spaceIcon));
    // an empty name (unname) gives it back the name of where it is: its repo's, else its folder's (core spaceName)
    if (name || b.unname === true) {
      const own: any[] = Array.isArray(sh.value("spaces")) ? sh.value("spaces") : [];
      if (!own.some((x) => ownId(x) === b.id)) throw new Error("That space isn't here any more.");
      await sh.set("spaces", own.map((x) => (ownId(x) === b.id ? { ...x, name } : x)));
    }
    return { ok: true };
  }
  if (b?.type === "model-pin" && compat.agents && ["claude", "codex"].includes(b.agent) && typeof b.model === "string" && /^[\w.\[\]-]{1,60}$/.test(b.model)) {
    // the model menu's star: pinned to the top of its agent's list (core/agents.js PICKS_FILE)
    return { ok: true, picks: (compat.agents as any).pin(b.agent, b.model) };
  }
  if ((b?.type === "restart-info" || b?.type === "model-menu" || b?.type === "restart") && typeof b.chat === "string" && compat.agents) {
    // the model menu: what it runs on and its choices (model-menu: the window's, mods/chat-models); a restart on
    // another model, effort, speed, permission mode or CLI
    const fresh = b.type !== "restart-info" && b.chat.startsWith("p:") && !compat.addrOf(b.chat) ? compat.spaceOf(b.chat.slice(2).replace(":", "/")) : null;
    if (fresh) {
      // a space's Assistant that hasn't started (SHEP-263): the menu shows what its first message starts it on, and a
      // pick only changes that choice (nothing runs yet), kept in the shared document (CHOICE_KEY)
      if (b.type === "model-menu") return { ok: true, menu: await (compat.agents as any).freshMenu(fresh.machine, compat.assistantPick?.(fresh.id) ?? null) };
      if (!["claude", "codex"].includes(b.kind)) throw new Error("Pick Claude Code or Codex.");
      const opt = (v: unknown) => (typeof v === "string" && /^[\w.\[\]-]{1,60}$/.test(v) ? v : null);
      if (!compat.shared) throw new Error("The choice couldn't be kept.");
      if (b.compact != null && !compactOf(b.compact)) throw new Error("Compact at takes a size of 100k tokens or more.");
      await compat.shared.set(CHOICE_KEY, withChoice(compat.shared.value(CHOICE_KEY), fresh.id, { agent: b.kind, model: opt(b.model), effort: opt(b.effort), fast: speedOf(opt(b.speed)), perm: opt(b.perm), compact: compactOf(b.compact) }));
      return { ok: true, chosen: true };
    }
    const a = chat(b.chat), reader = compat.reader?.(a);
    if (b.type === "restart-info") return compat.agents.info(a, reader);
    if (b.type === "model-menu") return { ok: true, menu: await (compat.agents as any).menu(a, reader) };
    if (!["claude", "codex"].includes(b.kind)) throw new Error("Pick Claude Code or Codex.");
    const opt = (v: unknown) => (typeof v === "string" && /^[\w.\[\]-]{1,60}$/.test(v) ? v : undefined);
    // fork #219: compact, a size or null (the CLI's own); left out: what it runs with now
    if (b.compact != null && !compactOf(b.compact)) throw new Error("Compact at takes a size of 100k tokens or more.");
    const pick = { kind: b.kind, model: opt(b.model), effort: opt(b.effort), speed: opt(b.speed), perm: opt(b.perm), ...("compact" in b ? { compact: compactOf(b.compact) } : {}) };
    const worker = b.chat.endsWith("/worker") ? compat.taskOf(b.chat.split("/")[0]) : null;
    // The running chat picker reports the settings applied by the restarted session.
    if (b.live === true) {
      const result = await (compat.agents as any).change(a, reader, pick, b.chat, worker);
      return { ok: !result.error, ...result };
    }
    const next = await compat.agents.restart(a, reader, pick, worker);
    return { ok: true, terminal: next };
  }
  if (b?.type === "agent-update" && typeof b.chat === "string" && compat.updates) {
    // Update <agent>: its CLI's own update on its machine, then the chat reopens on the same conversation
    const a = chat(b.chat);
    return { ok: true, ...(await compat.updates.update(a, compat.reader?.(a))) };
  }
  if (b?.type === "agent-restart" && typeof b.chat === "string" && compat.agents?.revive) {
    // Restart in a chat's menu: a running agent, even a stuck or busy one, closes and opens again on the same CLI,
    // model and conversation (Agents.revive, as Update <agent> and the Stopped card do)
    const a = chat(b.chat), t: any = hub.terminals.get(a);
    if (!t || t.state !== "live") throw new Error("That agent isn't running.");
    return { ok: true, terminal: await compat.agents.revive(a, compat.reader?.(a) ?? null) };
  }
  if (b?.type === "machine-hosts") {
    // Add machine, as the window's (mods/machine-add-chat, core/machine-add.js): the hosts in ~/.ssh/config, and the
    // machines added already (hc machine ls)
    const text = await Bun.file(join(homedir(), ".ssh", "config")).text().catch(() => null);
    return { hosts: MA.parseConfig(text), added: await addedMachines() };
  }
  if (b?.type === "machine-add" && typeof b.target === "string") {
    // #848: a channel's root links no other machine in phase 1
    if (CHANNEL.root) return { error: `Shepherdr ${CHANNEL.label} works on this computer only: no other machines.` };
    // another machine by ssh (hc machine add); an added Mac gets its Full Disk Access note
    const target = b.target.trim();
    if (!target || target.startsWith("-") || /\s/.test(target) || target.length > 200) return { error: MA.WORDS.failed };
    const r = await hc(["machine", "add", target, "--json"]).catch((e) => ({ code: 1, stderr: String(e), stdout: "" }));
    const why = MA.failure(r);
    if (!why) {
      const added = await addedMachines();
      const m = added.find((x: any) => x.target === target || x.name === target);
      const mac = m ? await exec(hub, ["sh", "-c", MA.MAC_CHECK], m.name).catch(() => null) : null;
      const [os, core] = (mac?.stdout ?? "").trim().split("\n");
      return { ok: true, added, ...(m && os === "Darwin" ? { mac: { name: m.name, core: core ?? "~/.local/bin/herdr-core" } } : {}) };
    }
    // the window answers it in a small terminal window of its own; the web has none to open, so it gets the window's
    // own fallback for that: the command to copy and run in any terminal
    if (MA.needsTerminal(why)) return { manual: true };
    return { error: why.message || MA.WORDS.failed };
  }
  if (b?.type === "machine-mac-open" && typeof b.machine === "string") {
    // the Mac's Full Disk Access setting, opened on its own screen
    await exec(hub, ["open", MA.MAC_SETTING], b.machine).catch(() => null);
    return { ok: true };
  }
  if (b?.type === "assistant-close" && typeof b.place === "string") {
    // a space's own agent stopped: its Assistant's terminal ends (hc kill); "stop" ends the workers it started first,
    // "keep" lets them finish, "count" only says how many there are
    const key = `p:${b.place.replace("/", ":")}`, a = compat.addrOf(key);
    const t: any = a ? hub.terminals.get(a) : null;
    if (!a || !t) throw new Error("This space has no Assistant running.");
    const workers = [...hub.terminals.values()].filter((x: any) => x.state === "live" && x.parent === a);
    if (b.mode === "count") return { ok: true, workers: workers.length };
    if (b.mode === "stop") for (const w of workers) await hc(["kill", w.address]);
    const r = await hc(["kill", a]);
    if (r.code !== 0) throw new Error((r.stderr || r.stdout).trim().split("\n").pop() || "It didn't stop.");
    return { ok: true };
  }
  if (b?.type === "assistant-reset" && typeof b.place === "string" && compat.agents?.revive) {
    // Reset in a space's menu: its Assistant, running, stuck or ended, starts again fresh (Agents.reset): a new
    // conversation with its starting instructions, on the same agent and model. Its tasks keep running.
    const key = `p:${b.place.replace("/", ":")}`, a = compat.addrOf(key);
    if (!a || !hub.terminals.get(a)) throw new Error("This space has no Assistant yet: your next message starts one.");
    return { ok: true, terminal: await (compat.agents as any).reset(a, compat.reader?.(a) ?? null) };
  }
  if (b?.type === "restart-all" && typeof b.alert === "string") return restartAll(hub, b.alert, compat);
  if ((b?.type === "held-now" || b?.type === "held-drop") && typeof b.cid === "string") {
    // a queued message (Send now and ×): sent at once, or taken back unsent. A first message held for its Assistant
    // can only be taken back: it goes once its Assistant is idle
    const f = firstOf(b.cid);
    if (f && b.type === "held-drop") { clearInterval(firstTimers.get(f)); firstTimers.delete(f); firsts.splice(firsts.indexOf(f), 1); saveFirsts(); return { ok: true }; }
    if (f) throw new Error("It goes once its Assistant is ready.");
    // layer 9d: one that may have gone in (the service stopped while typing it) is only taken off the list, never sent
    if (unsure.has(b.cid) && b.type === "held-drop") { unsure.delete(b.cid); saveHeld(); return { ok: true }; }
    if (unsure.has(b.cid)) throw new Error(MAY_HAVE_GONE);
    const m = held.find((x) => x.cid === b.cid);
    if (!m) throw new Error("That message has gone in already.");
    if (b.type === "held-drop") { held.splice(held.indexOf(m), 1); saveHeld(); }
    // Send now on one waiting for an answer (offered past its limit): tried at once, never into its question
    else if (m.answer && m.asks()) throw new Error(askingWords(m.card()));
    else { m.now = true; drain(); }
    return { ok: true };
  }
  if (b?.type === "space-commit" && typeof b.place === "string" && typeof b.message === "string") {
    // Commit, for the space's folder: everything (git add -A), with the message typed
    const sp = compat.spaceOf(b.place), message = b.message.trim().slice(0, 10_000);
    if (!sp) throw new Error("That space isn't here any more.");
    if (!message) throw new Error("Type a commit message first.");
    const r = await exec(hub, ["sh", "-c", 'cd "$1" && cd "$(git rev-parse --show-toplevel)" && git add -A && git commit -m "$2"', "commit", sp.folder, message], sp.machine ?? null);
    if (r.code !== 0) throw new Error(`Commit failed: ${(r.stderr || r.stdout).trim().split("\n").pop() ?? ""}`);
    return { ok: true };
  }
  if (b?.type === "space-remove" && typeof b.place === "string" && compat.shared) {
    // Remove a space: gone from the list of spaces (shared "spaces") and from the sidebar's data (its group, icon and
    // place in the order), its Assistant ended. Nothing in its folder is touched.
    const own: any[] = Array.isArray(compat.shared.value("spaces")) ? compat.shared.value("spaces") : [];
    const mine = own.find((x: any) => ownId(x) === b.place);
    if (!mine) throw new Error("That space isn't here any more.");
    // Everything stays (SHEP-296): removed, the service made it again at once, and a Home made by hand was a second
    if (mine === SP.everythingOf(own, WORK_HOME)) throw new Error(SP.EVERYTHING_STAYS);
    await compat.shared.set("spaces", own.filter((x: any) => x !== mine));
    const bar = compat.shared.value("spaces-chat") ?? {}, next = withoutSpace(bar, b.place);
    if (next !== bar) await compat.shared.set("spaces-chat", next);
    for (const t of hub.terminals.values()) if (t.state === "live" && t.labels?.["shepherdr.coordinator.space"] === mine.id && (t.address.includes("/") ? t.address.split("/")[0] : null) === (mine.machine ?? null)) await hc(["kill", t.address]);
    return { ok: true };
  }
  if (b?.type === "earlier" && typeof b.chat === "string") {
    // the chat scrolled to its top ("Loading earlier…"): the log's page before what it shows
    const current = compat.addrOf(b.chat);
    const reader = current && compat.reader?.(current);
    const history = compat.historyOf(b.chat);
    const prior = history && compat.reader?.(history);
    if (current && reader?.start) await (compat as any).earlier?.(current);
    else if (history && prior?.start) await (compat as any).earlier?.(history);
    return { ok: true };
  }
  if (b?.type === "recap" && typeof b.chat === "string") {
    // the person's own Recap (a chat's menu, the palette); nothing asks for one by itself
    const a = chat(b.chat);
    return askRecap(hub, a, compat.reader?.(a)?.conv?.items ?? []);
  }
  if (b?.type === "keys" && typeof b.chat === "string" && Array.isArray(b.keys) && b.keys.length <= 32 && b.keys.every((k: unknown) => typeof k === "string" && k.length <= 40)) {
    const res = await hc(["keys", chat(b.chat), ...b.keys]);
    return { ok: res.code === 0 };
  }
  // layer 9d: one the service stopped while typing may have gone in: never typed again under its id (#921), by any
  // route (an ended Assistant's restart, a stopped task's reply)
  if (b?.type === "send" && typeof b.cid === "string" && unsure.has(b.cid.slice(0, 80))) throw new Error(MAY_HAVE_GONE);
  // (one refused for good and sent again, its Retry: no longer failed on disk)
  if (b?.type === "send" && typeof b.cid === "string" && refusedRows.delete(b.cid.slice(0, 80))) saveHeld();
  if (b?.type === "send" && typeof b.chat === "string" && b.chat.startsWith("p:") && !compat.addrOf(b.chat)) {
    // (12d: asked again under its id, the first's answer, as any send's: never a second start nor a second message)
    const cid = typeof b.cid === "string" && b.cid ? b.cid.slice(0, 80) : null;
    return notSentAnswer(cid ? once(cid, () => startFresh(hub, b, compat)) : startFresh(hub, b, compat));
  }
  if (b?.type === "send" && typeof b.chat === "string" && b.chat.startsWith("p:")) {
    // a space's Assistant that ended (killed, crashed, exited: SHEP-297): the message starts it again and goes to it,
    // once (the same id asked again gets the same answer: send-once.ts), never to the finished terminal
    const old = compat.addrOf(b.chat)!;
    // SHEP-324: one whose agent exited and left a plain shell (herdr-core lost it, or it quit) is ended too: the words
    // would run there as a shell command
    if (!old.startsWith("log:") && (hub.terminals.get(old)?.state !== "live" || (await hub.front?.(old)) === "shell")) {
      const cid = typeof b.cid === "string" && b.cid ? b.cid.slice(0, 80) : null;
      return notSentAnswer(cid ? once(cid, () => sendToEnded(hub, b, compat, old)) : sendToEnded(hub, b, compat, old));
    }
  }
  if (b?.type === "send" && typeof b.chat === "string" && b.chat.endsWith("/worker")) {
    // a reply typed into a task whose agent is gone (Done, or stopped): shepherdr-task starts its agent again in the same
    // thread with the reply, and the task goes back to Working
    const t = compat.taskOf(b.chat.split("/")[0]), a = compat.addrOf(b.chat);
    // (SHEP-324: a plain shell left where its agent was counts as gone: never typed into)
    if (t && (!a || a.startsWith("log:") || hub.terminals.get(a)?.state !== "live" || (await hub.front?.(a)) === "shell")) {
      const text = str(b.text ?? "", 100_000).trim();
      if (!text) throw new Error("Nothing to send.");
      const files = Array.isArray(b.attachments) ? b.attachments.filter((x: unknown) => typeof x === "string").slice(0, 50) : [];
      // dmalis/shepherdr#51: a reply (a tapped suggested reply is one) keeps its reply-to line here too
      const q = quoteOf(b, compat, a ? compat.reader?.(a) : null);
      const words = messageBody({ text, quote: q.quote, tags: q.tags, task: q.quoteTask });
      const cid = typeof b.cid === "string" && b.cid ? b.cid.slice(0, 80) : null;
      const body = [words, ...files].join("\n\n");
      // 12d (switch Conversations and marks): recorded before its agent starts, Waiting (starting) meanwhile
      const go = () => sends.starting(b.chat, cid ?? undefined, body, async () => {
        const r = await task(["reply", t.ref, body], t.folder, t.machine);
        let out: any = null;
        try { out = JSON.parse(r.stdout); } catch {}
        if (r.code !== 0 || out?.error) {
          const e = new Error(out?.error || r.stderr.trim().split("\n").pop() || "Its agent didn't start.");
          // 12e: here, shepherdr-task said no; on another machine a lost link may have started it there (link.py)
          // (12e's final check: and here, one that reached its agent before its task list's save failed: went)
          throw t.machine || out?.went ? maybeGoneOf(e) : notSentOf(e);
        }
        return { ok: true, started: true, at: Date.now() };
      });
      // dmalis/shepherdr#741: the same send asked again (a reload, Retry, its worker gone since it went in) is the same
      // one: its kept answer, never a second reply (which would start its agent again, and carry on past a newer Stop)
      return notSentAnswer(cid ? once(cid, go) : go());
    }
  }
  if (b?.type === "send" && typeof b.chat === "string") {
    // what it replies to (the message by its id) and the tasks it mentions
    const a = chat(b.chat), r = compat.reader?.(a);
    b = { ...b, addr: a, ...quoteOf(b, compat, r) };
  }
  else if (b?.type === "stop" && typeof b.chat === "string" && compat.taskOf(b.chat.split("/")[0])) {
    // Stop on a task pauses its agent, like pressing Esc: it drops what it was doing and waits. shepherdr-task records
    // that the person stopped it ("Stopped by you"); the next message carries on from there.
    const t = compat.taskOf(b.chat.split("/")[0])!;
    const error = failed(await task(["stop", t.ref], t.folder, t.machine), "It didn't stop.");
    return error ? { ok: false, error } : { ok: true };
  }
  else if (b?.type === "stop" && typeof b.chat === "string") b = { ...b, addr: chat(b.chat) };
  else if (b?.type === "stop-job" && typeof b.chat === "string" && typeof b.job === "string") {
    // Stop on a background shell or watcher (core/bg-jobs.js): its processes end; its CLI then tells the agent
    const r = compat.reader?.(chat(b.chat));
    if (!r || !b.job.startsWith("b:") || !(await r.stopJob(b.job.slice(2)))) throw new Error("It isn't running any more.");
    return { ok: true };
  }
  else if ((b?.type === "close" || b?.type === "delete" || b?.type === "archive" || b?.type === "reopen" || b?.type === "follow-up" || b?.type === "task-resume" || b?.type === "schedule" || b?.type === "task-start" || b?.type === "task-move" || b?.type === "task-rename" || b?.type === "task-urgent" || b?.type === "task-handup-settled" || b?.type === "task-queue-checked" || b?.type === "task-decide" || b?.type === "task-land" || b?.type === "task-review-more" || b?.type === "task-reviewer-retry" || b?.type === "task-override") && typeof b.chat === "string") {
    // a task's row menu: its chat key is "<task>/worker" (or 2.1's "/Agent")
    const t = compat.taskOf(b.chat.split("/")[0]);
    if (!t) throw new Error("That task isn't here any more.");
    b = { ...b, ref: t.ref, folder: t.folder, machine: t.machine };
  }
  else if ((b?.type === "evidence" || b?.type === "accept") && typeof b.task === "string") {
    const t = compat.taskOf(b.task);
    if (!t) throw new Error("That task isn't here any more.");
    b = { ...b, ref: t.ref, folder: t.folder, machine: t.machine };
  }
  else if (b?.type === "read" && b.chats && typeof b.chats === "object") {
    for (const key of Object.keys(b.chats).slice(0, 20)) { const a = compat.addrOf(key); if (a) await act(hub, { type: "read", addr: a }, compat); }
    return { ok: true };
  }
  // a call started or ended on the page: its audio goes over /api/voice; nothing to keep here
  if (b?.type === "call") return { ok: true };
  // the trust card's tip copied: not shown again for that repo (service/trust-tip.ts)
  if (b?.type === "trust-tip") return tipCopied(compat.shared, b);
  if (b?.type === "artifact-delete" && typeof b.artifact === "string") {
    // an artifact deleted from its ⋯, as shepherdr-artifact rm (it and its versions)
    if (!/^\w[\w.-]{0,119}$/.test(b.artifact)) throw new Error("Not an artifact.");
    const r = await run([ownCommand("shepherdr-artifact"), "rm", "--json", "--", b.artifact]);
    if (r.code !== 0) return { ok: false, error: (r.stderr || r.stdout).trim().split("\n").pop() || "It wasn't deleted." };
    return { ok: true };
  }
  if ((b?.type === "artifact-send" || b?.type === "artifact-note" || b?.type === "artifact-say") && typeof b.artifact === "string" && compat.artifacts) {
    // a recipe's answer or a note on one of its blocks: to the agent that keeps the artifact
    const text = str(b.text ?? b.note, 4000).trim();
    if (!text) throw new Error("Nothing to send.");
    return compat.artifacts.say(str(b.artifact, 100), Number(b.v) || 1, text, typeof b.target === "string" ? b.target.slice(0, 300) : undefined);
  }
  switch (b?.type) {
    case "send": {
      // one page's send asked again (its answer lost on the way, a reload, Retry): the same one, never twice
      const cid = typeof b.cid === "string" && b.cid ? b.cid.slice(0, 80) : null;
      // dmalis/shepherdr#741: the person wrote to a task's worker from its chat: carries a stopped task's review on.
      // Labelled when it is sent, inside once(): a replay of the same send (its kept answer) never labels it again
      const said = async <T,>(r: T) => (toWorker(b, compat) && (r as any)?.ok ? saidTo(addr(b.addr)).then(() => r) : r);
      if (!cid) return said(await sendNow(hub, b, compat));
      // still waiting here (its first answer long gone): the same one, never a second
      const w = held.find((x) => x.cid === cid);
      if (w) return { ok: true, waiting: true, waitsFor: w.answer ? WAITS_ANSWER : "turn", ...(w.dialog ? { dialogSince: w.dialog } : {}) };
      // dmalis/shepherdr#731: out of the held line and going in right now (a Retry meanwhile): that one, never a second
      if (onItsWay.has(cid)) return { ok: true, waiting: true, waitsFor: "turn" };
      // layer 12c: refused before anything was typed (Delivery's record refused it): said so, never kept as its answer
      // (once keeps no failure), so Send again under the same id tries afresh
      return notSentAnswer(once(cid, async (again) => (typeof b.was === "string" && arrived(b, compat)) || said(await sendNow(hub, b, compat, again))));
    }
    case "unsent": {
      // #965: Send again or Discard on the developer's words left in an agent's box (box-watch.ts)
      const w = boxWatch.get(str(b.cid ?? "", 80));
      if (!w || (typeof b.chat === "string" && compat.addrOf(b.chat) !== w.addr)) throw new Error(GONE_WORDS);
      if (b.do === "discard") { await boxWatch.discard(w.cid); return { ok: true }; }
      if (b.do !== "again") throw new Error("Send again or Discard.");
      if (asking(hub, compat, w.addr)) throw new Error(ASKS);
      if ((await boxWatch.again(w.cid)) === "entered") return { ok: true };
      // its box no longer holds it: typed afresh, the same message, watched again from now
      const r: any = await sendFromChat(typeIo(hub, compat, w.addr, w.cid), w.addr, w.kind, w.body);
      if (r.code !== 0) throw new Error(r.asking ? ASKS : r.boxed ? "Another message of yours is still in its box. Send or discard it first." : refusal(r).message);
      watchBox(w.addr, w.kind, w.cid, w.body, w.text, w.at);
      void sends.move(w.cid, "typed");
      return { ok: true };
    }
    case "stop": {
      const r = await hc(["interrupt", addr(b.addr)]);
      return { ok: r.code === 0 };
    }
    case "read": {
      const a = addr(b.addr), t: any = hub.terminals.get(a);
      if (!t || t.labels?.["shepherdr.role"] !== "coordinator" || !(t.turn > 0)) return { ok: true };
      const r = await hc(["label", a, `${READ}=${t.turn}`]);
      return { ok: r.code === 0 };
    }
    case "evidence": {
      const { ref, folder, machine } = taskOf(b);
      const r = await task(["show", ref, "--evidence"], folder, machine);
      if (r.code !== 0) throw new Error(r.stderr.trim() || "shepherdr-task show failed");
      return JSON.parse(r.stdout);
    }
    case "accept": {
      const { ref, folder, machine } = taskOf(b);
      // dmalis/shepherdr#616: the pair its card showed held for a vision change, merged only while GitHub shows it
      // dmalis/shepherdr#730: an On hold card's Merge anyway: only the commit it showed held, never a newer hand-in
      const held = typeof b.onHold === "string" && /^[0-9a-f]{7,40}$/.test(b.onHold) ? ["--on-hold", b.onHold,
        // layer 8: and the hold it showed (when it was placed): a hold replaced since at the same commit is refused
        ...(Number.isSafeInteger(b.onHoldAt) && b.onHoldAt > 0 ? ["--on-hold-at", String(b.onHoldAt)] : [])] : [];
      // dmalis/shepherdr#882: the approval record its card showed (commit, into): refused, nothing accepted, when it isn't the task's now
      const r = await task(["accept", ref, ...visionPairArgs(b), ...cardArgs(b), ...held], folder, machine);
      let out: any = null;
      try { out = JSON.parse(r.stdout); } catch {}
      if (r.code !== 0 || out?.error) throw new Error(out?.error || r.stderr.trim() || "shepherdr-task accept failed");
      return out ?? { ok: true };
    }
    case "person-ask": return answerAsk(b, task);
    case "need-clear": {
      // layer 11b: Leave it on a command the guard held for the developer, its row cleared where it was raised
      // ("<machine>/<id>" for another machine's); only such a row, and only from here, the developer's own side. Its
      // I ran it (ran) closes it as answered instead
      const m = /^(?:([^/]+)\/)?(prompt:[^/]{1,200})$/.exec(typeof b.id === "string" ? b.id : "");
      if (!m) throw new Error("That isn't a held command.");
      const r = await run([ownCommand("shepherdr-task"), ...(m[1] ? ["--on", m[1]] : []), "alert", "--clear", m[2], ...(b.ran === true ? ["--ran"] : []), "--json"]);
      if (r.code !== 0) throw new Error(r.stderr.trim().split("\n").pop() || "It wasn't cleared.");
      return { ok: true };
    }
    case "task-resume": {
      // an ended task's Resume: shepherdr-task starts its agent again on its session
      const { ref, folder, machine } = taskOf(b);
      const r = await task(["resume", ref], folder, machine);
      let out: any = null;
      try { out = JSON.parse(r.stdout); } catch {}
      if (r.code !== 0 || out?.error || !out?.terminal) throw new Error(out?.error || r.stderr.trim().split("\n").pop() || "Its agent didn't start.");
      return { ok: true, terminal: out.terminal };
    }
    // a task's Start later (SHEP-38): shepherdr-task schedules it, takes that back, or starts it now; its words refused come back
    case "schedule": {
      const { ref, folder, machine } = taskOf(b);
      const args = b.now ? ["start", ref, "--now"] : b.off ? ["edit", ref, "--at", ""]
        : typeof b.in === "string" ? ["edit", ref, "--in", str(b.in, 80)] : ["edit", ref, "--at", str(b.at, 80)];
      const r = await task(args, folder, machine);
      let out: any = null;
      try { out = JSON.parse(r.stdout); } catch {}
      if (r.code !== 0 || out?.error) return { ok: false, error: out?.error || r.stderr.trim().split("\n").pop() || "shepherdr-task refused it." };
      return { ok: true, why: out?.why ?? null };
    }
    // the person's own calls on a task, as shepherdr-task makes them: done, removed, or back from the archive
    // Start task, from the dialog of one not started yet: on the agent picked there
    case "task-start": {
      const { ref, folder, machine } = taskOf(b);
      const p = b.agent && typeof b.agent === "object" ? b.agent : {};
      const word = (v: unknown) => (typeof v === "string" && /^[\w.\[\]:/-]{1,80}$/.test(v) ? v : null);
      const args = ["start", ref, ...(b.now === true ? ["--now"] : []), ...(word(p.agent) ? ["--agent", word(p.agent)!] : []), ...(word(p.model) ? ["--model", word(p.model)!] : []), ...(word(p.effort) ? ["--effort", word(p.effort)!] : []),
        ...(p.fast === "ultrafast" || typeof p.fast === "boolean" ? ["--speed", p.fast === "ultrafast" ? "ultrafast" : p.fast ? "fast" : "regular"] : []),
        ...(word(p.perm) ? ["--permission", word(p.perm)!] : []),
        // fork #219: its own Compact at, from the dialog's picker: a size, or 0 (the CLI's own, the picker's Default)
        // over one its settings give
        ...(word(p.agent) ? ["--compact", String(compactOf(p.compact) ?? 0)] : [])];
      const r = await task(args, folder, machine);
      return done(r, "It didn't start.");
    }
    case "task-rename": {
      const { ref, folder, machine } = taskOf(b);
      const r = await task(["edit", ref, "--title", str(b.name, 200).trim()], folder, machine);
      return done(r, "It wasn't renamed.");
    }
    // dmalis/shepherdr#119: Mark as urgent / Mark as not urgent, on the task's own machine (its list read again at once:
    // main.ts TASK_ACTS); shepherdr-task refuses a Done or archived one, with why
    case "task-urgent": {
      const { ref, folder, machine } = taskOf(b);
      if (typeof b.on !== "boolean") throw new Error("bad input");
      const r = await task(["edit", ref, "--urgent", ...(b.on ? [] : ["off"])], folder, machine);
      // a machine whose shepherdr-task is older than the mark: its argparse refuses the flag
      if (r.code !== 0 && /unrecognized arguments:.*--urgent/.test(r.stderr)) return { ok: false, error: `${machine ?? "This computer"} needs Shepherdr's update to mark tasks urgent.` };
      return done(r, (b.on ? "It wasn't marked." : "It wasn't unmarked."));
    }
    // fork Needs you 6b: the person picked a choice on a hand-up's card (its words went to Shepherdr's chat as theirs):
    // the hand-up is taken back on the task's own machine, so the wait is Shepherdr's again, quiet
    case "task-handup-settled": {
      const { ref, folder, machine } = taskOf(b);
      // --wait: only while it is that question (its lead); a newer one on the task stays handed up
      const r = await task(["alert", "--task", ref, "--settled", ...(typeof b.wait === "string" && b.wait ? ["--wait", b.wait.slice(0, 80)] : [])], folder, machine);
      return done(r, "It wasn't taken back.");
    }
    // dmalis/shepherdr#576: the person checked GitHub for an older record's earlier merge queue entry: its notice cleared
    case "task-queue-checked": {
      const { ref, folder, machine } = taskOf(b);
      const r = await task(["queue-checked", ref], folder, machine);
      return done(r, "It wasn't noted.");
    }
    // dmalis/shepherdr#617: a hand-up's choice Herdr does itself (its acts), as the person's answer to that wait: one
    // more review round, or Final check off for it. shepherdr-task runs with no terminal here, so it is the person's
    case "task-decide": {
      const { ref, folder, machine } = taskOf(b);
      const wait = str(b.wait, 80);
      if (!/^[0-9a-f]{6,32}$/.test(wait) || !["review_more", "final_check_off", "land_merge"].includes(b.act)) throw new Error("Not a choice this card offers.");
      // the answer's words are the choice's own (review_decide.CHOICES: no leading dash), placed before the --folder
      // and --json task() adds: an answer after "--" would swallow them. dmalis/shepherdr#730: Merge anyway (the
      // `ask` card of When review isn't fully green) is the person's landing answer, --land merge
      const words = b.act === "review_more" ? "Add a review round" : b.act === "land_merge" ? "Merge anyway" : "Turn Final check off for it";
      const flag = b.act === "review_more" ? ["--review-more"] : b.act === "land_merge" ? ["--land", "merge"] : ["--final-check", "off"];
      const r = await task(["answer", ref, "--wait", wait, ...flag, words], folder, machine);
      return done(r, "It didn't go through.");
    }
    // #883 (VISION promise 6): a landing decision whose Assistant isn't running, answered on its card by the person:
    // straight to the task's wait as `answer --land <how>`, never drafted to the stopped Assistant. shepherdr-task runs
    // with no terminal here, so it is the person's. The words go before the --folder and --json task() adds (as
    // task-decide's), a leading dash spaced off so they are never read as an option (the answer keeps them trimmed)
    case "task-land": {
      const { ref, folder, machine } = taskOf(b);
      const wait = str(b.wait, 80), how = str(b.how, 20);
      if (!/^[0-9a-f]{6,32}$/.test(wait) || !Object.hasOwn(LAND_HOWS, how)) throw new Error("Not a choice this card offers.");
      // again: the card's Retry of a choice saved already (its words are saved with it, so none go): shepherdr-task
      // judges it by the choice saved on the wait, a success for the same one and a refusal naming it for another
      const words = str(b.words ?? "", 1500).trim(), again = b.again === true;
      if (LAND_HOWS[how] && !words && !again) throw new Error(`Say ${LAND_HOWS[how]} first.`);
      const said = words || (LAND_HOWS[how] ? "" : "Merge");   // Merge, the one that takes no words, says so
      const error = failed(await task(["answer", ref, "--wait", wait, "--land", how, ...(said ? [` ${said}`] : [])], folder, machine), "It didn't go through.");
      if (error) return { ok: false, error };
      // its hand-up, if it was handed up, taken back on every task that question's own records hold (shepherdr-task
      // finds them: never a list read off Needs you, which shows a task under its own prompt instead), only while it
      // is that question (--wait: a newer one stays up). Not taken back: the card keeps its Retry (landing-answer.tsx)
      const left = failed(await task(["alert", "--task", ref, "--settled", "--wait", wait], folder, machine).catch(() => null), "");
      return left ? { ok: false, error: `Answered, but its question is still up: ${left}` } : { ok: true };
    }
    // dmalis/shepherdr#730: an On hold task's card, One more review round: the person's own round (review-more), as
    // their Accept would merge it. shepherdr-task runs with no terminal here, so it is the person's; from an agent's
    // terminal review-more refuses (overrides.kind: "agent")
    case "task-review-more": {
      const { ref, folder, machine } = taskOf(b);
      const r = await task(["review-more", ref], folder, machine);
      return done(r, "No round was added.");
    }
    // dmalis/shepherdr#775: a held reviewer's Try again: the person's own tap (review-retry), run with no terminal here,
    // so it is the person's; from an agent's terminal review-retry refuses (overrides.kind: "agent")
    case "task-reviewer-retry": {
      const { ref, folder, machine } = taskOf(b);
      const who = b.reviewer == null ? "" : str(b.reviewer, 20);
      if (who && !/^[a-z][a-z0-9-]{0,19}$/.test(who)) throw new Error("Not a reviewer of this task.");
      const r = await task(["review-retry", ref, ...(who ? ["--reviewer", who] : [])], folder, machine);
      return done(r, "It wasn't started.");
    }
    // dmalis/shepherdr#617: the person's yes or no to a change an agent asked for on a task (shepherdr-task override)
    case "task-override": {
      const { ref, folder, machine } = taskOf(b);
      const id = str(b.request, 40);
      if (!/^[0-9a-f]{6,32}$/.test(id) || typeof b.yes !== "boolean") throw new Error("Not a request on this task.");
      const r = await task(["override", ref, "--request", id, b.yes ? "--yes" : "--no"], folder, machine);
      return done(r, "It didn't go through.");
    }
    // Move to another space: only before the task has started, and on the same machine
    case "task-move": {
      const { ref, folder, machine } = taskOf(b);
      const to = compat.spaceOf(str(b.place, 200));
      if (!to) throw new Error("That space isn't here any more.");
      if ((to.machine ?? null) !== (machine ?? null)) return { ok: false, error: "A task can move to a space on the same machine. For another machine, ask in that space's chat to add it there." };
      const bare = to.id.slice(to.id.lastIndexOf("/") + 1);
      const r = await task(["edit", ref, "--space", bare, ...(to.folder !== folder ? ["--move-to", to.folder] : [])], folder, machine);
      return done(r, "It didn't move.");
    }
    case "close": case "delete": case "archive": case "reopen": {
      const { ref, folder, machine } = taskOf(b);
      // archiving takes it out of the list without deleting it; Mark as done from the menu closes it without merging
      const r = await task([b.type === "close" ? "done" : b.type === "delete" ? "rm" : b.type === "reopen" ? "reopen" : b.on === false ? "unarchive" : "archive", ref], folder, machine);
      return done(r, "shepherdr-task refused it.");
    }
    // the Feedback page's own calls (friction loop #94): Not now, Never, Undo, the box's report (service/feedback.ts)
    case "feedback": return feedback.act(b);
    case "follow-up": {
      // dmalis/shepherdr#48: a merged task's commits after its merge, carried by a new task from its base
      const { ref, folder, machine } = taskOf(b);
      const r = await task(["follow-up", ref], folder, machine);
      return done(r, "The follow-up didn't start.");
    }
  }
  // an action this service doesn't answer (yet): said plainly
  throw new Error("Shepherdr can't do that yet.");
}
