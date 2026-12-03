// Layer 9, part 9d (docs/specs/layers/9-safe-delivery-and-settlement.md, "Part 9d"): what the service's held line needs
// before safe-delivery goes on. A hold of any age comes back after a restart, stalled with since when, never skipped
// (#833's audit); a restart while a held message was going in never types it again (#921, "A restart mid-send
// replays"); held messages resume after a restart with no page open (#921, "No resume without a page"); a message held
// for its start by herdr-core's refusal is kept across a restart; the last dispatch reads the agent afresh right
// before it types. Off pins today's. Fake data, a fake hc and a fake core link that records every terminal.send.
import { afterAll, beforeAll, beforeEach, expect, setDefaultTimeout, test } from "bun:test";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Compat } from "./compat.ts";
import { Hub } from "./hub.ts";
import { act, forgetHeld, MAY_HAVE_GONE, resumeHeld } from "./actions.ts";
import { forgetAll, wentIn } from "./send-once.ts";
import { SWITCH } from "./send-gate.ts";

setDefaultTimeout(30_000);
const tick = () => Bun.sleep(2400);
const DAY = 24 * 60 * 60_000;
const SPACE = { "shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp1", "shepherdr.space": "sp1", "shepherdr.agent": "codex" };
const IDLE = "● ready\n────\n› \n────\n";
const STARTING: any = { address: "t1", state: "live", agent: "codex", argv: ["codex"], foreground: { name: "codex", argv: ["codex"], pid: 10 }, status: null, turn: 0, labels: SPACE };
const RESTING: any = { ...STARTING, status: { state: "idle", app: "codex" }, turn: 1 };
const ASKING: any = { ...STARTING, status: { state: "blocked", kind: "permission", app: "codex" }, turn: 3 };
const STILL_STARTING = "t1 is still starting: its output has not settled";

let dir = "", settings = "";
const prev: Record<string, string | undefined> = {};
beforeAll(() => {
  dir = mkdtempSync(join(tmpdir(), "safe-delivery-"));
  mkdirSync(join(dir, "data"), { recursive: true });
  const screen = join(dir, "screen"), hc = join(dir, "hc");
  settings = join(dir, "settings.json");
  writeFileSync(screen, IDLE);
  writeFileSync(hc, `#!/bin/sh\nif [ "$1" = read ]; then cat ${JSON.stringify(screen)}; exit 0; fi\n` +
    `echo "hc $1: not in this test" >&2\nexit 1\n`, { mode: 0o755 });
  for (const [k, v] of Object.entries({ SHEPHERDR_HC: hc, SHEPHERDR_TASK_SETTINGS: settings, SHEPHERDR_DATA: join(dir, "data") })) {
    prev[k] = process.env[k];
    process.env[k] = v;
  }
});
afterAll(() => {
  for (const [k, v] of Object.entries(prev)) if (v === undefined) delete process.env[k]; else process.env[k] = v;
  rmSync(dir, { recursive: true, force: true });
});
beforeEach(() => { forgetAll(); forgetHeld(true); switchTo(false); });

const switchTo = (on: boolean) => writeFileSync(settings, JSON.stringify({ everywhere: { plugins_on: on ? [SWITCH] : [] } }));
const HELD = () => join(dir, "data", "held.json");
const onDisk = (rows: any[]) => { mkdirSync(join(dir, "data"), { recursive: true }); writeFileSync(HELD(), JSON.stringify(rows)); };

/** A space whose Assistant (t1, Codex) is in `record`: the real Hub.send over a fake core link. fresh: what herdr-core's
 *  own terminal.get says now (the last look), else the subscription's record. hang: the next terminal.send takes the
 *  words and never answers (the service stops inside it). refuse: terminal.send refuses with these words. */
function space(record: any) {
  const sent: string[] = [], tries: string[] = [];
  const w: any = { fresh: null, hang: false, refuse: null, sent, tries };
  const hub = new Hub("hc");
  (hub as any).client = {
    call: async (m: string, p: any) => {
      if (m === "terminal.get") return w.fresh ?? hub.terminals.get("t1");
      if (m === "terminal.read") return { text: IDLE };
      if (m === "terminal.send") {
        tries.push(p.text);
        // (the old process's send never answers; release() ends it after the test, as that process's death would)
        if (w.hang) { w.hang = false; return new Promise((_, no) => { w.release = () => no(Object.assign(new Error("gone"), { kind: "unavailable" })); }); }
        if (w.refuse) throw Object.assign(new Error(w.refuse), { kind: "invalid_state" });
        sent.push(p.text);
        return { started: true };
      }
      throw new Error(`${m}: not in this test`);
    },
  };
  hub.terminals.set("t1", { ...record });
  const compat = new Compat() as any;
  compat.spaceList = [{ id: "sp1", machine: null, folder: "/srv/shop", assistant: "t1" }];
  compat.addrOf = (k: string) => (k === "p:sp1" ? "t1" : null);
  compat.tasksFor = () => [];
  compat.asks = { of: () => [], open: new Map() };
  return Object.assign(w, { hub, compat, become: (r: any) => hub.terminals.set("t1", { ...r }) });
}
const row = (cid: string, at: number, more: any = {}) => ({ addr: "t1", kind: "codex", body: `words of ${cid}`, cid, text: `words of ${cid}`, files: [], at, ...more });

// ---- a hold of any age, after a restart (#833, Codex's audit) ---------------------------------------------------------

test("off: a restart skips a held message older than a day, as before", async () => {
  onDisk([row("old-1", Date.now() - 2 * DAY)]);
  const w = space(RESTING);
  expect(await act(w.hub, { type: "send-state", cid: "old-1" }, w.compat)).toMatchObject({ state: "unknown" });
  await tick();
  expect(w.sent).toEqual([]);
});

test("on: a restart brings back a hold of any age: waiting, stalled since it was held, then in once", async () => {
  switchTo(true);
  const at = Date.now() - 2 * DAY;
  onDisk([row("old-2", at, { gated: true })]);
  const w = space(STARTING);
  const st: any = await act(w.hub, { type: "send-state", cid: "old-2" }, w.compat);
  expect(st).toMatchObject({ ok: true, state: "waiting", stalledSince: at });
  expect(st.why).toContain("starting");
  w.become(RESTING);
  await tick();
  await tick();
  expect(w.sent).toEqual(["words of old-2"]);
  await tick();
  expect(w.sent).toEqual(["words of old-2"]);
});

test("on: a message held for its start by herdr-core's refusal is kept across a restart", async () => {
  switchTo(true);
  const w = space(RESTING);
  w.refuse = STILL_STARTING;
  expect(await act(w.hub, { type: "send", chat: "p:sp1", text: "build the shop", cid: "s-1" }, w.compat)).toMatchObject({ waiting: true });
  forgetHeld();   // the service restarts
  expect(await act(w.hub, { type: "send-state", cid: "s-1" }, w.compat)).toMatchObject({ state: "waiting" });
  w.refuse = null;
  await tick();
  await tick();
  expect(w.sent).toEqual(["build the shop"]);
});

// ---- a restart mid-send (#921) ----------------------------------------------------------------------------------------

test("on: a restart while a held message was going in never types it again, and says it may have gone in", async () => {
  switchTo(true);
  const w = space(STARTING);
  expect(await act(w.hub, { type: "send", chat: "p:sp1", text: "build the shop", cid: "m-1" }, w.compat)).toMatchObject({ waiting: true });
  // it has begun: the held line dispatches it, and the service stops inside herdr-core's send (the words went)
  w.hang = true;
  w.become(RESTING);
  await tick();
  await tick();
  expect(w.tries).toEqual(["build the shop"]);
  expect(JSON.parse(readFileSync(HELD(), "utf8")).find((h: any) => h.cid === "m-1")?.going).toBeGreaterThan(0);
  forgetHeld();   // the service restarts on the same data folder
  const st: any = await act(w.hub, { type: "send-state", cid: "m-1" }, w.compat);
  expect(st.state).toBe("failed");
  expect(st.notSent).toBeUndefined();
  expect(st.error).toBe(MAY_HAVE_GONE);
  await tick();
  await tick();
  expect(w.tries).toEqual(["build the shop"]);
  // the same id again (the page's Send again of it): refused, never typed again
  await expect(act(w.hub, { type: "send", chat: "p:sp1", text: "build the shop", cid: "m-1" }, w.compat)).rejects.toThrow(MAY_HAVE_GONE);
  await tick();
  expect(w.tries).toEqual(["build the shop"]);
  expect(wentIn("m-1")).toBeNull();
  w.release();
});

// ---- no resume without a page (#921) ----------------------------------------------------------------------------------

test("on: after a restart, held messages go once their agent is free with no page and no action", async () => {
  switchTo(true);
  onDisk([row("r-1", Date.now() - 60_000, { gated: true })]);
  const w = space(RESTING);
  const list = new Map(w.hub.terminals);
  w.hub.terminals.clear();   // the service's start: herdr-core's list not read yet
  resumeHeld(w.hub, w.compat);
  await tick();
  expect(w.tries).toEqual([]);   // never failed as "not running" before the list is known
  for (const [k, v] of list) w.hub.terminals.set(k, v);
  await tick();
  await tick();
  await tick();
  expect(w.sent).toEqual(["words of r-1"]);
  expect(wentIn("r-1")).not.toBeNull();
});

// ---- the last dispatch (9c's follow-up) -------------------------------------------------------------------------------

test("off: the last dispatch types though herdr-core's own record shows a prompt, as before", async () => {
  const w = space(RESTING);
  w.fresh = ASKING;
  const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "hello", cid: "l-1" }, w.compat);
  expect(r.waiting).toBeUndefined();
  expect(w.sent).toEqual(["hello"]);
});

test("on: the last dispatch reads the agent afresh right before it types: a prompt that opened is never typed into", async () => {
  switchTo(true);
  const w = space(RESTING);
  w.fresh = ASKING;   // the subscription still says resting; herdr-core, asked last thing, says its prompt is open
  const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "hello", cid: "l-2" }, w.compat);
  expect(r).toMatchObject({ ok: true, waiting: true });
  expect(w.tries).toEqual([]);
  await tick();
  expect(w.tries).toEqual([]);
  w.fresh = null;   // answered
  await tick();
  await tick();
  await tick();
  expect(w.sent).toEqual(["hello"]);
});

// ---- review round 1's blockers ---------------------------------------------------------------------------------------

test("on: a page asking before herdr-core's list is read never fails a restored hold; it goes once the list comes", async () => {
  switchTo(true);
  onDisk([row("b-1", Date.now() - 60_000, { gated: true })]);
  const w = space(RESTING);
  const list = new Map(w.hub.terminals);
  w.hub.terminals.clear();   // the service's start: the page asks first, herdr-core's list not read yet
  expect(await act(w.hub, { type: "send-state", cid: "b-1" }, w.compat)).toMatchObject({ state: "waiting" });
  await tick();
  await tick();
  expect(await act(w.hub, { type: "send-state", cid: "b-1" }, w.compat)).toMatchObject({ state: "waiting" });
  expect(w.tries).toEqual([]);
  for (const [k, v] of list) w.hub.terminals.set(k, v);
  await tick();
  await tick();
  await tick();
  expect(w.sent).toEqual(["words of b-1"]);
});

test("on: a held message refused for good stays failed across a restart, never unknown", async () => {
  switchTo(true);
  onDisk([row("b-2", Date.now() - 60_000, { gated: true })]);
  const w = space({ ...RESTING, state: "finished" });   // herdr-core's list read: its agent has ended
  await act(w.hub, { type: "send-state", cid: "b-2" }, w.compat);
  await tick();
  await tick();
  const st: any = await act(w.hub, { type: "send-state", cid: "b-2" }, w.compat);
  expect(st.state).toBe("failed");
  forgetHeld();   // the service restarts: what it knew in memory is gone
  forgetAll();
  expect(await act(w.hub, { type: "send-state", cid: "b-2" }, w.compat)).toMatchObject({ state: "failed", error: st.error });
});

test("on: a hold whose save fails is not acknowledged as waiting, and one whose going-in mark can't be saved is not typed", async () => {
  switchTo(true);
  const { chmodSync } = await import("node:fs");
  const data = join(dir, "data");
  const w = space(STARTING);
  chmodSync(data, 0o555);
  try {
    await expect(act(w.hub, { type: "send", chat: "p:sp1", text: "build the shop", cid: "v-1" }, w.compat)).rejects.toThrow(/not saved/i);
  } finally { chmodSync(data, 0o755); }
  expect(await act(w.hub, { type: "send-state", cid: "v-1" }, w.compat)).toMatchObject({ state: "failed" });
  // held and saved; then its going-in mark can't be saved as it would leave: it stays held, nothing typed
  expect(await act(w.hub, { type: "send", chat: "p:sp1", text: "fix the cart", cid: "v-2" }, w.compat)).toMatchObject({ waiting: true });
  chmodSync(data, 0o555);
  try {
    w.become(RESTING);
    await tick();
    await tick();
    expect(w.tries).toEqual([]);
    expect(await act(w.hub, { type: "send-state", cid: "v-2" }, w.compat)).toMatchObject({ state: "waiting" });
  } finally { chmodSync(data, 0o755); }
  await tick();
  await tick();
  expect(w.sent).toEqual(["fix the cart"]);
});

test("a going-in row is refused before any route (an ended Assistant's restart too), and kept so with the switch off", async () => {
  switchTo(true);
  onDisk([row("g-1", Date.now() - 60_000, { gated: true, going: Date.now() - 30_000 })]);
  const w = space({ ...RESTING, state: "finished" });   // a send to it would start the Assistant again
  await expect(act(w.hub, { type: "send", chat: "p:sp1", text: "words of g-1", cid: "g-1" }, w.compat)).rejects.toThrow(MAY_HAVE_GONE);
  switchTo(false);
  forgetHeld();
  forgetAll();
  w.become(RESTING);
  expect(await act(w.hub, { type: "send-state", cid: "g-1" }, w.compat)).toMatchObject({ state: "failed", error: MAY_HAVE_GONE });
  await tick();
  await tick();
  expect(w.tries).toEqual([]);
  await expect(act(w.hub, { type: "send", chat: "p:sp1", text: "words of g-1", cid: "g-1" }, w.compat)).rejects.toThrow(MAY_HAVE_GONE);
  expect(w.tries).toEqual([]);
});
