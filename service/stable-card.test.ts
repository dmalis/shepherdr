// The yes from a card (docs/specs/channels.md, "The yes from a card"): the card is read from the sync state, and a tap is
// taken only through the tailnet door on a connection tailscaled opened; every other way is refused in words naming the
// terminal command, before anything is run.
import { expect, test } from "bun:test";
import { cardOf, stableYes } from "./stable-card.ts";

const REV = "0123456789abcdef";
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
  expect(c.brings.map((b) => b.n)).toEqual([1184, null]);
  expect(c.gates).toEqual(["Insiders ran it 50.5 h (asked 48 h)", "The end-to-end run passed on it", "Going back from it is proven"]);
});

test("no card for an answered request, another run's lease, or a state that isn't whole", () => {
  expect(cardOf(state({ status: "approved" }))).toBeNull();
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
  const r = await stableYes({ rev: REV, answer: "approve" }, { tailnet: true, tailscaled: () => true }, deps(ran));
  expect(r.ok).toBe(true);
  expect(ran[0]).toEqual(["python3", "/src/tools/pipeline", "allow-stable-card", "--rev", REV, "--answer", "approve", "--repo", "/src"]);
  expect(ran[1]).toEqual(["resume", "SYNC-1"]);
});

test("Not now asks promote.py and starts nothing", async () => {
  const ran: string[][] = [];
  const r = await stableYes({ rev: REV, answer: "later" }, { tailnet: true, tailscaled: () => true }, deps(ran));
  expect(r.ok).toBe(true);
  expect(ran.length).toBe(1);
});

test("an agent's way in is refused before anything runs, in words naming the terminal command", async () => {
  for (const door of [{ tailnet: false, tailscaled: () => true }, { tailnet: true, tailscaled: () => false }]) {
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
  const r = await stableYes({ rev: REV, answer: "approve" }, { tailnet: true, tailscaled: () => true }, d);
  expect(r).toEqual({ ok: false, error: "that request was already answered (approved)." });
  expect(ran).toEqual([]);
});

test("an answer without a revision or with a made-up one is no answer", async () => {
  const ran: string[][] = [];
  for (const body of [{ answer: "approve" }, { rev: "../x", answer: "approve" }, { rev: REV, answer: "yes" }])
    expect((await stableYes(body, { tailnet: true, tailscaled: () => true }, deps(ran))).ok).toBe(false);
  expect(ran).toEqual([]);
});
