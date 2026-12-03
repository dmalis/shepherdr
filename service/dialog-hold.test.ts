// Task "Messages held while a dialog is open": the Assistant's Claude Code opened its own dialog ("Teach auto mode
// about your environment?") while hc said idle; the person's next message was typed into it and marked as gone in,
// though it was never read. Now its screen is read right before anything is typed (core/send.js sendTyped): while its
// own dialog is open the message waits, not delivered, since when, nothing typed and no key pressed, and it goes once
// the person closes the dialog, with the same id, once. Fake data and a fake hc, no real core.
import { afterAll, beforeAll, beforeEach, expect, setDefaultTimeout, test } from "bun:test";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Compat } from "./compat.ts";
import { Hub } from "./hub.ts";
import { askRecap, forgetAsks } from "./recap.ts";
import { act, forgetHeld } from "./actions.ts";
import { forgetAll, noteFailed, wentIn } from "./send-once.ts";
import { DIALOG_FIRST, WAITS_ANSWER } from "../core/asking.js";
import { refusal, sendBody } from "../core/send.js";

setDefaultTimeout(30_000);
const tick = () => Bun.sleep(2400);
const SPACE = { "shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp1", "shepherdr.space": "sp1", "shepherdr.agent": "codex" };
const TEACH = "● done\n\n Teach auto mode about your environment?\n\n ❯ 1. Yes\n   2. No, don't ask again\n\n Enter to confirm · Esc to cancel\n";
const IDLE = "● done\n────\n› \n────\n";

// Claude Code's box still holding a message of ours (its Enter not taken), and empty
const BOX = "● done\n────────\n❯ ship it\n────────\n";
const EMPTY_BOX = "● done\n────────\n❯ \n────────\n";

let dir = "", screen = "", keyLog = "", prevHc: string | undefined;
beforeAll(() => {
  dir = mkdtempSync(join(tmpdir(), "dialog-hold-"));
  screen = join(dir, "screen");
  keyLog = join(dir, "keys");
  const hc = join(dir, "hc");
  // hc read prints the screen file; hc keys is logged and Claude Code takes its box in (the screen's box empties);
  // every other call fails loudly (nothing else may reach hc here)
  writeFileSync(hc, `#!/bin/sh\nif [ "$1" = read ]; then cat ${JSON.stringify(screen)}; exit 0; fi\n` +
    `if [ "$1" = keys ]; then echo "$*" >> ${JSON.stringify(keyLog)}; printf '%s' ${JSON.stringify(EMPTY_BOX)} > ${JSON.stringify(screen)}; exit 0; fi\n` +
    `echo "hc $1: not in this test" >&2\nexit 1\n`, { mode: 0o755 });
  prevHc = process.env.SHEPHERDR_HC;
  process.env.SHEPHERDR_HC = hc;
});
afterAll(() => {
  if (prevHc === undefined) delete process.env.SHEPHERDR_HC; else process.env.SHEPHERDR_HC = prevHc;
  rmSync(dir, { recursive: true, force: true });
});
beforeEach(() => { forgetAll(); forgetHeld(true); });

function world(agent = "codex") {
  const sent: string[] = [], keys: string[] = [];
  const t: any = { address: "t1", state: "live", argv: [agent], foreground: { name: agent }, status: { state: "idle" }, labels: { ...SPACE, "shepherdr.agent": agent } };
  const hub: any = {
    terminals: new Map<string, any>([["t1", t]]),
    on: () => () => {},
    front: async () => "agent",
    call: async () => { throw new Error("no machine.exec here"); },
    keys: async (_a: string, k: string) => { keys.push(k); return { code: 0, stdout: "", stderr: "" }; },
    send: async (_a: string, text: string) => { sent.push(text); return { code: 0, stdout: "{}", stderr: "" }; },
  };
  const compat = new Compat() as any;
  compat.spaceList = [{ id: "sp1", machine: null, folder: "/srv/shop", assistant: "t1" }];
  compat.addrOf = (k: string) => (k === "p:sp1" ? "t1" : null);
  compat.tasksFor = () => [];
  compat.asks = { of: () => [], open: new Map() };
  return { hub, compat, sent, keys };
}

test("its own dialog open while it says idle: not delivered, since when; it goes once the dialog closes, once", async () => {
  writeFileSync(screen, TEACH);
  const w = world();
  const before = Date.now();
  const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "and the next step", cid: "dlg-1" }, w.compat);
  expect(r).toMatchObject({ ok: true, waiting: true, waitsFor: WAITS_ANSWER });
  expect(r.dialogSince).toBeGreaterThanOrEqual(before);
  // asked about by its id: still waiting on the dialog, since the same time; never "went"
  await tick();
  const s: any = await act(w.hub, { type: "send-state", cid: "dlg-1" }, w.compat);
  expect(s).toMatchObject({ state: "waiting", waitsFor: WAITS_ANSWER, dialogSince: r.dialogSince });
  expect(wentIn("dlg-1")).toBeNull();
  expect(w.sent).toEqual([]);
  expect(w.keys).toEqual([]);
  // the same send again (a page asking again): the same one, never a second
  expect(await act(w.hub, { type: "send", chat: "p:sp1", text: "and the next step", cid: "dlg-1" }, w.compat)).toMatchObject({ waiting: true, dialogSince: r.dialogSince });
  // the person closed it in its terminal: it goes, once
  writeFileSync(screen, IDLE);
  await tick();
  await tick();
  expect(w.sent).toEqual(["and the next step"]);
  expect(wentIn("dlg-1")).not.toBeNull();
  expect(w.keys).toEqual([]);
  await tick();
  expect(w.sent).toEqual(["and the next step"]);
});

// #833, layer 9 (Feedback 35ab48e91f): a second message to an agent already held on its dialog returned before any
// screen read, so it waited with no reason and no since-when. It says the same dialog, since it was first seen, and
// goes after the first, once each.
test("a second message to an agent already held on its dialog says that dialog and since when", async () => {
  writeFileSync(screen, TEACH);
  const w = world();
  const first: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "first", cid: "dlg-a" }, w.compat);
  expect(first.dialogSince).toBeGreaterThan(0);
  const second: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "second", cid: "dlg-b" }, w.compat);
  expect(second).toMatchObject({ ok: true, waiting: true, waitsFor: WAITS_ANSWER, dialogSince: first.dialogSince });
  await tick();
  const s: any = await act(w.hub, { type: "send-state", cid: "dlg-b" }, w.compat);
  expect(s).toMatchObject({ state: "waiting", waitsFor: WAITS_ANSWER, dialogSince: first.dialogSince });
  writeFileSync(screen, IDLE);
  await tick();
  await tick();
  await tick();
  expect(w.sent).toEqual(["first", "second"]);
});

test("no dialog on its screen: it goes at once, as before", async () => {
  writeFileSync(screen, IDLE);
  const w = world();
  const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "hello", cid: "dlg-2" }, w.compat);
  expect(r.ok).toBe(true);
  expect(r.waiting).toBeUndefined();
  expect(w.sent).toEqual(["hello"]);
});

// Review round 1: a Retry (its last try stayed in Claude Code's box) that meets its dialog is held; once the dialog
// closes it gets only its Enter (core/send.js sendTyped again), never its words pasted a second time.
test("a Retry held on its dialog: once the dialog closes, only its Enter, never typed twice", async () => {
  rmSync(keyLog, { force: true });
  writeFileSync(screen, TEACH);
  const w = world("claude");
  // its first try stayed in the box: the same id sent again is its Retry
  noteFailed("t1", "dlg-3", "It stayed in the agent's message box.", true);
  const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "ship it", cid: "dlg-3" }, w.compat);
  expect(r).toMatchObject({ ok: true, waiting: true });
  expect(r.dialogSince).toBeGreaterThan(0);
  // the person closed the dialog; the first try's words are still in the box
  writeFileSync(screen, BOX);
  await tick();
  await tick();
  expect(w.sent).toEqual([]);
  expect(existsSync(keyLog) ? readFileSync(keyLog, "utf8").trim().split("\n") : []).toEqual(["keys t1 enter"]);
  expect(wentIn("dlg-3")).not.toBeNull();
});

// Review round 1: every send leaves through Hub.send (a recap, a reaction, a secret's line, a notice), and its last
// read before terminal.send refuses on the agent's own dialog too, not only on Codex's rate-limit menu.
test("Hub.send's last read: its own dialog open, nothing typed, refused as its dialog; a plain screen goes", async () => {
  const T = { address: "t7", state: "live", agent: "claude", labels: {}, status: { state: "idle", app: "claude" }, foreground: { name: "claude", argv: ["claude"], pid: 10 } };
  const on = (text: string) => {
    const hub = new Hub("hc"), calls: string[] = [];
    (hub as any).client = { call: async (m: string) => { calls.push(m); return m === "terminal.get" ? T : m === "terminal.read" ? { text } : { started: true }; } };
    hub.terminals.set("t7", T as any);
    return { hub, calls };
  };
  const shut = on(TEACH);
  expect(refusal(await shut.hub.send("t7", "recap please"))).toEqual({ kind: "blocked", message: DIALOG_FIRST });
  expect(shut.calls).not.toContain("terminal.send");
  // a direct caller: a recap asked of it is refused in those words, nothing typed
  forgetAsks();
  await expect(askRecap(shut.hub, "t7", [{ kind: "agent" }])).rejects.toThrow(DIALOG_FIRST);
  expect(shut.calls).not.toContain("terminal.send");
  // what core/send.js makes of that refusal: held on its dialog, as when it read the dialog itself
  const io = { hc: (a: string[]) => a[0] === "send" ? shut.hub.send(a[1], a[2]) : Promise.resolve({ code: 1, stdout: "", stderr: "" }), sleep: async () => {}, status: () => "idle" };
  expect(await sendBody(io, "t7", "codex", "recap please")).toMatchObject({ asking: true, dialog: true });
  const open = on(EMPTY_BOX);
  expect((await open.hub.send("t7", "recap please")).code).toBe(0);
  expect(open.calls).toContain("terminal.send");
});
