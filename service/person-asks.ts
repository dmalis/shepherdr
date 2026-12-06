// Asking the person never stops the Assistant answering its tasks (dmalis/shepherdr#756): the Assistants' own open
// questions (shepherdr-task alert --ask, shepherdr_task/person_ask.py), read from each task list's "person_asks" as
// the model reads its schedules, into the snapshot's personAsks (web/shared/person-asks.ts shows them under Needs you).
// Its answer goes back by the person-ask action (service/actions.ts), which runs shepherdr-task ask-answer where the
// list lives.
import { declaredRow, valueWords } from "../web/shared/settings-schema.ts";
import type { PersonAsk, SettingAsk } from "../web/shared/types.ts";
import * as T from "../core/toasts.js";
import { notifies } from "../web/shared/alerts.ts";
import { actionUrl } from "../web/shared/action-link.ts";
import type { Action } from "../web/shared/attention.ts";
import { settingAct, settingAnswer } from "../web/shared/person-asks.ts";
import type { Expect } from "./settings-safe.ts";

const MAX_CHOICES = 4;
const str = (v: unknown) => (typeof v === "string" ? v.trim() : "");
const ms = (v: unknown) => (typeof v === "number" && Number.isFinite(v) && v > 0 ? v : 0);

/** where an ask's answer is sent: its list's folder and machine, and its own id there; a setting request's setting (#928) */
export interface AskWhere { folder: string; machine: string | null; ask: string; setting?: SettingAsk; accepts?: true }

/** each list's open asks, as the snapshot's (another machine's id and place carry its name), and where each one's
 *  answer goes, by its id */
export function personAsksOf(lists: any[]): { asks: PersonAsk[]; where: Map<string, AskWhere> } {
  const asks: PersonAsk[] = [], where = new Map<string, AskWhere>();
  for (const l of lists ?? []) {
    const machine: string | null = l?.machine ?? null, folder = str(l?.folder);
    if (!folder || !Array.isArray(l?.person_asks)) continue;
    for (const x of l.person_asks) {
      // an answer whose delivery isn't confirmed (told: false) shows as sent until its Assistant has it: held for a
      // busy one (queued), or kept until one runs there
      const untold = !!x && typeof x === "object" && x.answered?.told === false && !x.withdrawn;
      if (!x || typeof x !== "object" || ((x.answered || x.withdrawn) && !untold)) continue;
      const own = str(x.id), q = str(x.q), space = str(x.space), at = ms(x.at);
      if (!own || !q || !space || !at) continue;
      const id = machine ? `${machine}:${own}` : own;
      const choices = (Array.isArray(x.choices) ? x.choices : []).map(str).filter(Boolean).slice(0, MAX_CHOICES);
      asks.push({ id, q, place: machine ? `${machine}/${space}` : space, at,
        ...(str(x.why) ? { why: str(x.why) } : {}),
        ...(choices.length ? { choices } : {}),
        ...(ms(x.asked_again) ? { again: ms(x.asked_again) } : {}),
        // layer 10d part 6 (Feedback ba8f231713): a Ready task's Accept it offers, by title only: the tap sends the card,
        // and shepherdr-task runs the Accept bound to the record it kept (person_ask.accepts_of)
        ...(x.accepts && typeof x.accepts === "object" && str(x.accepts.task) ? { accepts: { title: str(x.accepts.title) || str(x.accepts.task) } } : {}),
        // #928: a setting request, its setting in its Settings row's words (one shepherdr-task doesn't ask for stays a plain question)
        ...((s) => (s ? { setting: s } : {}))(x.setting ? settingAskOf(x.setting, folder, machine) : undefined),
        ...(untold ? { sent: { at: ms(x.answered.at) || at, text: str(x.answered.text).slice(0, 2000),
          ...(x.answered.queued && typeof x.answered.queued === "object" ? { waiting: true as const } : {}),
          ...(ms(x.answered.retrying) ? { retrying: true as const } : {}) } } : {}) });
      const { setting, accepts } = asks[asks.length - 1]!;
      where.set(id, { folder, machine, ask: own, ...(setting ? { setting } : {}), ...(accepts ? { accepts: true as const } : {}) });
    }
  }
  return { asks: asks.sort((a, b) => a.at - b.at), where };
}

// #928: a setting request's setting, in its Settings row's words (the declaration's adapter, settings-schema.ts). These are the keys
// shepherdr-task asks for (person_ask.py SETTABLE): the ones Settings' own write sets (the card's Set).
export const SETTABLE = ["tasks.review_rounds", "tasks.must_fix", "tasks.merge", "tasks.decides", "tasks.proof", "tasks.review_not_green", "tasks.ban_risk", "tasks.land_up_to_date"] as const;

const scalar = (v: unknown): v is string | number | boolean => typeof v === "string" || typeof v === "boolean" || (typeof v === "number" && Number.isFinite(v));

/** a list's saved `setting` as the snapshot's, or undefined when it isn't one shepherdr-task asks for (kept as a plain
 *  question then: nothing that needs the developer is dropped) */
export function settingAskOf(raw: unknown, folder: string, machine: string | null): SettingAsk | undefined {
  const s = raw && typeof raw === "object" ? raw as Record<string, unknown> : null;
  const row = s ? declaredRow(s.key) : undefined;
  if (!s || !row || !(SETTABLE as readonly string[]).includes(row.key) || !scalar(s.value) || !scalar(s.was)) return undefined;
  return { key: row.key, label: row.label, value: s.value, was: s.was, valueWords: valueWords(row.key, s.value), wasWords: valueWords(row.key, s.was),
    project: folder.replace(/\/+$/, "").split("/").pop() || folder, repo: machine ? `${machine}:${folder}` : folder };
}

/** where each open ask's answer goes, as last read (the model's build sets it, the person-ask action reads it) */
let last = new Map<string, AskWhere>();

/** the model's build: the open asks for the snapshot, keeping where each one's answer goes */
export function readAsks(lists: any[]): PersonAsk[] {
  const got = personAsksOf(lists);
  last = got.where;
  return got.asks;
}

/** where an open ask's answer goes, or null when it is not open any more (answered, withdrawn, or its list gone) */
export const askWhere = (id: string): AskWhere | null => last.get(id) ?? null;

/** each open ask's push alert (service/push.ts alertsOf), "#space · Needs you" with the question, waiting until it is
 *  answered: an Assistant's, so its space's Notify decides whether a device gets it (Off keeps it in the bell, quiet),
 *  and one from a machine that can't be read now stays quiet, as every other action's */
export function askAlerts(snap: any, mine: Action[]) {
  const out = new Map<string, Record<string, unknown>>();
  for (const a of mine) if (a.kind === "ask" && a.personAsk) {
    const name = snap.places?.find((p: any) => p.id === a.place)?.name;
    const quiet = snap.settings && !notifies(snap, { go: { place: a.place } });
    out.set(`ask:${a.personAsk.id}`, { title: T.toastTitle(T.assistantWho(name), T.NEEDS_YOU), body: a.personAsk.q, tag: a.id, topic: "needs", place: a.place, waits: true,
      url: actionUrl(snap, a), action: a.id, ...(a.stale ? { muted: true, stale: true } : quiet ? { muted: true } : {}) });
  }
  return out;
}

type Run = (args: string[], folder: string, machine: string | null) => Promise<{ code: number; stdout: string; stderr: string }>;
const ANSWER_MAX = 2000;

// Question cards (Settings › Plugins, `person-asks`) only says whether an Assistant may ask a new one (shepherdr-task
// alert --ask refuses it when off): one already asked stays a card and takes its answer whatever the switch says, until
// it is answered or withdrawn, so nothing here reads the switch.
export const NO_REV = "That card may have changed since you saw it: reload the page, read it again, then answer.";

/** the card's answer (service/actions.ts "person-ask"): a choice or its own words, sent by shepherdr-task ask-answer
 *  where the ask's list lives, never from an agent's terminal. A Ready task's Accept is never here: it stays on the
 *  task's own card, so a card read before a change can never merge another task. claimed: a Set's own answer, for the
 *  card its claim holds (setAsk), never from the page's body. */
export async function answerAsk(b: any, run: Run, claimed: string | null = null): Promise<{ ok: true } | { ok: false; error: string }> {
  const id = typeof b?.ask === "string" ? b.ask.slice(0, 200) : "";
  const w = id ? askWhere(id) : null;
  if (!w) return { ok: false, error: "That question isn't open any more." };
  // layer 10d part 6 (Feedback ba8f231713): the card's one-tap Accept: only the card and its revision go, never a task,
  // commit or pair from the page; shepherdr-task accepts what the card kept, refused once it moved
  if (b.accept === true && w.accepts) {
    if (!(typeof b.rev === "number" && Number.isSafeInteger(b.rev) && b.rev > 0)) return { ok: false, error: NO_REV };
    const out = outOf(await run(["ask-answer", w.ask, "--rev", String(b.rev), "--accept"], w.folder, w.machine));
    return out.error ? { ok: false, error: out.error } : { ok: true };
  }
  const text = typeof b.text === "string" ? b.text.trim() : "";
  if (!text) return { ok: false, error: "Nothing to send." };
  if (text.length > ANSWER_MAX) return { ok: false, error: `That's too long for an answer: keep it under ${ANSWER_MAX} characters.` };
  // bound to the card as it showed by its revision, which every card sends (one without it, from a page older than
  // the card, is refused); the words go as one --text= option, so words that start with - are never a flag
  if (!(typeof b.rev === "number" && Number.isSafeInteger(b.rev) && b.rev > 0)) return { ok: false, error: NO_REV };
  const r = await run(["ask-answer", w.ask, "--rev", String(b.rev), ...(claimed ? ["--claimed", claimed] : []), `--text=${text}`], w.folder, w.machine);
  const out = outOf(r);
  if (out.error) return { ok: false, error: out.error };
  return { ok: true };
}

/** how long after its claim began a Set's write may still land (Expect's until): half the claim's own two minutes
 *  (person_ask.py CLAIM_MS), so a card freed once its claim ran out, on a clock a little apart, is never written after */
export const SET_WITHIN = 60_000;
type Write = (a: ReturnType<typeof settingAct>, expect: Expect) => Promise<{ ok: true } | { ok: false; error: string }>;
const outOf = (r: { code: number; stdout: string; stderr: string }): { error: string | null; out: any } => {
  let out: any = null;
  try { out = JSON.parse(r.stdout.trim().split("\n").pop() || ""); } catch {}
  return { out, error: r.code !== 0 || out?.error ? String(out?.error || r.stderr.trim().split("\n").pop() || "It wasn't sent.") : null };
};

/** #928: a setting request's Set or Keep (b.keep), the developer's own. Keep is only its answer, in the same words.
 *  Set never writes a stale value (#928's follow-up), in three steps where the request's list and the settings file
 *  each keep their own lock:
 *  1. it claims the card where its list lives (shepherdr-task ask-answer --claim): still open at the revision the card
 *     showed, no other Set under way, its setting still at the value it was asked over; while claimed the card is
 *     never withdrawn, asked again or answered otherwise;
 *  2. Settings' own write (the config action Settings › Tasks sends) of the saved request's value, bound to the value
 *     it was asked over: the settings file's writer checks it under the file's lock in the same step as the write
 *     (settings-safe.ts Expect), and a setting changed since is refused in the developer's words, nothing written;
 *  3. the answer, with its claim; a refused write frees the card instead (--release) and answers nothing. */
export async function setAsk(b: any, run: Run, write: Write): Promise<{ ok: true } | { ok: false; error: string }> {
  const id = typeof b?.ask === "string" ? b.ask.slice(0, 200) : "";
  const w = id ? askWhere(id) : null;
  if (!w) return { ok: false, error: "That question isn't open any more." };
  if (!w.setting) return { ok: false, error: "That question doesn't ask for a setting: answer it in words." };
  if (!(typeof b.rev === "number" && Number.isSafeInteger(b.rev) && b.rev > 0)) return { ok: false, error: NO_REV };
  if (b.keep === true) return answerAsk({ ask: id, rev: b.rev, text: settingAnswer(w.setting, false) }, run);
  const t0 = Date.now();   // before the claim: its write's deadline is never later than the claim's end
  const c = outOf(await run(["ask-answer", w.ask, "--rev", String(b.rev), "--claim"], w.folder, w.machine));
  if (c.error) return { ok: false, error: c.error };
  const claim = typeof c.out?.claim === "string" ? c.out.claim : "";
  // the saved request as the claim read it under its list's lock, never the page's copy
  const st = settingAskOf(c.out?.setting, w.folder, w.machine);
  const free = () => (claim ? run(["ask-answer", w.ask, "--release", claim], w.folder, w.machine).catch(() => null) : null);
  if (!claim || !st) { await free(); return { ok: false, error: "That question doesn't ask for a setting Shepherdr can set: answer it in words." }; }
  const wrote = await write(settingAct(st), { key: st.key, was: st.was, repo: st.repo, space: typeof c.out.space === "string" ? c.out.space : null, until: t0 + SET_WITHIN });
  if (!wrote.ok) { await free(); return wrote; }
  // the setting is set: an answer lost here is settled all the same by the setting's move once the claim runs out
  // (person_ask.moved_pass)
  return answerAsk({ ask: id, rev: b.rev, text: settingAnswer(st, true) }, run, claim);
}
