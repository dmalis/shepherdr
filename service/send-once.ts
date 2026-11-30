// A page's send, once (SHEP-93): a phone that lost the answer asks again with the same id, and gets the same answer.
// What went in is kept on disk an hour (a service restart between the send and the page asking again must not send it
// twice); one that stayed in Claude Code's box is remembered so sending it again only presses its Enter; one held for
// the agent's turn that then couldn't go is told to the page (Chat.failed), never dropped quietly.
import { existsSync, readFileSync, writeFileSync, renameSync } from "node:fs";
import { join } from "node:path";
import { DATA } from "./paths.ts";

const KEEP = 60 * 60_000;
const FILE = () => join(process.env.SHEPHERDR_DATA || DATA, "sent.json");

// dmalis/shepherdr#657: an id names one message, its words with it (Stripe's idempotency keys): asked again with other
// words (a question's card that picked another answer in a second tab, or while the first waited for the link), it is
// refused and says what went, never sent as a second answer. Kept as a short fingerprint (web/shared/said.ts)
// begun: kept on disk before it goes, with no result yet. Found so after a restart, it may or may not have gone in
// (the service stopped meanwhile): its Retry looks first (go's `unsure`), never types it blind (Stripe keeps a key
// "in progress" the same way, and recovers it before running it again)
type Done = { at: number; result: unknown; said?: string; begun?: true };
let done: Map<string, Done> | null = null;
/** the fingerprint of the words each send on its way, or still in Claude Code's box, carries */
const saids = new Map<string, string>();
/** what a send with an id that carried other words answers */
export const ANSWERED = "That question was answered already.";
export const answeredWith = (said: string) => ({ ok: false, error: ANSWERED, answered: true, said });

function load(): Map<string, Done> {
  if (done) return done;
  done = new Map();
  try {
    if (existsSync(FILE())) for (const [k, v] of Object.entries(JSON.parse(readFileSync(FILE(), "utf8")) as Record<string, Done>)) if (Date.now() - v.at < KEEP) done.set(k, v);
  } catch {}
  return done;
}

function save() {
  try {
    const tmp = `${FILE()}.tmp`;
    writeFileSync(tmp, JSON.stringify(Object.fromEntries([...load()].filter(([, v]) => !(v.result as { waiting?: boolean })?.waiting))), { mode: 0o600 });
    renameSync(tmp, FILE());
  } catch {}
}

/** sends on their way now, by the page's id */
const going = new Map<string, Promise<unknown>>();
/** ids whose message stayed in Claude Code's box: sent again, it gets Enter (core/send.js sendTyped again) */
const stuck = new Set<string>();

/** go() once per cid: asked again while on its way, the same answer; once it went in, its answer again (kept across
 *  a restart); one that failed may go again. go(again): its last try stayed in the box. `said`: its words'
 *  fingerprint; asked again with other words while it goes, waits, stayed in the box or went, it is refused (answeredWith) */
export function once(cid: string, go: (again: boolean, unsure: number | null) => Promise<unknown>, said?: string): Promise<unknown> {
  const d = load();
  for (const [k, v] of d) if (Date.now() - v.at > KEEP) d.delete(k);
  const was = d.get(cid);
  const first = was ? was.said : saids.get(cid);
  if (said && first && first !== said) return Promise.resolve(answeredWith(first));
  const on = going.get(cid);
  if (on) return on;
  if (was && !was.begun) return Promise.resolve(was.result);
  // dmalis/shepherdr#657: begun before a restart, with no result: it may be in already (when it began)
  const unsure = was?.begun ? was.at : null;
  if (said) saids.set(cid, said);
  tried.delete(cid);
  d.set(cid, { at: Date.now(), result: undefined, begun: true, ...(said ? { said } : {}) });
  save();
  const p = go(stuck.has(cid), unsure);
  going.set(cid, p);
  p.then(
    (result) => {
      going.delete(cid);
      stuck.delete(cid);
      saids.delete(cid);
      d.set(cid, { at: Date.now(), result, ...(said ? { said } : {}) });
      // one held for the agent's turn is held in memory only (and in the held line's own file): after a restart it is
      // gone, so its Retry must go again (its begun record goes with it)
      save();
    },
    (e) => {
      going.delete(cid);
      if ((e as { stuck?: boolean })?.stuck) stuck.add(cid);
      // it never went: another answer may go in its place; one still in the box keeps its words (and its begun record:
      // after a restart its Retry looks in the box first)
      else {
        saids.delete(cid);
        if (said) tried.set(cid, said);
        if (d.get(cid)?.begun) { d.delete(cid); save(); }
      }
    },
  );
  return p;
}

/** dmalis/shepherdr#657: a send whose answer was "waiting" (kept for its machine to come back) goes now: its id is
 *  free for that one go (its words stay its own meanwhile, so another answer under it is still refused) */
export function release(cid: string) {
  const was = load().get(cid);
  if (!(was?.result as { waiting?: boolean } | undefined)?.waiting) return;
  load().delete(cid);
  if (was?.said) saids.set(cid, was.said);
}

/** a send by this id is on its way in now (dmalis/shepherdr#657: a second page asking says so) */
export const goingNow = (cid: string) => going.has(cid);

/** dmalis/shepherdr#657: a held message goes in now: kept on disk as begun first, so a restart meanwhile finds it
 *  unsure (its Retry looks first), never sends it blind a second time */
export function noteBegun(cid: string, said?: string) {
  load().set(cid, { at: Date.now(), result: undefined, begun: true, ...(said ? { said } : {}) });
  save();
}
/** when a send by this id began, if it began before a restart and its end isn't known (it may be in already): null
 *  when it isn't so */
export function unsureOf(cid: string): number | null {
  const was = load().get(cid);
  return was?.begun && !going.has(cid) && !stuck.has(cid) ? was.at : null;
}

/** the words of sends by an id that failed (dmalis/shepherdr#657): its card still shows which answer, with Retry;
 *  another answer may go in its place, since nothing went */
const tried = new Map<string, string>();

/** the fingerprint of the words a send by this id carried (dmalis/shepherdr#657), while it is known here */
export function saidOf(cid: string): string | null {
  return load().get(cid)?.said ?? saids.get(cid) ?? tried.get(cid) ?? null;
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
export function noteWent(cid: string, at: number, said?: string) {
  tried.delete(cid);
  const d = load();
  const was = d.get(cid)?.said ?? said;
  d.set(cid, { at: Date.now(), result: { ok: true, at }, ...(was ? { said: was } : {}) });
  save();
}

/** held messages that couldn't go once the agent was free, by agent address: the page shows them failed with Retry */
const heldFailed = new Map<string, { cid: string; error: string; at: number }[]>();
export function noteFailed(addr: string, cid: string, error: string, stayed = false, said?: string) {
  // it stayed in Claude Code's box: its Retry presses Enter only
  if (stayed) stuck.add(cid);
  // still in the box, its words stay its own: another answer under its id is refused (dmalis/shepherdr#657); one that
  // never went keeps its words only to be shown (its card's Retry)
  const was = load().get(cid)?.said ?? saids.get(cid) ?? said;
  if (stayed && was) saids.set(cid, was);
  else if (!stayed) saids.delete(cid);
  if (was) tried.set(cid, was);
  // its Retry goes again (its answer was "held", not "in"); one in the box stays begun on disk (after a restart its
  // Retry looks in the box first)
  if (stayed) { load().set(cid, { at: Date.now(), result: undefined, begun: true, ...(was ? { said: was } : {}) }); save(); }
  else if (load().delete(cid)) save();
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

/** tests: a restart (what is on disk is read again) */
export function forgetAll() {
  done = null;
  going.clear();
  stuck.clear();
  saids.clear();
  tried.clear();
  heldFailed.clear();
}
