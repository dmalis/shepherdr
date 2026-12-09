// The yes from a card (docs/specs/channels.md, "The yes from a card"): the card is read from the sync state, and a tap is
// taken only through the tailnet door on a connection tailscaled opened; every other way is refused in words naming the
// terminal command, before anything is run.
import { expect, test } from "bun:test";
import { cardOf, stableYes } from "./stable-card.ts";
import { fromElsewhere } from "./peer.ts";

const REV = "0123456789abcdef";
const GOOD = { tailnet: true, tailscaled: () => true, elsewhere: () => true };
const state = (over: any = {}) => JSON.stringify({
  lease: { run: "SYNC-1", folder: "/work/sp" },
  yes_wanted: { rev: REV, tag: "insiders-3.2.31-4", sha: "a".repeat(40), status: "open", at: "2026-12-09T10:00:00Z",
    run: { key: "SYNC-1", folder: "/work/sp" }, brings: [{ n: 1184, title: "Landing decisions keep through rebase" }, { n: null, title: "A direct commit" }],
    gates: { hours: { need: 48, ran: 50.5 }, e2e: { need: true }, rollback: { ok: true } }, ...over },
});

test("an open request of the run that holds the lease is one card: the build, what it brings, the gates", () => {
  const c = cardOf(state())!;
  expect(c.tag).toBe("insiders-3.2.31-4");
  expect(c.rev).toBe(REV);
  expect(c.id).toBe(`stable:${REV}`);
  expect(c.what).toBe("Move Stable up to insiders-3.2.31-4?");
  expect(c.brings.map((b) => b.n)).toEqual([1184, null]);
  expect(c.gates).toEqual(["Insiders ran it 50.5 h (asked 48 h)", "The end-to-end run passed on it", "Going back from it is proven"]);
});

test("no card for an answered request, another run's lease, or a state that isn't whole", () => {
  expect(cardOf(state({ status: "approved", started: "2026-12-09T10:05:00Z" }))).toBeNull();
  expect(cardOf(state({ status: "declined" }))).toBeNull();
  expect(cardOf(state().replace("SYNC-1\",\"folder\":\"/work/sp\"}", "SYNC-2\",\"folder\":\"/work/sp\"}"))).toBeNull();
  expect(cardOf("{not json")).toBeNull();
  expect(cardOf("{}")).toBeNull();
});

const deps = (ran: string[][]) => ({
  source: () => "/src",
  run: async (argv: string[]) => { ran.push(argv); return { code: 0, out: JSON.stringify({ yes: { run: "SYNC-1" }, says: "Stable may move up." }), err: "" }; },
  resume: async (run: string) => { ran.push(["resume", run]); },
});

test("a tap through the tailnet door on tailscaled's own connection asks promote.py once, then starts the held run", async () => {
  const ran: string[][] = [];
  const r = await stableYes({ rev: REV, answer: "approve" }, GOOD, deps(ran));
  expect(r.ok).toBe(true);
  expect(ran[0]).toEqual(["python3", "/src/tools/pipeline", "allow-stable-card", "--rev", REV, "--answer", "approve", "--repo", "/src"]);
  expect(ran[1]).toEqual(["resume", "SYNC-1"]);
});

test("Not now asks promote.py and starts nothing", async () => {
  const ran: string[][] = [];
  const r = await stableYes({ rev: REV, answer: "later" }, GOOD, deps(ran));
  expect(r.ok).toBe(true);
  expect(ran.length).toBe(1);
});

test("an agent's way in is refused before anything runs, in words naming the terminal command", async () => {
  for (const door of [{ ...GOOD, tailnet: false }, { ...GOOD, tailscaled: () => false }, { ...GOOD, elsewhere: () => false }, { tailnet: true, tailscaled: () => true }]) {
    const ran: string[][] = [];
    const r = await stableYes({ rev: REV, answer: "approve" }, door, deps(ran));
    expect(r.ok).toBe(false);
    expect((r as any).error).toContain("tools/pipeline allow-stable");
    expect(ran).toEqual([]);
  }
});

test("a refusal by promote.py is shown as it said it, and starts nothing", async () => {
  const ran: string[][] = [];
  const d = deps(ran);
  d.run = async () => ({ code: 1, out: JSON.stringify({ outcome: "stop", why: "that request was already answered (approved)." }), err: "" });
  const r = await stableYes({ rev: REV, answer: "approve" }, GOOD, d);
  expect(r).toEqual({ ok: false, error: "that request was already answered (approved)." });
  expect(ran).toEqual([]);
});

test("an answer without a revision or with a made-up one is no answer", async () => {
  const ran: string[][] = [];
  for (const body of [{ answer: "approve" }, { rev: "../x", answer: "approve" }, { rev: REV, answer: "yes" }])
    expect((await stableYes(body, GOOD, deps(ran))).ok).toBe(false);
  expect(ran).toEqual([]);
});

const held = (over: any = {}, run = { key: "SYNC-1", folder: "/work/sp" }) => {
  const st = JSON.parse(state(over));
  delete st.lease;
  st.run = { ...run, held: { blocker: "main-permission", new: true } };
  return JSON.stringify(st);
};

test("the card stays after the run ended held and let go of the lease; a later run or another's lease ends it", () => {
  expect(cardOf(held())?.tag).toBe("insiders-3.2.31-4");
  expect(cardOf(held({}, { key: "SYNC-2", folder: "/work/sp" }))).toBeNull();
  const st = JSON.parse(held()); st.lease = { run: "SYNC-2", folder: "/work/sp" };
  expect(cardOf(JSON.stringify(st))).toBeNull();
});

test("an approved request whose run wasn't started yet still shows, as approved; a started one doesn't", () => {
  expect(cardOf(state({ status: "approved" }))?.approved).toBe(true);
  expect(cardOf(state({ status: "approved", started: "2026-12-09T10:05:00Z" }))).toBeNull();
});

test("a start that fails after the yes is saved says so, keeps the yes and the card, and is not told as started", async () => {
  const ran: string[][] = [];
  const d = deps(ran);
  d.run = async (argv: string[]) => { ran.push(argv); return { code: 0, out: JSON.stringify({ yes: { run: "SYNC-1", tag: "insiders-3.2.31-4" }, says: "ok" }), err: "" }; };
  d.resume = async () => { throw new Error("its task SYNC-1 isn't here"); };
  const r = await stableYes({ rev: REV, answer: "approve" }, GOOD, d);
  expect(r.ok).toBe(false);
  expect((r as any).error).toContain("is saved, but the run didn't start: its task SYNC-1 isn't here");
  expect(ran.length).toBe(1);                       // never told started
});

test("a start that works is told to promote.py as started", async () => {
  const ran: string[][] = [];
  const d = deps(ran);
  d.run = async (argv: string[]) => { ran.push(argv); return { code: 0, out: JSON.stringify({ yes: { run: "SYNC-1", tag: "insiders-3.2.31-4" }, says: "ok" }), err: "" }; };
  const r = await stableYes({ rev: REV, answer: "approve" }, GOOD, d);
  expect(r.ok).toBe(true);
  expect(ran.filter((a) => a[0] === "python3").map((a) => a[6])).toEqual(["approve", "started"]);
});

test("a tap from one of this machine's own addresses, or with no way to tell, is not from another device", () => {
  const own = ["127.0.0.1", "100.64.0.9", "fd7a::9"];
  expect(fromElsewhere("100.64.0.20", own)).toBe(true);
  expect(fromElsewhere("1.2.3.4, 100.64.0.20", own)).toBe(true);
  expect(fromElsewhere("100.64.0.20, 100.64.0.9", own)).toBe(false);   // the last is the one Serve added: ours
  expect(fromElsewhere("[fd7a::9]", own)).toBe(false);
  expect(fromElsewhere(null, own)).toBe(false);
  expect(fromElsewhere("not an address", own)).toBe(false);
});
