// The yes from a card (docs/specs/channels.md, "The yes from a card", dmalis/shepherdr#1185). A held Stable run
// records "yes wanted" in the sync's state (tools/sync/promote.py, the one writer of the yes); this reads it into the
// one card under Needs you and takes the developer's tap on it. The tap is taken only through the tailnet door, on a
// connection tailscaled opened: the service's bearer token and the Tailscale login header are both something any agent
// of the same user can send, so neither is evidence (service/peer.ts tailscaledPeer). It then asks promote.py to write
// the yes (`tools/pipeline allow-stable-card`), which takes it only from this running service's own process
// (caller.served_by). This file writes no yes of its own.
import type { StableCard } from "../web/shared/types.ts";

/** a request's status and a tap's two answers (tools/sync/promote.py WANTED, approve_card), named once here */
const OPEN = "open", APPROVED = "approved", APPROVE = "approve", LATER = "later", STARTED = "started";

/** the words every refusal ends with: the terminal command still works */
export const terminalWords = (tag = "<insiders-tag>") =>
  `The yes from a terminal of your own outside Herdr still works: tools/pipeline allow-stable ${tag}. Nothing was changed.`;

/** the sync state's text as the request the card shows, or null: a request that is open, or approved and its run not
 *  yet started, whose run still waits for the yes: it holds Stable's install lease, or it was the last run and ended
 *  held (finish lets the lease go; the hold stays). Another run's lease, or a later run, shows no card. The same two
 *  lines as tools/sync/promote.py `waiting`. */
export function cardOf(text: string): StableCard | null {
  let st: any;
  try { st = JSON.parse(text); } catch { return null; }
  const w = st?.yes_wanted;
  if (!w || typeof w !== "object" || typeof w.rev !== "string" || typeof w.tag !== "string") return null;
  const approved = w.status === APPROVED && !w.started;
  if (w.status !== OPEN && !approved) return null;
  const run = w.run;
  if (!run) return null;
  const lease = st?.lease;
  const waiting = lease ? lease.run === run.key && lease.folder === run.folder : st?.run?.key === run.key && !!st?.run?.held;
  if (!waiting) return null;
  const g = w.gates ?? {};
  const gates: string[] = [];
  if (g.hours && typeof g.hours.ran === "number") gates.push(`Insiders ran it ${g.hours.ran} h (asked ${g.hours.need} h)`);
  if (g.e2e) gates.push(g.e2e.need ? "The end-to-end run passed on it" : "No end-to-end run asked");
  if (g.rollback?.ok) gates.push("Going back from it is proven");
  const brings = Array.isArray(w.brings) ? w.brings.slice(0, 30).flatMap((b: any) =>
    b && typeof b.title === "string" ? [{ n: typeof b.n === "number" ? b.n : null, title: b.title.slice(0, 140) }] : []) : [];
  const at = Date.parse(w.at);
  return { id: `stable:${w.rev}`, rev: w.rev, tag: w.tag, what: approved ? `Start Stable's held run (${w.tag})` : `Move Stable up to ${w.tag}?`, since: Number.isFinite(at) ? at : 0, brings, gates, run: String(run.key), folder: String(run.folder), ...(approved ? { approved: true } : {}) };
}

export type Door = { tailnet: boolean; tailscaled: () => boolean; /** the tap came from another device, never one on this machine */ elsewhere?: () => boolean };
export type Deps = {
  /** the installed source checkout (installed.json), where tools/pipeline is, or null */
  source: () => string | null;
  run: (argv: string[]) => Promise<{ code: number; out: string; err: string }>;
  /** the held run's task, started again by its own resume path once the yes is written; throws in words when it can't */
  resume: (run: string) => Promise<void>;
};

/** a card's Approve or Not now. Never from the local door or a connection tailscaled didn't open. */
export async function stableYes(body: any, door: Door, deps: Deps): Promise<{ ok: true; says: string } | { ok: false; error: string }> {
  const no = (why: string, tag?: string) => ({ ok: false as const, error: `${why} ${terminalWords(tag)}` });
  const rev = typeof body?.rev === "string" && /^[0-9a-f]{8,32}$/.test(body.rev) ? body.rev : null;
  const answer = body?.answer === LATER ? LATER : body?.answer === APPROVE ? APPROVE : null;
  if (!rev || !answer) return { ok: false, error: "That isn't a card's answer." };
  if (!door.tailnet) return no("Only your own tap on the Shepherdr page, from your phone or desktop, can say yes to this.");
  if (!door.tailscaled()) return no("This connection isn't one Tailscale opened for your device, so it can't be told from an agent's.");
  if (!door.elsewhere?.()) return no("This tap came from this machine itself, or its device can't be told, so it can't be told from an agent's. Tap from your phone or another device.");
  const source = deps.source();
  if (!source) return no("Shepherdr can't find its install to ask.");
  const r = await deps.run(["python3", `${source}/tools/pipeline`, "allow-stable-card", "--rev", rev, "--answer", answer, "--repo", source]);
  let out: any = null;
  try { out = JSON.parse(r.out.trim().split("\n").pop() || ""); } catch { /* not JSON: refused below */ }
  if (r.code !== 0 || !out || out.error || out.ok === false || out.outcome) return { ok: false, error: String(out?.why ?? out?.error ?? "It wasn't taken.").slice(0, 400) };
  if (answer !== APPROVE || typeof out.yes?.run !== "string") return { ok: true, says: String(out.says ?? "") };
  // the yes is saved: start the held run by its own resume. A start that fails says so and keeps the card (as "Start the
  // run"), so the same tap tries again with the same yes
  const tag = String(out.yes.tag ?? "");
  try { await deps.resume(out.yes.run); }
  catch (e) { return { ok: false, error: `Your yes for ${tag} is saved, but the run didn't start: ${(e as Error).message}. Tap Start the run to try again, or ask your Assistant to start it.` }; }
  await deps.run(["python3", `${source}/tools/pipeline`, "allow-stable-card", "--rev", rev, "--answer", STARTED, "--repo", source]).catch(() => null);
  return { ok: true, says: String(out.says ?? "") };
}
