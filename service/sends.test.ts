// Layer 12c (docs/specs/layers/12-the-page.md, "12c"): the developer's own chat message from the page goes through
// Delivery's record, behind the Conversations and marks switch (off). Through the page's send (act) on a fake core link,
// with the real shepherdr-task on a throwaway store: recorded before it is typed, its mark moved as the send goes, read
// back as the page reads it (`shepherdr-task messages --json`). The expected marks are written by hand.
import { afterAll, beforeAll, beforeEach, expect, setDefaultTimeout, test } from "bun:test";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Compat } from "./compat.ts";
import { Hub } from "./hub.ts";
import { act, forgetHeld } from "./actions.ts";
import { forgetAll } from "./send-once.ts";
import { boxWatch, wholeIn } from "./box-watch.ts";
import { recipientOf, Sends, sends } from "./sends.ts";
import { spawnSync } from "./spawn.ts";

setDefaultTimeout(30_000);
const TASK = join(import.meta.dir, "..", "mods", "tasks", "bin", "shepherdr-task");
const SPACE = { "shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp1", "shepherdr.space": "sp1", "shepherdr.agent": "codex" };
const IDLE = "● ready\n────\n› \n────\n";
const RESTING: any = { address: "t1", state: "live", agent: "codex", argv: ["codex"], foreground: { name: "codex", argv: ["codex"], pid: 10 }, status: { state: "idle", app: "codex" }, turn: 1, labels: SPACE };

const VARS = ["SHEPHERDR_HC", "SHEPHERDR_TASK_SETTINGS", "SHEPHERDR_HERDR_TASK", "SHEPHERDR_TASK_STORE", "SHEPHERDR_DATA"];
const was: Record<string, string | undefined> = {};
let dir = "", settings = "";
beforeAll(() => {
  for (const k of VARS) was[k] = process.env[k];
  dir = mkdtempSync(join(tmpdir(), "sends-"));
  const hc = join(dir, "hc");
  settings = join(dir, "settings.json");
  writeFileSync(join(dir, "screen"), IDLE);
  writeFileSync(hc, `#!/bin/sh\nif [ "$1" = read ]; then cat ${JSON.stringify(join(dir, "screen"))}; exit 0; fi\necho "hc $1: not in this test" >&2\nexit 1\n`, { mode: 0o755 });
  process.env.SHEPHERDR_HC = hc;
  process.env.SHEPHERDR_TASK_SETTINGS = settings;
  process.env.SHEPHERDR_HERDR_TASK = TASK;
  process.env.SHEPHERDR_DATA = join(dir, "data");
  mkdirSync(join(dir, "data"));
});
afterAll(() => {
  for (const k of VARS) if (was[k] === undefined) delete process.env[k]; else process.env[k] = was[k];
  rmSync(dir, { recursive: true, force: true });
});
let n = 0;
beforeEach(() => {
  // a fresh store for each test
  process.env.SHEPHERDR_TASK_STORE = join(dir, `store-${++n}`);
  forgetAll();
  forgetHeld(true);
  switchTo(true);
});
const switchTo = (on: boolean) => writeFileSync(settings, JSON.stringify({ everywhere: { plugins_on: on ? ["conversations"] : [] } }));

/** each chat message the store holds: its id, words and its one mark, as the page's read gives it */
function store(): { id: string; body: string; state: string; cause?: string; seen: string }[] {
  const r = spawnSync(["python3", TASK, "messages", "--json"], { env: process.env });
  const got = JSON.parse(r.stdout.toString() || "{}");
  return (got.conversations ?? []).flatMap((c: any) => c.messages.map((m: any) => {
    const [mk] = Object.values(m.marks) as any[];
    return { id: m.id, body: m.body, state: mk.state, seen: mk.seen, ...(mk.cause ? { cause: mk.cause } : {}) };
  }));
}

/** a space whose Assistant (t1, Codex) rests; `seenAtSend`: what the store held when each send reached the terminal */
function space(o: { asks?: boolean; refuse?: boolean } = {}) {
  const sent: string[] = [];
  const seenAtSend: ReturnType<typeof store>[] = [];
  const hub = new Hub("hc");
  (hub as any).client = {
    call: async (m: string, p: any) => {
      if (m === "terminal.get") return hub.terminals.get("t1");
      if (m === "terminal.read") return { text: IDLE };
      if (m === "terminal.send") {
        seenAtSend.push(store());
        if (o.refuse) throw new Error("terminal gone");
        sent.push(p.text);
        return { started: false };
      }
      throw new Error(`${m}: not in this test`);
    },
  };
  hub.terminals.set("t1", { ...RESTING });
  const compat = new Compat() as any;
  compat.spaceList = [{ id: "sp1", machine: null, folder: "/srv/shop", assistant: "t1" }];
  compat.addrOf = (k: string) => (k === "p:sp1" ? "t1" : null);
  compat.tasksFor = () => [];
  compat.asks = { of: () => (o.asks ? [{ id: "q1" }] : []), open: new Map() };
  return { hub, compat, sent, seenAtSend };
}
const send = (w: ReturnType<typeof space>, text: string, cid: string) => act(w.hub, { type: "send", chat: "p:sp1", text, cid }, w.compat);

test("the store's address of a chat's agent: a space's Assistant, a task's worker; another machine's: none yet", () => {
  expect(recipientOf("p:sp1")).toBe("assistant:sp1");
  expect(recipientOf("SHOP-7/worker")).toBe("worker:SHOP-7");
  expect(recipientOf("p:mini:sp1")).toBeNull();
  expect(recipientOf("mini:SHOP-7/worker")).toBeNull();
});

test("off: nothing is recorded, and the send goes as before", async () => {
  switchTo(false);
  const w = space();
  expect(await send(w, "Fix the login page", "s-off")).toMatchObject({ ok: true });
  expect(w.sent).toEqual(["Fix the login page"]);
  expect(store()).toEqual([]);
});

test("on: recorded before it is typed (Sending), then typed: Not yet confirmed, never Delivered on a try alone", async () => {
  const w = space();
  expect(await send(w, "Fix the login page", "s-1")).toMatchObject({ ok: true });
  expect(w.seenAtSend[0]).toEqual([{ id: "chat:s-1", body: "Fix the login page", state: "pending", seen: "not-yet-confirmed" }]);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:s-1", state: "typed", seen: "not-yet-confirmed" }]);
});

test("on: its agent took it in (box-watch's receipt): delivered", async () => {
  const w = space();
  await send(w, "Fix the login page", "s-2");
  // (box-watch's own rule is box-watch.test.ts's: here, the hook as act bound it)
  boxWatch.onTaken?.("s-2");
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:s-2", state: "taken", seen: "delivered" }]);
});

test("on: held while its agent's question is open, with that cause, and nothing typed", async () => {
  const w = space({ asks: true });
  expect(await send(w, "Fix the login page", "s-3")).toMatchObject({ ok: true, waiting: true });
  await sends.idle();
  expect(w.sent).toEqual([]);
  expect(store()).toMatchObject([{ id: "chat:s-3", state: "held", cause: "prompt-open", seen: "not-yet-confirmed" }]);
});

test("on: a send the terminal refused is not delivered, and Send again is the same message, tried afresh", async () => {
  const w = space({ refuse: true });
  await expect(send(w, "Fix the login page", "s-4")).rejects.toThrow();
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:s-4", state: "failed", seen: "not-delivered" }]);
  const again = space();
  await send(again, "Fix the login page", "s-4");
  expect(again.seenAtSend[0]).toMatchObject([{ id: "chat:s-4", state: "pending" }]);
  expect(again.sent).toEqual(["Fix the login page"]);
});

test("on: a send the store refuses is refused, with its words, and nothing is typed", async () => {
  const w = space();
  await send(w, "Fix the login page", "s-5");
  // (the page's own kept answer gone, as for an older page that reused its id: only the store knows it)
  forgetAll();
  rmSync(join(dir, "data", "sent.json"), { force: true });
  const other = space();
  // a plain no that says nothing was typed: the page shows it Not delivered, with Send again
  const r: any = await send(other, "Other words under the same id", "s-5");
  expect(r).toMatchObject({ ok: false, notSent: true });
  expect(r.error).toContain("Not sent");
  expect(other.sent).toEqual([]);
});

test("the moves of one message reach the store in the order the send made them", async () => {
  const calls: string[] = [];
  const s = new Sends(async (args) => {
    await Bun.sleep(args[0] === "held" ? 30 : 0);
    calls.push(args[0]!);
    return { code: 0, stdout: '{"ok":true}' };
  }, () => true);
  void s.move("c", "held", { cause: "working" });
  await s.move("c", "typed");
  expect(calls).toEqual(["held", "typed"]);
});

test("off, or a chat on another machine: the store is never asked", async () => {
  const calls: string[][] = [];
  const run = async (a: string[]) => (calls.push(a), { code: 0, stdout: '{"ok":true}' });
  expect(await new Sends(run, () => false).record("p:sp1", "c", "hi")).toBe(false);
  expect(await new Sends(run, () => true).record("p:mini:sp1", "c", "hi")).toBe(false);
  await new Sends(run, () => false).move("c", "typed");
  expect(calls).toEqual([]);
});

test("Delivered only on the log's message of these very words, never a longer one that starts with them", () => {
  const words = "Please rename the checkout button to Pay now and keep its colour the same as before";
  const w = { text: words, body: words, at: 1_000_000, prior: undefined };
  const longer = [{ id: "u1", kind: "user", text: `${words}, and also move it to the top of the page`, at: 1_000_100 }, { id: "a1", kind: "agent", text: "On it.", at: 1_000_200 }];
  expect(wholeIn(longer, w)).toBe(false);
  expect(wholeIn([{ ...longer[0]!, text: words }, longer[1]!], w)).toBe(true);
  // what was typed (a reply's quote above the words): that is this send's too
  const body = `> an earlier line\n\n${words}`;
  expect(wholeIn([{ ...longer[0]!, text: body }, longer[1]!], { ...w, body })).toBe(true);
  // the message of these words from before it went (its receipt) is not this one
  expect(wholeIn([{ ...longer[0]!, text: words }], { ...w, prior: "u1" })).toBe(false);
});
