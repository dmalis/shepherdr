// Task "A send to a starting agent is held as a busy one is" (dmalis/shepherdr#921): a new space's Assistant was still
// starting and the first message to it came back as an error from herdr-core ("t1 is still starting: its output has
// not settled"), never held, never delivered, and asked about by its id it read unknown. Now that answer joins the held
// line as a busy agent's send does: held (waiting for its turn), then sent once the start settles, once, and it reads
// went; one sent meanwhile waits behind it, in order. Fake data, a fake hc and a fake core link, no real core.
import { afterAll, beforeAll, beforeEach, expect, setDefaultTimeout, test } from "bun:test";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Compat } from "./compat.ts";
import { Hub } from "./hub.ts";
import { act, forgetHeld } from "./actions.ts";
import { forgetAll, wentIn } from "./send-once.ts";

setDefaultTimeout(30_000);
const tick = () => Bun.sleep(2400);
const SPACE = { "shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp1", "shepherdr.space": "sp1", "shepherdr.agent": "codex" };
const IDLE = "● ready\n────\n› \n────\n";
// herdr-core's own words when a terminal's program hasn't settled yet (the end-to-end run of 2026-12-02)
const STARTING = "t1 is still starting: its output has not settled";

let dir = "", prevHc: string | undefined;
beforeAll(() => {
  dir = mkdtempSync(join(tmpdir(), "starting-hold-"));
  const screen = join(dir, "screen"), hc = join(dir, "hc");
  writeFileSync(screen, IDLE);
  // hc read prints a plain idle screen; every other call fails loudly (a send goes through the core link, below)
  writeFileSync(hc, `#!/bin/sh\nif [ "$1" = read ]; then cat ${JSON.stringify(screen)}; exit 0; fi\n` +
    `echo "hc $1: not in this test" >&2\nexit 1\n`, { mode: 0o755 });
  prevHc = process.env.SHEPHERDR_HC;
  process.env.SHEPHERDR_HC = hc;
});
afterAll(() => {
  if (prevHc === undefined) delete process.env.SHEPHERDR_HC; else process.env.SHEPHERDR_HC = prevHc;
  rmSync(dir, { recursive: true, force: true });
});
beforeEach(() => { forgetAll(); forgetHeld(true); });

/** A space whose Assistant (t1, Codex) is still starting: the real Hub.send over a fake core link, whose
 *  terminal.send refuses with herdr-core's "still starting" until settle() is called, then takes each message. */
function starting() {
  const T: any = { address: "t1", state: "live", agent: "codex", argv: ["codex"], foreground: { name: "codex", argv: ["codex"], pid: 10 }, status: { state: "idle", app: "codex" }, labels: SPACE };
  let settled = false, gate: Promise<void> | null = null;
  const sent: string[] = [], tries: string[] = [];
  const hub = new Hub("hc");
  (hub as any).client = {
    call: async (m: string, p: any) => {
      if (m === "terminal.get") return T;
      if (m === "terminal.read") return { text: IDLE };
      if (m === "terminal.send") {
        tries.push(p.text);
        // a slow answer: it is "still starting", as it was when the try began, though the start settles meanwhile
        if (!settled && gate) { const g = gate; gate = null; await g; throw Object.assign(new Error(STARTING), { kind: "invalid_state" }); }
        if (!settled) throw Object.assign(new Error(STARTING), { kind: "invalid_state" });
        sent.push(p.text);
        return { started: true };
      }
      throw new Error(`${m}: not in this test`);
    },
  };
  hub.terminals.set("t1", T);
  // another space's Assistant, busy: a message held for its turn sits ahead in the same held line
  hub.terminals.set("t2", { ...T, address: "t2", status: { state: "working", app: "codex" }, labels: { ...SPACE, "shepherdr.space": "sp2", "shepherdr.coordinator.space": "sp2" } });
  const compat = new Compat() as any;
  compat.spaceList = [{ id: "sp1", machine: null, folder: "/srv/shop", assistant: "t1" }];
  compat.addrOf = (k: string) => (k === "p:sp1" ? "t1" : k === "p:sp2" ? "t2" : null);
  compat.tasksFor = () => [];
  compat.asks = { of: () => [], open: new Map() };
  return { hub, compat, sent, tries, settle: () => { settled = true; }, slow: (g: Promise<void>) => { gate = g; } };
}

test("a send to an agent still starting is held for its turn, then goes in once when the start settles, and reads went", async () => {
  const w = starting();
  const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "build the shop", cid: "st-1" }, w.compat);
  // held, as a busy agent's send is: never an error, never lost
  expect(r).toMatchObject({ ok: true, waiting: true, waitsFor: "turn" });
  expect(w.sent).toEqual([]);
  // asked about by its id while the start goes on: waiting, never unknown, never went
  await tick();
  expect(await act(w.hub, { type: "send-state", cid: "st-1" }, w.compat)).toMatchObject({ ok: true, state: "waiting", waitsFor: "turn" });
  expect(wentIn("st-1")).toBeNull();
  // the start settles: it goes in, once
  w.settle();
  await tick();
  await tick();
  expect(w.sent).toEqual(["build the shop"]);
  expect(await act(w.hub, { type: "send-state", cid: "st-1" }, w.compat)).toMatchObject({ ok: true, state: "went" });
  await tick();
  expect(w.sent).toEqual(["build the shop"]);
});

test("a second message sent while the first waits for the start goes behind it, in order, each once", async () => {
  const w = starting();
  expect(await act(w.hub, { type: "send", chat: "p:sp1", text: "first", cid: "st-2" }, w.compat)).toMatchObject({ waiting: true, waitsFor: "turn" });
  const tries = w.tries.length;
  // the second never jumps ahead of the first: it waits too, without trying the agent itself
  expect(await act(w.hub, { type: "send", chat: "p:sp1", text: "second", cid: "st-3" }, w.compat)).toMatchObject({ waiting: true, waitsFor: "turn" });
  expect(w.tries.length).toBe(tries);
  expect(await act(w.hub, { type: "send-state", cid: "st-3" }, w.compat)).toMatchObject({ state: "waiting" });
  w.settle();
  await tick();
  await tick();
  expect(w.sent).toEqual(["first", "second"]);
  expect(wentIn("st-2")).not.toBeNull();
  expect(wentIn("st-3")).not.toBeNull();
  // once the line is empty, a new message goes straight in, as before
  const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "third", cid: "st-4" }, w.compat);
  expect(r.ok).toBe(true);
  expect(r.waiting).toBeUndefined();
  expect(w.sent).toEqual(["first", "second", "third"]);
});

// Review round 1: the held line's try of the first is on its way (out of the line, hc's answer not back yet) when the
// start settles and a second is sent: the second still waits behind the first, never overtakes it.
test("a second message sent while the first's try is on its way still goes behind it", async () => {
  const w = starting();
  expect(await act(w.hub, { type: "send", chat: "p:sp1", text: "first", cid: "st-5" }, w.compat)).toMatchObject({ waiting: true, waitsFor: "turn" });
  let release = () => {};
  w.slow(new Promise<void>((r) => { release = r; }));
  // the held line's next try of the first is now waiting on hc
  const tries = w.tries.length;
  for (let i = 0; i < 30 && w.tries.length === tries; i++) await Bun.sleep(100);
  expect(w.tries.length).toBe(tries + 1);
  w.settle();
  const second = act(w.hub, { type: "send", chat: "p:sp1", text: "second", cid: "st-6" }, w.compat);
  await Bun.sleep(200);
  expect(w.sent).toEqual([]);
  // hc's slow answer comes back "still starting": the first goes back in its place, then both go, in order
  release();
  expect(await second).toMatchObject({ waiting: true, waitsFor: "turn" });
  await tick();
  await tick();
  expect(w.sent).toEqual(["first", "second"]);
});

// Review round 2: while the first's try is on its way, the held line moves (another agent's held message is taken back):
// the first still goes back ahead of the second, never by its old place in the line.
test("the line moving while the first's try is on its way never puts it behind the second", async () => {
  const w = starting();
  // held for the busy agent's turn, ahead of ours in the line
  expect(await act(w.hub, { type: "send", chat: "p:sp2", text: "later", cid: "st-7", hold: true }, w.compat)).toMatchObject({ waiting: true, waitsFor: "turn" });
  expect(await act(w.hub, { type: "send", chat: "p:sp1", text: "first", cid: "st-8" }, w.compat)).toMatchObject({ waiting: true, waitsFor: "turn" });
  let release = () => {};
  w.slow(new Promise<void>((r) => { release = r; }));
  const tries = w.tries.length;
  for (let i = 0; i < 30 && w.tries.length === tries; i++) await Bun.sleep(100);
  expect(w.tries.length).toBe(tries + 1);
  w.settle();
  const second = act(w.hub, { type: "send", chat: "p:sp1", text: "second", cid: "st-9" }, w.compat);
  await Bun.sleep(200);
  // the busy agent's message is taken back (its ×): the line ahead of ours is shorter now
  expect(await act(w.hub, { type: "held-drop", cid: "st-7" }, w.compat)).toMatchObject({ ok: true });
  release();
  expect(await second).toMatchObject({ waiting: true, waitsFor: "turn" });
  await tick();
  await tick();
  expect(w.sent).toEqual(["first", "second"]);
});
