// dmalis/shepherdr#848 phase 2 part 3 (docs/specs/channels.md, "Part 3: the hold in the service"): while a project
// moves to the other channel (the move's hold, `git config --local shepherdr.moving`, shepherdr_task/project_move.py),
// the service neither starts nor messages its space's Assistant: the send is Not delivered with the hold's words and
// nothing reaches herdr-core; the page shows the same words in the message box's place. A space on another machine and
// a project not moving are as before.
import { afterAll, expect, test } from "bun:test";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Compat } from "./compat.ts";
import { act } from "./actions.ts";
import { assistantRefused, heldByMove, movingNow, MOVING_READ } from "./channel.ts";

const top = mkdtempSync(join(tmpdir(), "shep-hold-"));
afterAll(() => rmSync(top, { recursive: true, force: true }));
const repo = join(top, "proj"), sub = join(repo, "web");
mkdirSync(sub, { recursive: true });
const git = (...a: string[]) => Bun.spawnSync(["git", "-C", repo, ...a]);
git("init", "-q");
// hc: anything asked of herdr-core is recorded (a start, a send): a held project's Assistant gets none
const called = join(top, "hc-called"), hcFile = join(top, "hc");
writeFileSync(hcFile, `#!/bin/sh\necho "$@" >> "${called}"\necho '{"address":"t9","first_message":{"sent":true}}'\n`, { mode: 0o755 });
const hcWas = process.env.SHEPHERDR_HC;
process.env.SHEPHERDR_HC = hcFile;
afterAll(() => { if (hcWas === undefined) delete process.env.SHEPHERDR_HC; else process.env.SHEPHERDR_HC = hcWas; });

const WORDS = "This project is moving to Shepherdr Insiders: it takes work again once the move is done.";
const hub: any = { terminals: new Map(), on: () => () => {}, call: async () => { throw new Error("no core here"); }, send: async () => { throw new Error("typed"); } };
function world(assistant: string | null) {
  const compat = new Compat() as any;
  compat.spaceList = [{ id: "sp1", machine: null, folder: sub, assistant }, { id: "sp2", machine: "vm1", folder: sub, assistant: null }];
  if (assistant) { compat.chats.set("p:sp1", assistant); hub.terminals.set(assistant, { address: assistant, state: "live" }); }
  return compat;
}

test("a held project's space refuses its Assistant in words: Stable and Insiders alike, from a subfolder too", async () => {
  expect(await heldByMove({ folder: sub, machine: null })).toBeUndefined();
  git("config", "--local", "shepherdr.moving", "insiders");
  try {
    expect(await heldByMove({ folder: sub, machine: null })).toBe(WORDS);
    expect(await heldByMove({ folder: sub, machine: "vm1" })).toBeUndefined();   // the move is this machine's only
    expect(await assistantRefused({ label: "Stable", root: null }, { folder: sub, machine: null }, top, top)).toBe(WORDS);
    expect(await assistantRefused({ label: "Insiders", root: join(top, "root") }, { folder: repo, machine: null }, top, top)).toBe(WORDS);
  } finally { git("config", "--local", "--unset", "shepherdr.moving"); }
  expect(await assistantRefused({ label: "Stable", root: null }, { folder: sub, machine: null }, top, top)).toBeUndefined();
});

test("while it moves, a send neither starts its Assistant nor reaches a running one: Not delivered, with why", async () => {
  git("config", "--local", "shepherdr.moving", "insiders");
  try {
    for (const assistant of [null, "t1"]) {
      const compat = world(assistant);
      const r: any = await act(hub, { type: "send", chat: "p:sp1", text: "hello", cid: `c-${assistant}` }, compat);
      expect(r).toEqual({ ok: false, notSent: true, error: WORDS });
      // a restart (its menu's, a model change's, an update's) starts it again: refused the same way
      for (const type of ["agent-restart", "restart", "agent-update"])
        await expect(act(hub, { type, chat: "p:sp1", kind: "claude" }, compat)).rejects.toThrow(WORDS);
      // Send again on words left in its box goes to it too; Discard still works on them
      await expect(act(hub, { type: "unsent", chat: "p:sp1", cid: "x", do: "again" }, compat)).rejects.toThrow(WORDS);
      await expect(act(hub, { type: "unsent", chat: "p:sp1", cid: "x", do: "discard" }, compat)).rejects.not.toThrow(WORDS);
    }
    expect(existsSync(called)).toBe(false);
  } finally { git("config", "--local", "--unset", "shepherdr.moving"); }
});

test("once the move is done, the first message starts its Assistant as before", async () => {
  const r: any = await act(hub, { type: "send", chat: "p:sp1", text: "hello", cid: "c-after" }, world(null));
  expect(r?.notSent).toBeUndefined();
  expect(readFileSync(called, "utf8")).toContain("run");
});

test("the page shows the hold's words in the space's message box's place, read again within seconds", async () => {
  let changed = 0;
  const was = MOVING_READ.ms;
  expect(MOVING_READ.ms).toBeLessThanOrEqual(5_000);
  MOVING_READ.ms = 0;
  git("config", "--local", "shepherdr.moving", "insiders");
  try {
    movingNow(repo, () => changed++);
    for (let i = 0; i < 100 && !changed; i++) await Bun.sleep(20);
    expect(changed).toBe(1);   // a new answer rebuilds the snapshot
    expect(movingNow(repo, () => changed++)).toBe(WORDS);
    const main = readFileSync(join(import.meta.dir, "main.ts"), "utf8");
    expect(main).toMatch(/moving: \(p\) => \(p\.folder && p\.machine === snap\.host \? movingNow\(p\.folder/);
    const next = readFileSync(join(import.meta.dir, "next.ts"), "utf8");
    expect(next).toContain("...(moving ? { moving } : {})");
  } finally { MOVING_READ.ms = was; git("config", "--local", "--unset", "shepherdr.moving"); }
});
