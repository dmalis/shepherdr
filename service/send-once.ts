// A page's send, once (SHEP-93): a phone that lost the answer asks again with the same id, and gets the same answer.
// What went in is kept on disk an hour (a service restart between the send and the page asking again must not send it
// twice); one that stayed in Claude Code's box is remembered so sending it again only presses its Enter; one held for
// the agent's turn that then couldn't go is told to the page (Chat.failed), never dropped quietly.
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { DATA } from "./paths.ts";
import { save as keep } from "./saves.ts";

const KEEP = 60 * 60_000;
/** dmalis/shepherdr#731: a hand-up's answer (its ids start hu-) keeps its Retry until it is confirmed or dropped, a month
 *  at most (service/hand-up-answer.ts): what went in under its id is known as long, so a late Retry never sends it twice */
export const ANSWER_KEEP = 30 * 24 * 60 * 60_000;
const keepOf = (cid: string) => (cid.startsWith("hu-") ? ANSWER_KEEP : KEEP);
const FILE = () => join(process.env.SHEPHERDR_DATA || DATA, "sent.json");

type Done = { at: number; result: unknown };
let done: Map<string, Done> | null = null;

function load(): Map<string, Done> {
  if (done) return done;
  done = new Map();
  try {
    if (existsSync(FILE())) for (const [k, v] of Object.entries(JSON.parse(readFileSync(FILE(), "utf8")) as Record<string, Done>)) if (Date.now() - v.at < keepOf(k)) done.set(k, v);
  } catch {}
  return done;
}

function save() {
  // dmalis/shepherdr#599: confirmed on disk, a failure shown in the warnings line
  keep("sent", "Sent messages", FILE(), JSON.stringify(Object.fromEntries([...load()].filter(([, v]) => !(v.result as { waiting?: boolean })?.waiting))), 0o600);
}

/** sends on their way now, by the page's id */
const going = new Map<string, Promise<unknown>>();
/** ids whose message stayed in Claude Code's box: sent again, it gets Enter (core/send.js sendTyped again) */
const stuck = new Set<string>();

/** go() once per cid: asked again while on its way, the same answer; once it went in, its answer again (kept across
 *  a restart); one that failed may go again. go(again): its last try stayed in the box */
export function once(cid: string, go: (again: boolean) => Promise<unknown>): Promise<unknown> {
  const d = load();
  for (const [k, v] of d) if (Date.now() - v.at > keepOf(k)) d.delete(k);
  const was = d.get(cid);
  if (was) return Promise.resolve(was.result);
  const on = going.get(cid);
  if (on) return on;
  const p = go(stuck.has(cid));
  going.set(cid, p);
  p.then(
    (result) => {
      going.delete(cid);
      stuck.delete(cid);
      d.set(cid, { at: Date.now(), result });
      // one held for the agent's turn is held in memory only: after a restart it is gone, so its Retry must go again
      if (!(result as { waiting?: boolean })?.waiting) save();
    },
    (e) => {
      going.delete(cid);
      if ((e as { stuck?: boolean })?.stuck) stuck.add(cid);
    },
  );
  return p;
}

/** when a send went in (by its page's id), from its kept answer: null when it didn't, or isn't known here */
export function wentIn(cid: string): number | null {
  const was = load().get(cid);
  const r = was?.result as { ok?: boolean; waiting?: boolean; at?: number } | undefined;
  if (!was || !r?.ok || r.waiting) return null;
  return typeof r.at === "number" ? r.at : was.at;
}

/** a held message went in after its first answer said waiting (dmalis/shepherdr#59): asked again with its id, the
 *  answer is now that it went in (kept on disk, so a restart never sends it twice) */
export function noteWent(cid: string, at: number) {
  const d = load();
  d.set(cid, { at: Date.now(), result: { ok: true, at } });
  save();
}

/** held messages that couldn't go once the agent was free, by agent address: the page shows them failed with Retry */
const heldFailed = new Map<string, { cid: string; error: string; at: number }[]>();
export function noteFailed(addr: string, cid: string, error: string, stayed = false) {
  // it stayed in Claude Code's box: its Retry presses Enter only
  if (stayed) stuck.add(cid);
  // its Retry goes again (its answer was "held", not "in")
  if (load().delete(cid)) save();
  const list = (heldFailed.get(addr) ?? []).filter((f) => f.cid !== cid && Date.now() - f.at < KEEP);
  heldFailed.set(addr, [...list, { cid, error, at: Date.now() }]);
}
/** why a held one failed, by its id (dmalis/shepherdr#59): its failure, or that it stayed in Claude Code's box (its
 *  Retry is the person's, never a page's own ask), or null */
export function failedFor(cid: string): string | null {
  for (const list of heldFailed.values()) for (const f of list) if (f.cid === cid && Date.now() - f.at < KEEP) return f.error;
  return stuck.has(cid) ? "It stayed in the agent's message box." : null;
}
export function failedOf(addr: string | null | undefined): { cid: string; error: string }[] {
  return (heldFailed.get(addr ?? "") ?? []).filter((f) => Date.now() - f.at < KEEP).map(({ cid, error }) => ({ cid, error }));
}

/** its kept answer let go: the send goes once more under its id (12d: a first message kept for an offline machine,
 *  started for real once the machine is back) */
export function release(cid: string) {
  going.delete(cid);
  if (load().delete(cid)) save();
}

/** tests: a restart (what is on disk is read again) */
export function forgetAll() {
  done = null;
  going.clear();
  stuck.clear();
  heldFailed.clear();
}
