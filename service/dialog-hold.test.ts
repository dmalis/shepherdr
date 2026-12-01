// Task "Messages held while a dialog is open": the Assistant's Claude Code opened its own dialog ("Teach auto mode
// about your environment?") while hc said idle; the person's next message was typed into it and marked as gone in,
// though it was never read. Now its screen is read right before anything is typed (core/send.js sendTyped): while its
// own dialog is open the message waits, not delivered, since when, nothing typed and no key pressed, and it goes once
// the person closes the dialog, with the same id, once. Fake data and a fake hc, no real core.
import { afterAll, beforeAll, beforeEach, expect, setDefaultTimeout, test } from "bun:test";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Compat } from "./compat.ts";
import { act, forgetHeld } from "./actions.ts";
import { forgetAll, wentIn } from "./send-once.ts";
import { WAITS_ANSWER } from "../core/asking.js";

setDefaultTimeout(30_000);
const tick = () => Bun.sleep(2400);
const SPACE = { "shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp1", "shepherdr.space": "sp1", "shepherdr.agent": "codex" };
const TEACH = "● done\n\n Teach auto mode about your environment?\n\n ❯ 1. Yes\n   2. No, don't ask again\n\n Enter to confirm · Esc to cancel\n";
const IDLE = "● done\n────\n› \n────\n";

let dir = "", screen = "", prevHc: string | undefined;
beforeAll(() => {
  dir = mkdtempSync(join(tmpdir(), "dialog-hold-"));
  screen = join(dir, "screen");
  const hc = join(dir, "hc");
  // hc read prints the screen file; every other call fails loudly (nothing else may reach hc here)
  writeFileSync(hc, `#!/bin/sh\nif [ "$1" = read ]; then cat ${JSON.stringify(screen)}; exit 0; fi\necho "hc $1: not in this test" >&2\nexit 1\n`, { mode: 0o755 });
  prevHc = process.env.SHEPHERDR_HC;
  process.env.SHEPHERDR_HC = hc;
});
afterAll(() => {
  if (prevHc === undefined) delete process.env.SHEPHERDR_HC; else process.env.SHEPHERDR_HC = prevHc;
  rmSync(dir, { recursive: true, force: true });
});
beforeEach(() => { forgetAll(); forgetHeld(true); });

function world() {
  const sent: string[] = [], keys: string[] = [];
  const t: any = { address: "t1", state: "live", argv: ["codex"], foreground: { name: "codex" }, status: { state: "idle" }, labels: { ...SPACE } };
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

test("no dialog on its screen: it goes at once, as before", async () => {
  writeFileSync(screen, IDLE);
  const w = world();
  const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "hello", cid: "dlg-2" }, w.compat);
  expect(r.ok).toBe(true);
  expect(r.waiting).toBeUndefined();
  expect(w.sent).toEqual(["hello"]);
});
