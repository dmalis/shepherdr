// fork "Needs you 6a: wait lifecycle" (the design: docs/specs/needs-you.md): each inferred wait as shepherdr-task keeps it
// where it happens (mods/tasks/bin/shepherdr_task/wait_record.py), on the task as `wait`. The service passes it on as the
// task's `wait` only while it is open and of the kind the service reads now, so web/shared/attention.ts keys its
// action by the record (its id, first seen and deadline) instead of a guess from the task's status. A wait whose record
// hasn't landed yet (the service reads live, shepherdr-task each tick) stays Shepherdr's, quiet, until it has.
import type { DeliveryCheck, HandUp, WaitRecord, WaitsOn, WaitUntil } from "../web/shared/types.ts";
import { CARD_MAX, shown } from "./whole-words.ts";

const KINDS = new Set(["reply", "attention", "stopped"]);

/** the task's open wait record, checked: raw is the task list's `wait`, needs the kind of wait the service reads now
 *  (core/tasks.js place(): reply, attention, stopped, asks) */
export function waitRecordOf(raw: unknown, needs: string | null | undefined, ref?: string): WaitRecord | undefined {
  if (!raw || typeof raw !== "object") return undefined;
  const w = raw as Record<string, unknown>;
  const up = handUpOf(w.up, ref);
  // dmalis/shepherdr#756: a wait handed up to the person before their Stop stays theirs while the task is paused
  // (shepherdr_task/wait_record.py keeps it open), though the task itself now says "stopped"
  const kept = needs === "stopped" && !!up && !up.settled;
  if (w.outcome || typeof w.id !== "string" || !w.id || !KINDS.has(String(w.kind)) || (w.kind !== needs && !kept)) return undefined;
  const first = Number(w.first), deadline = Number(w.deadline);
  if (!Number.isFinite(first) || first <= 0 || !Number.isFinite(deadline)) return undefined;
  // Stalls 4b: a reply wait whose worker's words ask nothing (shepherdr_task/wait_record.py statement())
  const statement = w.kind === "reply" && w.statement === true;
  const check = checkOf(w.check);
  const on = waitsOnOf(w.on, ref);
  // "One wait, one since": when its run of waits began, never after its own first
  const began = Number(w.began);
  return { id: w.id.slice(0, 64), gen: Math.max(1, Math.floor(Number(w.gen) || 1)), kind: w.kind as WaitRecord["kind"], first,
    ...(Number.isFinite(began) && began > 0 && began < first ? { began } : {}), deadline, ...(statement ? { statement: true as const } : {}), ...(up ? { up } : {}), ...(check ? { check } : {}), ...(on ? { on } : {}) };
}

const WHOSE = new Set<WaitsOn["whose"]>(["developer", "task", "project", "shepherdr", "parked"]);

/** Tasks grouped by who's up: whose step the wait waits on now (shepherdr_task/wait_record.py waits_on), checked */
export function waitsOnOf(raw: unknown, ref?: string): WaitsOn | undefined {
  if (!raw || typeof raw !== "object") return undefined;
  const o = raw as Record<string, unknown>, at = Number(o.at);
  const what = typeof o.what === "string" ? shown(o.what.trim(), CARD_MAX, ref) : "";
  if (!WHOSE.has(o.whose as WaitsOn["whose"]) || !what || !Number.isFinite(at) || at <= 0) return undefined;
  const until = untilOf(o.until);
  return { whose: o.whose as WaitsOn["whose"], what, at, ...(until ? { until } : {}) };
}

const UNTIL_KINDS = new Set<WaitUntil["kind"]>(["install", "task", "request"]);
const BY = new Set<NonNullable<WaitUntil["by"]>>(["assistant", "worker"]);
const ms = (v: unknown) => (Number.isFinite(Number(v)) && Number(v) > 0 ? Number(v) : undefined);
const words = (v: unknown, max = 300) => (typeof v === "string" ? v.trim().slice(0, max) : "");

/** dmalis/shepherdr#1121: a wait's condition (shepherdr_task/wait_record.py `on.until`), checked */
export function untilOf(raw: unknown): WaitUntil | undefined {
  if (!raw || typeof raw !== "object") return undefined;
  const u = raw as Record<string, unknown>;
  const at = ms(u.at), deadline = ms(u.deadline), ref = words(u.ref, 120), id = words(u.id, 64);
  if (!UNTIL_KINDS.has(u.kind as WaitUntil["kind"]) || !at || !deadline || !ref || !id) return undefined;
  const c = u.cleared && typeof u.cleared === "object" ? (u.cleared as Record<string, unknown>) : undefined;
  const clearedAt = c ? ms(c.at) : undefined;
  return { id, kind: u.kind as WaitUntil["kind"], ref, at, deadline,
    ...(BY.has(u.by as NonNullable<WaitUntil["by"]>) ? { by: u.by as WaitUntil["by"] } : {}),
    ...(ms(u.checked) ? { checked: ms(u.checked) } : {}), ...(words(u.seen) ? { seen: words(u.seen) } : {}),
    ...(clearedAt ? { cleared: { at: clearedAt, what: words(c!.what) } } : {}) };
}

const FOUND = new Set<DeliveryCheck["found"]>(["no-assistant", "developer-typing", "typed", "not-typed"]);

/** #965: a late typed ask's delivery check (shepherdr_task/delivery_check.py), checked */
export function checkOf(raw: unknown): DeliveryCheck | undefined {
  if (!raw || typeof raw !== "object") return undefined;
  const c = raw as Record<string, unknown>, since = Number(c.since), at = (v: unknown) => (Number.isFinite(Number(v)) && Number(v) > 0 ? Number(v) : 0);
  if (!FOUND.has(c.found as DeliveryCheck["found"]) || !Number.isFinite(since) || since <= 0) return undefined;
  return { found: c.found as DeliveryCheck["found"], since, ...(at(c.retry) ? { retry: at(c.retry) } : {}), ...(at(c.resent) ? { resent: at(c.resent) } : {}) };
}

/** fork "Needs you 6b": the wait's hand-up (shepherdr_task/hand_up.py), checked */
export function handUpOf(raw: unknown, ref?: string): HandUp | undefined {
  if (!raw || typeof raw !== "object") return undefined;
  const u = raw as Record<string, unknown>;
  // dmalis/shepherdr#598: its words whole, as shepherdr-task keeps them (service/whole-words.ts)
  const at = Number(u.at), what = typeof u.what === "string" ? shown(u.what.trim(), CARD_MAX, ref) : "";
  if (!Number.isFinite(at) || at <= 0 || !what || typeof u.lead !== "string" || !u.lead) return undefined;
  const why = typeof u.why === "string" ? shown(u.why.trim(), CARD_MAX, ref) : "";
  // each choice whole: a tap sends it as the answer, and shepherdr-task refuses one past its limit (hand_up.choices_of)
  const choices = Array.isArray(u.choices) ? [...new Set(u.choices.filter((c): c is string => typeof c === "string").map((c) => c.trim()).filter(Boolean))].slice(0, 4) : [];
  const settled = Number(u.settled);
  // dmalis/shepherdr#617: which of its choices Herdr does itself on this wait (shepherdr_task/overrides.py bind_acts)
  const acts = Object.fromEntries(Object.entries(u.acts && typeof u.acts === "object" ? u.acts as Record<string, unknown> : {})
    .filter(([c, a]) => choices.includes(c) && (a === "review_more" || a === "final_check_off" || a === "land_merge"))) as HandUp["acts"];
  return { at, what, lead: u.lead.slice(0, 64), ...(why ? { why } : {}), ...(choices.length ? { choices } : {}), ...(Number.isFinite(settled) && settled > 0 ? { settled } : {}),
    ...(acts && Object.keys(acts).length ? { acts } : {}) };
}

/** what a task carries of its wait (service/next.ts enrich): x is its row's facts (service/model.ts: wait, keeps_waits),
 *  needs the kind the service reads now, waiting whether it is under Needs you. Its open record; else, from a source
 *  that keeps records, waitPending while an inferred wait's record hasn't landed (it stays quiet until it has, so it is
 *  told once, under the id that lasts); else nothing (an older shepherdr-task: the old key). */
export function waitOf(x: { wait?: unknown; keeps_waits?: boolean }, needs: string | null | undefined, waiting: boolean, ref?: string): { wait?: WaitRecord; waitPending?: true } {
  if (!waiting) return {};
  const wait = waitRecordOf(x.wait, needs, ref);
  if (wait) return { wait };
  return x.keeps_waits && KINDS.has(String(needs)) ? { waitPending: true } : {};
}
