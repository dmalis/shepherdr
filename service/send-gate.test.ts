// The send gate (layer 9, part 9c: docs/specs/layers/9-safe-delivery-and-settlement.md): a send to an agent that is
// starting or asking, or whose word the one subscription doesn't know now, is held, never typed into its prompt; behind
// the switch safe-delivery (off). The rule over test/send-gate-cases.json (shepherdr_task/send_gate.py plays the same
// file), then the page's send (act's send and send-state) with the switch off (today's, pinned) and on. Fake data, a
// fake hc, and a fake core link that records every terminal.send: no real core.
import { afterAll, beforeAll, beforeEach, expect, setDefaultTimeout, test } from "bun:test";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Compat } from "./compat.ts";
import { Hub } from "./hub.ts";
import { act, forgetHeld } from "./actions.ts";
import { forgetAll, noteFailed, wentIn } from "./send-once.ts";
import { agentState } from "./agent-state.ts";
import { holdOf, SWITCH } from "./send-gate.ts";

setDefaultTimeout(30_000);
const { cases } = JSON.parse(require("node:fs").readFileSync(new URL("../test/send-gate-cases.json", import.meta.url), "utf8"));

for (const c of cases) {
  test(`the table: ${c.why}`, () => {
    const h = holdOf({ ...agentState(c.record), known: c.known ?? true });
    expect(h?.state ?? null).toBe(c.holds);
    if (h) expect(h.why.length).toBeGreaterThan(0);
  });
}

const tick = () => Bun.sleep(2400);
const SPACE = { "shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp1", "shepherdr.space": "sp1", "shepherdr.agent": "codex" };
const IDLE = "● ready\n────\n› \n────\n";
// a Codex Assistant just launched: herdr-core takes a send (it reports nothing it would refuse), but no status yet at
// turn 0, so its trust screen may be up and the send's Enter would answer it
const STARTING: any = { address: "t1", state: "live", agent: "codex", argv: ["codex"], foreground: { name: "codex", argv: ["codex"], pid: 10 }, status: null, turn: 0, labels: SPACE };
const RESTING: any = { ...STARTING, status: { state: "idle", app: "codex" }, turn: 1 };

let dir = "", prevHc: string | undefined, prevSettings: string | undefined, settings = "";
beforeAll(() => {
  dir = mkdtempSync(join(tmpdir(), "send-gate-"));
  const screen = join(dir, "screen"), hc = join(dir, "hc");
  settings = join(dir, "settings.json");
  writeFileSync(screen, IDLE);
  writeFileSync(hc, `#!/bin/sh\nif [ "$1" = read ]; then cat ${JSON.stringify(screen)}; exit 0; fi\n` +
    `echo "hc $1: not in this test" >&2\nexit 1\n`, { mode: 0o755 });
  prevHc = process.env.SHEPHERDR_HC;
  prevSettings = process.env.SHEPHERDR_TASK_SETTINGS;
  process.env.SHEPHERDR_HC = hc;
  process.env.SHEPHERDR_TASK_SETTINGS = settings;
});
afterAll(() => {
  if (prevHc === undefined) delete process.env.SHEPHERDR_HC; else process.env.SHEPHERDR_HC = prevHc;
  if (prevSettings === undefined) delete process.env.SHEPHERDR_TASK_SETTINGS; else process.env.SHEPHERDR_TASK_SETTINGS = prevSettings;
  rmSync(dir, { recursive: true, force: true });
});
beforeEach(() => { forgetAll(); forgetHeld(true); switchTo(false); });

const switchTo = (on: boolean) => writeFileSync(settings, JSON.stringify({ everywhere: { plugins_on: on ? [SWITCH] : [] } }));

/** A space whose Assistant (t1, Codex) is in `record`: the real Hub.send over a fake core link that takes every send. */
function space(record: any) {
  const T: any = { ...record };
  const sent: string[] = [];
  const hub = new Hub("hc");
  (hub as any).client = {
    call: async (m: string, p: any) => {
      if (m === "terminal.get") return hub.terminals.get("t1");
      if (m === "terminal.read") return { text: IDLE };
      if (m === "terminal.send") { sent.push(p.text); return { started: true }; }
      throw new Error(`${m}: not in this test`);
    },
  };
  hub.terminals.set("t1", T);
  const compat = new Compat() as any;
  compat.spaceList = [{ id: "sp1", machine: null, folder: "/srv/shop", assistant: "t1" }];
  compat.addrOf = (k: string) => (k === "p:sp1" ? "t1" : null);
  compat.tasksFor = () => [];
  compat.asks = { of: () => [], open: new Map() };
  return { hub, compat, sent, become: (r: any) => hub.terminals.set("t1", { ...r }) };
}

test("off: a send to a starting agent herdr-core takes is typed at once, as before", async () => {
  const w = space(STARTING);
  const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "build the shop", cid: "g-1" }, w.compat);
  expect(r.ok).toBe(true);
  expect(r.waiting).toBeUndefined();
  expect(w.sent).toEqual(["build the shop"]);
});

test("on: a send to a starting agent is held, says why, and goes in once when it has begun", async () => {
  switchTo(true);
  const w = space(STARTING);
  const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "build the shop", cid: "g-2" }, w.compat);
  expect(r).toMatchObject({ ok: true, waiting: true, waitsFor: "turn" });
  expect(w.sent).toEqual([]);
  // the held line's passes while it starts: nothing typed, and asked by its id it says waiting, with why
  await tick();
  const st: any = await act(w.hub, { type: "send-state", cid: "g-2" }, w.compat);
  expect(st).toMatchObject({ ok: true, state: "waiting", waitsFor: "turn" });
  expect(st.why).toContain("starting");
  expect(w.sent).toEqual([]);
  // it has begun: in once, and it reads went
  w.become(RESTING);
  await tick();
  await tick();
  expect(w.sent).toEqual(["build the shop"]);
  expect(wentIn("g-2")).not.toBeNull();
  await tick();
  expect(w.sent).toEqual(["build the shop"]);
});

test("on: a second message sent while the first waits for the start goes behind it, in order", async () => {
  switchTo(true);
  const w = space(STARTING);
  await act(w.hub, { type: "send", chat: "p:sp1", text: "first", cid: "g-3" }, w.compat);
  await act(w.hub, { type: "send", chat: "p:sp1", text: "second", cid: "g-4" }, w.compat);
  w.become(RESTING);
  await tick();
  await tick();
  await tick();
  expect(w.sent).toEqual(["first", "second"]);
});

test("on: Send now never types into a starting agent either", async () => {
  switchTo(true);
  const w = space({ ...STARTING, status: { state: "idle", app: "codex" }, first_message: { sent: true, started: false } });
  const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "now", cid: "g-5", hold: true }, w.compat);
  expect(r).toMatchObject({ ok: true, waiting: true });
  await tick();
  expect(w.sent).toEqual([]);
});

test("on: while the stream is lost, a resting word not known now holds the send", async () => {
  switchTo(true);
  const w = space(RESTING);
  w.hub.clock = () => Date.now() + 60_000;
  const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "hello", cid: "g-6" }, w.compat);
  expect(r).toMatchObject({ ok: true, waiting: true });
  expect(w.sent).toEqual([]);
  const st: any = await act(w.hub, { type: "send-state", cid: "g-6" }, w.compat);
  expect(st.why).toContain("not known");
  // the stream speaks again: it goes in once
  w.hub.clock = () => Date.now();
  await tick();
  await tick();
  expect(w.sent).toEqual(["hello"]);
});

test("on: a resting agent takes it at once", async () => {
  switchTo(true);
  const w = space(RESTING);
  const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "hello", cid: "g-7" }, w.compat);
  expect(r.waiting).toBeUndefined();
  expect(w.sent).toEqual(["hello"]);
});

// Review round 1's blockers, fixed after the round
test("on: a restart while a send waits for the start keeps it, and it goes in once when it has begun", async () => {
  switchTo(true);
  const w = space(STARTING);
  expect(await act(w.hub, { type: "send", chat: "p:sp1", text: "build the shop", cid: "g-8" }, w.compat)).toMatchObject({ waiting: true });
  // the service restarts: what waits in memory is gone, read from disk again by the first action
  forgetHeld();
  w.become(RESTING);
  expect(await act(w.hub, { type: "send-state", cid: "g-8" }, w.compat)).toMatchObject({ ok: true, state: "waiting", waitsFor: "turn" });
  await tick();
  await tick();
  expect(w.sent).toEqual(["build the shop"]);
  await tick();
  expect(w.sent).toEqual(["build the shop"]);
});

test("on: a Retry of one stuck in Claude Code's box, held by the gate, is never pasted a second time", async () => {
  switchTo(true);
  const CLAUDE = { agent: "claude", argv: ["claude"], foreground: { name: "claude", argv: ["claude"], pid: 11 }, labels: { ...SPACE, "shepherdr.agent": "claude" } };
  const w = space({ ...STARTING, ...CLAUDE });
  // its first try stayed in the box (sent again with this id, it gets only its Enter)
  noteFailed("t1", "g-9", "It's still in the agent's message box: its Enter didn't take.", true);
  expect(await act(w.hub, { type: "send", chat: "p:sp1", text: "build the shop", cid: "g-9" }, w.compat)).toMatchObject({ waiting: true });
  w.become({ ...RESTING, ...CLAUDE, status: { state: "idle", app: "claude-code" } });
  await tick();
  await tick();
  // the box let it go meanwhile: nothing pasted again
  expect(w.sent).toEqual([]);
});
