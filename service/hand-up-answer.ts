// A hand-up's one answer (dmalis/shepherdr#731): the person's pick on a hand-up's card, claimed here once per hand-up
// (keyed by its own id, its lead wait's) before anything goes, so every task the question holds gets the same answer:
// the first pick that reached the service wins, and a later, different one is refused with what won. The claim is kept
// on disk with what became of it (on its way, waiting its turn at Shepherdr, in, not sent), so its Retry stays on the
// card, and in the task when Shepherdr takes the hand-up back or rewords it meanwhile, until the answer is confirmed.
// One record here, no second copy in the browser: every page shows the snapshot's `handUpAnswers`.
// A choice goes as before: words to Shepherdr's chat as the person's own (by one send id per answer, so a Retry never
// sends it twice: send-once.ts), or a choice Herdr does itself on each task's wait (#617), then the hand-up taken back
// on each task it holds.
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { DATA } from "./paths.ts";
import { save } from "./saves.ts";
import { ANSWER_KEEP } from "./send-once.ts";
import { answerText, lostWords, retryable, type HandUpAnswer, type HandUpAnswerState } from "../web/shared/hand-up-answer.ts";

/** a confirmed answer is kept a day (its hand-up asked again after it is answered anew); one that isn't confirmed is
 *  kept until it is, or the person drops it: a month at most, as long as its send id's receipt (send-once.ts) */
const KEEP = 24 * 60 * 60_000;
const FILE = () => join(process.env.SHEPHERDR_DATA || DATA, "hand-up-answers.json");

/** an open hand-up as the last build saw it */
type Open = { lead: string; at: number; what: string; choices: string[]; acts: Record<string, string>; tasks: string[]; waits: Record<string, string>; names: Record<string, string>; chat: string | null };

/** a hand-up's answer as kept here */
type Rec = {
  lead: string; what: string; choice: string; text: string; tasks: string[];
  /** each task's own wait (the lead is the first task's) */
  waits: Record<string, string>;
  /** Shepherdr's chat in the question's space; none for a choice Herdr does itself */
  chat: string | null;
  /** the task whose card it was picked on: the message's reply-to task */
  replyTask: string;
  /** a choice Herdr does itself (HandUp.acts) */
  act?: string;
  /** its one send id: a Retry goes under it, so a send that went in never goes again */
  cid: string;
  at: number;
  state: HandUpAnswerState;
  error?: string;
  /** the tasks a choice Herdr does is done on already: a Retry does only the rest */
  done: string[];
  /** the tasks a choice Herdr does was asked of and didn't say no: only there is "answered already" this answer's own */
  tried?: string[];
  /** the tasks' names when it was claimed, to say which one stopped it */
  names?: Record<string, string>;
  /** it may have reached Shepherdr or a task (it went, waited its turn, or its outcome isn't known): a different pick
   *  can't take its place, which it can of one that surely went nowhere */
  reached?: true;
  /** when it was confirmed (ms) */
  wentAt?: number;
};

/** the service's act(): throws, or { ok: false, error } */
export type Run = (b: Record<string, unknown>) => Promise<any>;
/** what the service knows of a send by its id (actions.ts sendState) */
export type SendState = (cid: string) => { state?: string; error?: string };

let recs: Map<string, Rec> | null = null;
let open = new Map<string, Open>();
/** the last build's sendState, to check a send id before anything goes again */
let known: SendState = () => ({ state: "unknown" });
/** the answers going now, by lead: a second ask meanwhile gets the same */
const driving = new Map<string, Promise<void>>();
/** told when a claim changes, so the pages see it now (main: the model's rebuild) */
let changed: () => void = () => {};
export function onChange(f: () => void) { changed = f; }

function load(): Map<string, Rec> {
  if (recs) return recs;
  recs = new Map();
  try {
    if (existsSync(FILE())) for (const r of JSON.parse(readFileSync(FILE(), "utf8")) as Rec[]) {
      if (!r?.lead || old(r)) continue;
      // one that was going when the service stopped: it may or may not have gone (the next build checks its receipt)
      if (r.state === "sending") { r.state = "unknown"; r.reached = true; }
      recs.set(r.lead, r);
    }
  } catch {}
  return recs;
}
// dmalis/shepherdr#599: confirmed on disk, a failure shown in the warnings line
const persist = () => save("hand-up-answers", "Hand-up answers", FILE(), JSON.stringify([...load().values()]), 0o600);

const old = (r: Rec) => (r.state === "went" ? Date.now() - (r.wentAt ?? r.at) > KEEP : Date.now() - r.at > ANSWER_KEEP);

/** an answer in words to Shepherdr's chat, waiting its turn or not known after a restart: what its send id's receipt
 *  says became of it (it went in, or it couldn't go), so a Retry never sends what went in */
function reconcile(r: Rec): boolean {
  if (r.act || r.state === "went" || r.state === "sending" || driving.has(r.lead)) return false;
  const s = known(r.cid);
  if (s.state === "went") { r.state = "went"; r.wentAt = Date.now(); delete r.error; return true; }
  // still in the held line, or going in right now: that send is this answer, so a Retry waits for it and sends nothing
  if (s.state === "waiting" || s.state === "sending") {
    if (r.state === "waiting") return false;
    r.state = "waiting"; r.reached = true; delete r.error;
    return true;
  }
  if (r.state === "failed") return false;
  if (s.state === "failed") { r.state = "failed"; r.error = short(s.error); return true; }
  // held for its turn in memory only: after a restart, or once dropped, it is no longer there, so it may go again
  if (r.state === "waiting" && s.state === "unknown") { r.state = "unknown"; return true; }
  return false;
}

const short = (e: unknown) => {
  const s = (e instanceof Error ? e.message : String(e ?? "")).replace(/\s+/g, " ").trim();
  return (s.length > 200 ? `${s.slice(0, 197)}…` : s) || "That did not work.";
};

/** Each build (service/main.ts, after the open actions are worked out): the open hand-ups, to check a pick against, and
 *  every kept answer on the snapshot (`handUpAnswers`). An answer that was confirmed before its hand-up was asked again
 *  holds it no more: the new ask is answered anew. */
export function stamp(snap: any, sendState: SendState) {
  const now = new Map<string, Open>();
  for (const a of snap?.attention?.actions ?? []) {
    const u = a?.up === "asked" ? a.handUp : null;
    if (!u?.lead) continue;
    const tasks: string[] = a.tasks?.length ? a.tasks : a.task ? [a.task] : [];
    const task = (id: string) => (snap.tasks ?? []).find((t: any) => t.id === id);
    const waits = Object.fromEntries(tasks.map((id) => [id, task(id)?.wait?.id ?? u.lead]));
    const names = Object.fromEntries(tasks.map((id) => [id, task(id)?.name ?? id]));
    now.set(u.lead, { lead: u.lead, at: u.at ?? 0, what: u.what ?? "", choices: u.choices ?? [], acts: u.acts ?? {}, tasks, waits, names,
      chat: (snap.places ?? []).find((p: any) => p.id === a.place)?.chat ?? null });
  }
  open = now;
  known = sendState;
  const d = load();
  let dirty = false;
  for (const [lead, r] of d) {
    const o = open.get(lead);
    if (old(r) || (o && r.wentAt && o.at > r.wentAt)) { d.delete(lead); dirty = true; continue; }
    // one waiting its turn at Shepherdr, or not known after a restart: what became of it since
    if (reconcile(r)) dirty = true;
  }
  if (dirty) persist();
  snap.handUpAnswers = [...d.values()].map(shown);
}

const shown = (r: Rec): HandUpAnswer => ({ lead: r.lead, what: r.what, choice: r.choice, tasks: r.tasks, at: r.at,
  state: driving.has(r.lead) ? "sending" : r.state, ...(r.act ? { does: true as const } : {}), ...(r.state === "failed" && r.error ? { error: r.error } : {}) });

/** an answer that surely went nowhere (refused before it reached Shepherdr or any task): a different pick may take its
 *  place, the first confirmed one wins */
const nowhere = (r: Rec) => r.state === "failed" && !r.reached && !r.done.length && !r.tried?.length && !driving.has(r.lead);

/** The person picked `choice` on hand-up `lead` (from the card of `task`), or pressed its Retry. The first pick claims the
 *  hand-up for every task it holds; the same pick again goes again only while it isn't confirmed (failed, or unknown
 *  after a restart), under the same send id; another pick is refused with what won, unless the first surely went
 *  nowhere. A pick of a question taken back before the service had it (the page's request was lost on its way) goes as
 *  the page saw it (`what`, `tasks`, `chat`): words to Shepherdr's chat, never a decision on a wait that is over. */
export async function pick(b: { lead?: unknown; choice?: unknown; task?: unknown; what?: unknown; tasks?: unknown; chat?: unknown; asked?: unknown }, run: Run): Promise<{ ok: true; state: HandUpAnswerState; tasks: string[] } | { ok: false; error: string; won?: string }> {
  const lead = typeof b.lead === "string" ? b.lead.slice(0, 80) : "", choice = typeof b.choice === "string" ? b.choice.slice(0, 400) : "";
  if (!lead || !choice) throw new Error("Not a choice this card offers.");
  const d = load();
  let r = d.get(lead);
  if (r && r.choice !== choice) {
    if (!nowhere(r)) return { ok: false, error: lostWords(choice, r.choice), won: r.choice };
    d.delete(lead);
    r = undefined;
  }
  if (!r) {
    const o = open.get(lead) ?? asSeen(lead, b);
    if (!o) return { ok: false, error: "That question was taken back meanwhile: nothing was sent." };
    if (!o.choices.includes(choice)) return { ok: false, error: "That isn’t one of this question’s answers any more." };
    const act = o.acts[choice];
    if (!act && !o.chat) return { ok: false, error: "Shepherdr’s chat for this space isn’t here any more. Reply in the task instead." };
    const task = typeof b.task === "string" && o.tasks.includes(b.task) ? b.task : o.tasks[0] ?? "";
    // claimed, on disk, before anything goes: a second pick from now on is refused
    r = { lead, what: o.what, choice, text: answerText(o.what, choice), tasks: o.tasks, waits: o.waits, names: o.names, chat: act ? null : o.chat, replyTask: task,
      ...(act ? { act } : {}), cid: cidOf(lead, o.at, choice), at: Date.now(), state: "sending", done: [] };
    d.set(lead, r);
    persist();
  } else if (!driving.has(lead)) {
    // what its receipt says first: one that went in is in, never sent again
    if (reconcile(r)) { persist(); changed(); }
    if (!retryable(r)) return { ok: true, state: r.state, tasks: r.tasks };
  }
  await (driving.get(lead) ?? drive(r, run));
  return { ok: true, state: r.state, tasks: r.tasks };
}

/** an answer's one send id: the same for the same pick on the same ask (`asked`, the hand-up's own time), so a claim
 *  made again after the first one expired, or was lost, goes under the first one's id, and its kept receipt (send-once,
 *  as long as a claim) stops it from going twice. A re-ask is a new ask, so its answer gets an id of its own */
const cidOf = (lead: string, asked: number, choice: string) =>
  `hu-${lead.slice(0, 50)}-${createHash("sha256").update(`${asked}\n${choice}`).digest("hex").slice(0, 16)}`;

/** a hand-up the service no longer has, as the page that picked on it saw it: only words to Shepherdr's chat (a choice
 *  Herdr does is a decision on a wait, and a wait that is over takes none) */
function asSeen(lead: string, b: { choice?: unknown; what?: unknown; tasks?: unknown; chat?: unknown; asked?: unknown }): Open | null {
  const chat = typeof b.chat === "string" && b.chat.startsWith("p:") ? b.chat.slice(0, 200) : "";
  const what = typeof b.what === "string" ? b.what.slice(0, 1000) : "";
  const tasks = Array.isArray(b.tasks) ? b.tasks.filter((t): t is string => typeof t === "string" && !!t).map((t) => t.slice(0, 80)).slice(0, 50) : [];
  if (!chat || !what || !tasks.length || typeof b.choice !== "string") return null;
  return { lead, at: typeof b.asked === "number" && Number.isFinite(b.asked) ? b.asked : 0, what, choices: [b.choice.slice(0, 400)], acts: {}, tasks, waits: {}, names: {}, chat };
}

function drive(r: Rec, run: Run): Promise<void> {
  const p = (async () => {
    r.state = "sending";
    delete r.error;
    persist();
    changed();
    try {
      if (r.act) {
        // dmalis/shepherdr#617: the choice Herdr does itself, on each task's own wait. Every task it hasn't been asked of
        // yet must still wait on this question, or nothing goes: never one decision on one task and another elsewhere
        const name = (id: string) => r.names?.[id] ?? open.get(r.lead)?.names[id] ?? id;
        const rest = r.tasks.filter((id) => !r.done.includes(id));
        const before = new Set(r.tried ?? []);
        const gone = rest.filter((id) => !before.has(id) && !open.get(r.lead)?.tasks.includes(id));
        if (gone.length) throw new Error(`${gone.map(name).join(", ")} isn’t waiting on this question any more: nothing more was done. Answer in the task instead.`);
        for (const id of rest) {
          // asked of it, on disk first: a lost reply leaves it tried, so its "answered already" is this answer's own
          r.tried = [...before, ...(r.tried ?? []), id].filter((x, i, a) => a.indexOf(x) === i);
          persist();
          const out = await run({ type: "task-decide", chat: `${id}/worker`, wait: r.waits[id] ?? r.lead, act: r.act }).catch((e) => ({ ok: false, error: short(e), lost: true }));
          if (out?.ok === false) {
            const already = /answered already/i.test(out.error ?? "");
            // answered already, and never asked of before this try: answered some other way, so this answer stops
            if (already && !before.has(id)) {
              r.tried = r.tried.filter((x) => x !== id);
              throw new Error(`${name(id)} was answered another way meanwhile, so “${r.choice}” wasn’t done there or on the rest. Check each task.`);
            }
            if (!already) {
              // a plain no: it didn't reach that task (a reply that never came may have)
              if (!out.lost && !before.has(id)) r.tried = r.tried.filter((x) => x !== id);
              throw new Error(out.error || "It didn’t go through.");
            }
          }
          r.done.push(id);
          persist();
        }
      } else {
        const out = await run({ type: "send", chat: r.chat, text: r.text, replyTask: r.replyTask, human: true, cid: r.cid })
          .catch((e) => { r.reached = true; throw e; });
        // a plain no: it went nowhere, and another pick may take its place
        if (out?.ok === false) throw new Error(out.error || "That did not work.");
        r.reached = true;
        // it waits its turn: Shepherdr takes the hand-up back once it has it (templates/assistant.md)
        if (out?.waiting) { r.state = "waiting"; persist(); return; }
      }
      r.state = "went";
      r.wentAt = Date.now();
      persist();
      // taken back on every task it holds, and only while it is this question (its lead): a newer one stays handed up.
      // One that isn't taken back stays up, showing this answer, until Shepherdr takes it back itself
      for (const id of r.tasks) await run({ type: "task-handup-settled", chat: `${id}/worker`, wait: r.lead }).catch(() => null);
    } catch (e) {
      r.state = "failed";
      r.error = short(e);
      persist();
    }
  })().finally(() => { driving.delete(r.lead); changed(); });
  driving.set(r.lead, p);
  return p;
}

/** Don't send: the person drops an answer that isn't confirmed (its hand-up is gone, or they'd rather answer in chat) */
export function drop(b: { lead?: unknown }): { ok: true } | { ok: false; error: string } {
  const lead = typeof b.lead === "string" ? b.lead.slice(0, 80) : "";
  const r = load().get(lead);
  if (!r) return { ok: true };
  if (driving.has(lead) || !retryable(r)) return { ok: false, error: "It’s on its way already." };
  load().delete(lead);
  persist();
  changed();
  return { ok: true };
}

/** tests: a service restart (read from disk again); wipe: and nothing kept */
export function forget(wipe = false) {
  if (wipe) { recs = new Map(); persist(); }
  recs = null;
  open = new Map();
  driving.clear();
}
