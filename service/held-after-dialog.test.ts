// Task "Held first message after a dialog": a new space's Assistant (Claude Code) showed its folder-trust dialog; the
// developer's messages sent meanwhile waited over the box, the dialog was answered in its terminal, and Claude Code sat
// idle at its empty prompt while the messages stayed held for good. herdr-core keeps that agent's record as
// `first_message: {sent: false}` (it couldn't hand its first message in while the dialog was up, and never tries again),
// and Agent state read idle at turn 0 with it as "starting": the send gate's last look (Hub.send) refused every try.
// Now: once the dialog is answered anywhere, what waited goes in by itself, in order, once; across a restart too, and
// rows held by the code before this fix as well; one still held past its limit says why and since when, with Send now.
// Fake data, a fake hc (screen reads) and a fake core link that records every terminal.send; no real core.
import { afterAll, beforeAll, beforeEach, expect, setDefaultTimeout, test } from "bun:test";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Compat } from "./compat.ts";
import { Hub } from "./hub.ts";
import { act, CAUSE_UNKNOWN, firstWhenIdle, forgetFirsts, forgetHeld, HELD_LIMIT_MS, resumeHeld } from "./actions.ts";
import { forgetAll, wentIn } from "./send-once.ts";
import { SWITCH } from "./send-gate.ts";
import { WAITS_ANSWER } from "../core/asking.js";

setDefaultTimeout(60_000);
const tick = () => Bun.sleep(2400);
const SPACE = { "shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp1", "shepherdr.space": "sp1", "shepherdr.agent": "claude" };
// Claude Code 2.1.337's trust dialog, and its empty prompt once it is answered (its box's placeholder in it)
const TRUST_SCREEN = "\n Accessing workspace:\n\n /srv/watch\n\n Quick safety check: Is this a project you created or one you trust?\n\n" +
  " ❯ 1. Yes, I trust this folder\n   2. No, exit\n\n Enter to confirm · Esc to cancel\n";
const PROMPT = " ▐▛███▜▌   Claude Code v2.1.337\n\n────────\n❯ Try \"create a util logging.py that…\"\n────────\n  Model: Opus | Ctx: 0\n";
// herdr-core's record of it, as the live one read: its trust dialog reported as blocked, then idle at turn 0 with its
// first message unsent for good
const UNSENT = { sent: false, reason: "t1 is blocked (permission); typing would answer its dialog; read its screen first (hc read t1), or --force" };
const BASE: any = { address: "t1", state: "live", agent: "claude", argv: ["claude"], foreground: { name: "claude", argv: ["claude"], pid: 10 }, turn: 0, labels: SPACE, first_message: UNSENT };
const TRUST: any = { ...BASE, status: { app: "claude-code", kind: "permission", msg: "trust this folder", state: "blocked" } };
const IDLE: any = { ...BASE, status: { app: "claude-code", state: "idle" }, status_ms: 100 };
const LONG = "WatchRemote: build the working MVP\n\nDo not just produce a plan. Implement the entire working product.";

let dir = "", settings = "", screen = "";
const prev: Record<string, string | undefined> = {};
beforeAll(() => {
  dir = mkdtempSync(join(tmpdir(), "held-after-dialog-"));
  mkdirSync(join(dir, "data"), { recursive: true });
  screen = join(dir, "screen");
  const hc = join(dir, "hc");
  settings = join(dir, "settings.json");
  // hc read prints the screen file; every other call fails loudly (nothing else may reach hc here)
  writeFileSync(hc, `#!/bin/sh\nif [ "$1" = read ]; then cat ${JSON.stringify(screen)}; exit 0; fi\necho "hc $1: not in this test" >&2\nexit 1\n`, { mode: 0o755 });
  for (const [k, v] of Object.entries({ SHEPHERDR_HC: hc, SHEPHERDR_TASK_SETTINGS: settings, SHEPHERDR_DATA: join(dir, "data") })) {
    prev[k] = process.env[k];
    process.env[k] = v;
  }
});
afterAll(() => {
  for (const [k, v] of Object.entries(prev)) if (v === undefined) delete process.env[k]; else process.env[k] = v;
  rmSync(dir, { recursive: true, force: true });
});
beforeEach(() => { forgetAll(); forgetHeld(true); forgetFirsts(true); switchTo(true); });

const switchTo = (on: boolean) => writeFileSync(settings, JSON.stringify({ everywhere: { plugins_on: on ? [SWITCH] : [] } }));
const HELD = () => join(dir, "data", "held.json");

/** A new space's Assistant (t1, Claude Code) in `record`: the real Hub.send over a fake core link, herdr-core's own
 *  record (terminal.get, the last look) the same as the subscription's, its screen the screen file. */
function space(record: any, shown: string) {
  const sent: string[] = [];
  writeFileSync(screen, shown);
  const hub = new Hub("hc");
  (hub as any).client = {
    call: async (m: string, p: any) => {
      if (m === "terminal.get") return hub.terminals.get("t1");
      if (m === "terminal.read") return { text: await Bun.file(screen).text() };
      if (m === "terminal.send") { sent.push(p.text); return { started: true }; }
      throw new Error(`${m}: not in this test`);
    },
  };
  hub.terminals.set("t1", { ...record });
  const compat = new Compat() as any;
  compat.spaceList = [{ id: "sp1", machine: null, folder: "/srv/watch", assistant: "t1" }];
  compat.addrOf = (k: string) => (k === "p:sp1" ? "t1" : null);
  compat.tasksFor = () => [];
  compat.asks = { of: () => [], open: new Map() };
  // the developer answers the dialog in its terminal: herdr-core says idle, its first message still unsent
  const answered = () => { hub.terminals.set("t1", { ...IDLE }); writeFileSync(screen, PROMPT); };
  return { hub, compat, sent, answered };
}

for (const on of [true, false]) {
  test(`${on ? "on" : "off"}: sent while its trust dialog is open, answered in its terminal, it idle at turn 0: both go, in order, once`, async () => {
    switchTo(on);
    const w = space(TRUST, TRUST_SCREEN);
    const a: any = await act(w.hub, { type: "send", chat: "p:sp1", text: LONG, cid: `h-1-${on}` }, w.compat);
    const b: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "Ok?", cid: `h-2-${on}` }, w.compat);
    expect(a).toMatchObject({ ok: true, waiting: true, waitsFor: WAITS_ANSWER });
    expect(b).toMatchObject({ ok: true, waiting: true });
    await tick();
    expect(w.sent).toEqual([]);   // nothing typed into its dialog
    w.answered();
    for (let i = 0; i < 4 && w.sent.length < 2; i++) await tick();
    expect(w.sent).toEqual([LONG, "Ok?"]);
    expect(wentIn(`h-1-${on}`)).not.toBeNull();
    expect(wentIn(`h-2-${on}`)).not.toBeNull();
    await tick();
    expect(w.sent).toEqual([LONG, "Ok?"]);
  });
}

test("a service restart between the dialog and its answer: both still go, in order, once", async () => {
  const w = space(TRUST, TRUST_SCREEN);
  await act(w.hub, { type: "send", chat: "p:sp1", text: LONG, cid: "r-1" }, w.compat);
  await act(w.hub, { type: "send", chat: "p:sp1", text: "Ok?", cid: "r-2" }, w.compat);
  // the service stops (what waits is on disk), the dialog is answered meanwhile, and the new service starts
  forgetHeld();
  w.answered();
  resumeHeld(w.hub, w.compat);
  for (let i = 0; i < 4 && w.sent.length < 2; i++) await tick();
  expect(w.sent).toEqual([LONG, "Ok?"]);
  await tick();
  expect(w.sent).toEqual([LONG, "Ok?"]);
});

for (const on of [true, false]) {
  test(`${on ? "on" : "off"}: rows held by the code before this fix go by themselves once the new service starts, its agent idle with no dialog`, async () => {
    switchTo(on);
    const at = Date.now() - 60_000;
    // held.json as the live service wrote it: plain rows, no dialog, starting or atStart flags
    writeFileSync(HELD(), JSON.stringify([
      { addr: "t1", kind: "claude", body: "Ok?", cid: `old-2-${on}`, text: "Ok?", files: [], at },
      { addr: "t1", kind: "claude", body: LONG, cid: `old-1-${on}`, text: LONG, files: [], at: at + 6000 },
    ]));
    const w = space(IDLE, PROMPT);
    resumeHeld(w.hub, w.compat);
    for (let i = 0; i < 4 && w.sent.length < 2; i++) await tick();
    // the order they were held in, each once
    expect(w.sent).toEqual(["Ok?", LONG]);
    await tick();
    expect(w.sent).toEqual(["Ok?", LONG]);
  });
}

test("one still held past its limit says why and since when, and Send now never types it into a question", async () => {
  const at = Date.now() - HELD_LIMIT_MS - 60_000;
  // its agent asks: blocked on a permission (a hook ask's card would say so too)
  const ASKS: any = { ...BASE, first_message: undefined, turn: 3, status: { app: "claude-code", kind: "permission", state: "blocked" } };
  writeFileSync(HELD(), JSON.stringify([{ addr: "t1", kind: "claude", body: "next", cid: "s-1", text: "next", files: [], at }]));
  const w = space(ASKS, PROMPT);
  resumeHeld(w.hub, w.compat);
  await tick();
  const s: any = await act(w.hub, { type: "send-state", cid: "s-1" }, w.compat);
  expect(s).toMatchObject({ state: "waiting", waitsFor: WAITS_ANSWER, stalledSince: at });
  expect(s.why).toContain("only the developer answers");
  await expect(act(w.hub, { type: "held-now", cid: "s-1" }, w.compat)).rejects.toThrow("Answer it in its terminal first.");
  expect(w.sent).toEqual([]);
});

test("held past its limit with nothing that names a cause: cause unknown, since when; Send now tries it at once", async () => {
  switchTo(false);
  const at = Date.now() - HELD_LIMIT_MS - 60_000;
  const RESTING: any = { ...BASE, first_message: undefined, turn: 2, status: { app: "claude-code", state: "idle" } };
  writeFileSync(HELD(), JSON.stringify([{ addr: "t1", kind: "claude", body: "next", cid: "u-1", text: "next", files: [], at }]));
  // its agent asks (a card), so it waits; the page asks about it past its limit
  const w = space(RESTING, PROMPT);
  let card = true;
  w.compat.asks = { of: () => (card ? [{ id: "q1" }] : []), open: new Map() };
  resumeHeld(w.hub, w.compat);
  await tick();
  expect(await act(w.hub, { type: "send-state", cid: "u-1" }, w.compat)).toMatchObject({ state: "waiting", stalledSince: at, why: CAUSE_UNKNOWN });
  // answered: it goes by itself, once
  card = false;
  for (let i = 0; i < 3 && !w.sent.length; i++) await tick();
  expect(w.sent).toEqual(["next"]);
});

test("its template's words held for its start go first, then the developer's message, each once", async () => {
  const w = space(TRUST, TRUST_SCREEN);
  // a new space: hc couldn't hand its Assistant its template's words (spaces.ts newSpace holds them)
  const timer = firstWhenIdle(w.hub, "t1", "You are this space's Assistant.", 300);
  await act(w.hub, { type: "send", chat: "p:sp1", text: "Ok?", cid: "f-1" }, w.compat);
  await tick();
  expect(w.sent).toEqual([]);
  w.answered();
  for (let i = 0; i < 4 && w.sent.length < 2; i++) await tick();
  clearInterval(timer);
  expect(w.sent).toEqual(["You are this space's Assistant.", "Ok?"]);
});
