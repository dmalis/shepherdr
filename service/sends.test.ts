// Layer 12c (docs/specs/layers/12-the-page.md, "12c"): the developer's own chat message from the page goes through
// Delivery's record, behind the Conversations and marks switch (off). Through the page's send (act) on a fake core link,
// with the real shepherdr-task on a throwaway store: recorded before it is typed, its mark moved as the send goes, read
// back as the page reads it (`shepherdr-task messages --json`). The expected marks are written by hand.
import { afterAll, beforeAll, beforeEach, expect, setDefaultTimeout, test } from "bun:test";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Compat } from "./compat.ts";
import { Hub } from "./hub.ts";
import { act, firstWhenIdle, forgetFirsts, forgetHeld, MAY_HAVE_GONE } from "./actions.ts";
import { forgetAll } from "./send-once.ts";
import { boxWatch, judge, wholeIn } from "./box-watch.ts";
import { AgentState } from "../web/shared/protocol-gen.ts";
import { HeldCause, maybeGoneOf, MAY_HAVE_STARTED, recipientOf, Sends, sends } from "./sends.ts";
import { appHome } from "./paths.ts";
import { spawnSync } from "./spawn.ts";

setDefaultTimeout(30_000);
const TASK = join(import.meta.dir, "..", "mods", "tasks", "bin", "shepherdr-task");
const SPACE = { "shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp1", "shepherdr.space": "sp1", "shepherdr.agent": "codex" };
const IDLE = "● ready\n────\n› \n────\n";
/** the Assistant's template as herdr-core keeps it: its words go before the developer's first message */
const TEMPLATE = "---\nname: assistant\ndescription: The Assistant\ncommand: codex\n---\nYou are the Assistant.\n";
const FIRST = (task: string) => `You are the Assistant.\n\n${task}`;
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
  // (put: a file copied to another machine lands at /remote/<its name>; run: a new Assistant starts as run.json says,
  // when a test wrote one)
  writeFileSync(hc, `#!/bin/sh\nif [ "$1" = read ]; then cat ${JSON.stringify(join(dir, "screen"))}; exit 0; fi\nif [ "$1" = put ]; then echo '{"path":"/remote/a.png"}'; exit 0; fi\nif [ "$1" = run ] && [ -f ${JSON.stringify(join(dir, "run.json"))} ]; then cat ${JSON.stringify(join(dir, "run.json"))}; exit 0; fi\nif [ "$1" = machine ] && [ -f ${JSON.stringify(join(dir, "machines.json"))} ]; then cat ${JSON.stringify(join(dir, "machines.json"))}; exit 0; fi\necho "hc $1: not in this test" >&2\nexit 1\n`, { mode: 0o755 });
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
  boxWatch.forget(true);
  forgetFirsts(true);
  rmSync(join(dir, "run.json"), { force: true });
  switchTo(true);
});
const switchTo = (on: boolean, also: string[] = []) => writeFileSync(settings, JSON.stringify({ everywhere: { plugins_on: [...(on ? ["conversations"] : []), ...also] } }));
const HELD = () => join(dir, "data", "held.json");
async function until(ok: () => boolean, ms = 8000) {
  for (const end = Date.now() + ms; Date.now() < end && !ok();) await Bun.sleep(50);
  expect(ok()).toBe(true);
}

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
function space(o: { asks?: boolean; refuse?: boolean; typing?: () => void } = {}) {
  const sent: string[] = [];
  const seenAtSend: ReturnType<typeof store>[] = [];
  const hub = new Hub("hc");
  (hub as any).client = {
    call: async (m: string, p: any) => {
      if (m === "terminal.get") return hub.terminals.get("t1");
      // (12e: a new Assistant's start reads its template there; anything else a start runs goes)
      if (m === "machine.exec") return { code: 0, stdout: Buffer.from(p.argv.join(" ").includes('cat "$dir/$1.md"') ? TEMPLATE : "").toString("base64"), stderr: "" };
      if (m === "terminal.read") return { text: IDLE };
      if (m === "terminal.send") {
        seenAtSend.push(store());
        o.typing?.();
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

test("the store's address of a chat's agent: a space's Assistant, a task's worker; on another machine, in its own store", () => {
  expect(recipientOf("p:sp1")).toBe("assistant:sp1");
  expect(recipientOf("SHOP-7/worker")).toBe("worker:SHOP-7");
  // 12d: that machine's store keeps it under the same address
  expect(recipientOf("p:mini:sp1")).toBe("assistant:sp1");
  expect(recipientOf("mini:SHOP-7/worker")).toBe("worker:SHOP-7");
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
  boxWatch.onTaken?.("s-2", "t1");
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

// Task "Delivered once the agent acts": watchremote's first prompt stayed held (Not yet confirmed) while its Assistant
// already worked on it: a held message's receipt was never looked for, only a typed one's.
test("on: a held message its agent took by another way is Delivered from its log, and never typed again", async () => {
  const w = space({ asks: true });
  const items: any[] = [];
  w.compat.reader = (a: string) => (a === "t1" ? { conv: { items } } : null);
  expect(await send(w, "Build the extension", "s-held")).toMatchObject({ ok: true, waiting: true });
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:s-held", state: "held", cause: "prompt-open" }]);
  // only its words in the log, nothing done after them (Claude Code handed them back to its box): still held
  const now = Date.now();
  items.push({ kind: "user", id: "u1", text: "Build the extension", at: now });
  await boxWatch.pass(true);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:s-held", state: "held" }]);
  // its agent at work after them: Delivered, out of the held line, and never typed by it
  items.push({ kind: "tools", id: "a1", at: now + 1 });
  await boxWatch.pass(true);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:s-held", state: "taken", seen: "delivered" }]);
  expect(await act(w.hub, { type: "send-state", cid: "s-held" }, w.compat)).toMatchObject({ state: "went" });
  expect(JSON.parse(readFileSync(HELD(), "utf8"))).toEqual([]);
  w.compat.asks = { of: () => [], open: new Map() };
  await Bun.sleep(1500);
  expect(w.sent).toEqual([]);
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

test("off, or a chat on another machine with no way there: the store is never asked", async () => {
  const calls: string[][] = [];
  const run = async (a: string[]) => (calls.push(a), { code: 0, stdout: '{"ok":true}' });
  expect(await new Sends(run, () => false).record("p:sp1", "c", "hi")).toBeNull();
  expect(await new Sends(run, () => true).record("p:mini:sp1", "c", "hi")).toBeNull();
  await new Sends(run, () => false).move("c", "typed");
  expect(calls).toEqual([]);
});

test("12d: another machine's chat is recorded in that machine's store, and its moves go there too", async () => {
  const here: string[][] = [], there: [string, string[], string | undefined][] = [];
  const s = new Sends(async (a) => (here.push(a), { code: 0, stdout: '{"ok":true}' }), () => true);
  s.there = async (m, argv, stdin) => (there.push([m, argv, stdin]), { code: 0, stdout: '{"ok":true,"marks":{"assistant:sp1":{"state":"pending","since":1}}}' });
  expect(await s.record("p:mini:sp1", "c1", "hi")).toEqual({ state: "pending", since: 1 });
  await s.move("c1", "typed");
  // one the service took up again after a restart (it no longer knows where it was recorded): by its agent's address
  await s.move("c2", "unknown", { why: "It may have gone in.", at: "mini/t5" });
  await s.move("c3", "typed", { at: "t1" });
  expect(there).toEqual([
    ["mini", ["chat-mark", "record", "c1", "--to", "assistant:sp1"], "hi"],
    ["mini", ["chat-mark", "typed", "c1"], undefined],
    ["mini", ["chat-mark", "unknown", "c2", "--why", "It may have gone in."], undefined],
  ]);
  expect(here).toEqual([["typed", "c3"]]);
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

// ---- 12d: the review's items (docs/specs/layers/12-the-page.md, "12d") ----------------------------------------------

/** the service stops and starts again: what it held in memory is gone, what it kept on disk is read again */
function restart() {
  forgetHeld();
  forgetAll();
}
const working = (w: ReturnType<typeof space>) => w.hub.terminals.set("t1", { ...RESTING, status: { state: "working", app: "codex" } });

test("on: a turn hold (Ctrl+Enter on a working agent) is kept across a restart, and goes once its agent rests", async () => {
  const w = space();
  working(w);
  expect(await act(w.hub, { type: "send", chat: "p:sp1", text: "Fix the login page", cid: "s-8", hold: true }, w.compat)).toMatchObject({ ok: true, waiting: true });
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:s-8", state: "held", cause: "working" }]);
  restart();
  // after the restart its agent rests: the first action takes the line up again, and it goes, once
  const after = space();
  await act(after.hub, { type: "send-state", cid: "s-8" }, after.compat);
  await until(() => after.sent.length > 0);
  expect(after.sent).toEqual(["Fix the login page"]);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:s-8", state: "typed" }]);
});

test("off: a turn hold stays in memory only, as before", async () => {
  switchTo(false);
  const w = space();
  working(w);
  await act(w.hub, { type: "send", chat: "p:sp1", text: "Fix the login page", cid: "s-off-2", hold: true }, w.compat);
  expect(existsSync(HELD()) ? readFileSync(HELD(), "utf8") : "").not.toContain("s-off-2");
});

test("on: a replay under the same id of one its agent took is never typed again, once the page's kept answer is gone", async () => {
  const w = space();
  await send(w, "Fix the login page", "s-9");
  boxWatch.onTaken?.("s-9", "t1");
  await sends.idle();
  // an hour later (sent.json keeps an answer an hour), or after it was lost: only the store knows it went
  forgetAll();
  rmSync(join(dir, "data", "sent.json"), { force: true });
  const again = space();
  expect(await send(again, "Fix the login page", "s-9")).toMatchObject({ ok: true, already: true });
  expect(again.sent).toEqual([]);
  expect(store()).toMatchObject([{ id: "chat:s-9", state: "taken" }]);
});

test("on, with safe delivery: one the service stopped while typing is unknown, never typed again under its id", async () => {
  switchTo(true, ["safe-delivery"]);
  const o: { asks?: boolean; typing?: () => void } = { asks: true };
  // what the disk held at the moment it was being typed: the service stops right there
  const atTyping = join(dir, "held-at-typing.json");
  o.typing = () => copyFileSync(HELD(), atTyping);
  const w = space(o);
  expect(await send(w, "Fix the login page", "s-10")).toMatchObject({ ok: true, waiting: true });
  o.asks = false;
  await until(() => w.sent.length > 0);
  await sends.idle();
  restart();
  copyFileSync(atTyping, HELD());
  const after = space();
  expect(await act(after.hub, { type: "send-state", cid: "s-10" }, after.compat)).toMatchObject({ state: "failed", error: MAY_HAVE_GONE });
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:s-10", state: "unknown", seen: "not-yet-confirmed" }]);
  await expect(send(after, "Fix the login page", "s-10")).rejects.toThrow(MAY_HAVE_GONE);
  // past the held line's own file and the page's kept answer (a day, an hour, or lost): the store still says so
  restart();
  rmSync(HELD(), { force: true });
  rmSync(join(dir, "data", "sent.json"), { force: true });
  await expect(send(after, "Fix the login page", "s-10")).rejects.toThrow(MAY_HAVE_GONE);
  expect(after.sent).toEqual([]);
});

// ---- 12d: sends that start their agent first (a new Assistant, an ended one, a stopped task's reply) -----------------

test("a send that starts its agent: recorded before it starts, Waiting (starting) meanwhile, then Not yet confirmed once it went in", async () => {
  let atStart: ReturnType<typeof store> = [];
  const r = await sends.starting("SHOP-7/worker", "st-1", "Carry on with the tests", async () => { atStart = store(); return { ok: true, started: true }; });
  expect(r).toMatchObject({ ok: true, started: true });
  // (its Waiting may reach the store a moment after the start began: the moves never slow the send)
  expect(atStart).toMatchObject([{ id: "chat:st-1", body: "Carry on with the tests", seen: "not-yet-confirmed" }]);
  expect(["pending", "held"]).toContain(atStart[0]!.state);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:st-1", state: "typed", seen: "not-yet-confirmed" }]);
});

test("a send whose agent didn't start: Not delivered, with why; Send again tries the same message afresh", async () => {
  await expect(sends.starting("p:sp1", "st-2", "Hello", async () => { throw new Error("Its agent didn't start."); })).rejects.toThrow("Its agent didn't start.");
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:st-2", state: "failed", seen: "not-delivered" }]);
  let started = 0;
  await sends.starting("p:sp1", "st-2", "Hello", async () => (started++, { ok: true }));
  expect(started).toBe(1);
});

test("a fresh Assistant hc couldn't hand its first message yet: Waiting (starting) until it goes", async () => {
  await sends.starting("p:sp1", "st-3", "Hello", async () => ({ ok: true, waiting: true }), (r) => !r.waiting);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:st-3", state: "held", cause: "starting" }]);
  void sends.move("st-3", "typed");
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:st-3", state: "typed" }]);
});

test("a replay of a start its agent took, or that may have gone in, never starts it again", async () => {
  await sends.starting("p:sp1", "st-4", "Hello", async () => ({ ok: true }));
  boxWatch.onTaken?.("st-4", "t1");
  void sends.move("st-4", "taken");
  await sends.idle();
  let started = 0;
  expect(await sends.starting("p:sp1", "st-4", "Hello", async () => (started++, { ok: true }))).toMatchObject({ ok: true, already: true });
  await sends.starting("p:sp1", "st-5", "Hi", async () => ({ ok: true }));
  void sends.move("st-5", "unknown", { why: MAY_HAVE_GONE });
  await sends.idle();
  await expect(sends.starting("p:sp1", "st-5", "Hi", async () => (started++, { ok: true }))).rejects.toThrow(MAY_HAVE_GONE);
  expect(started).toBe(0);
});

test("off: a send that starts its agent starts it as before, with nothing recorded", async () => {
  switchTo(false);
  expect(await sends.starting("p:sp1", "st-6", "Hello", async () => ({ ok: true, started: true }))).toMatchObject({ ok: true, started: true });
  expect(store()).toEqual([]);
});

/** a space whose Assistant t1 ended; revive: the Stopped card's Restart (null: it can't start again) */
function ended(revive: ((hub: any) => Promise<string>) | null) {
  const sent: string[] = [];
  const hub: any = {
    terminals: new Map<string, any>([["t1", { ...RESTING, state: "finished", status: null }]]),
    on: () => () => {},
    call: async (m: string) => { throw new Error(`${m}: not in this test`); },
    send: async (_a: string, text: string) => (sent.push(text), { code: 0, stdout: "{}", stderr: "" }),
  };
  const { compat } = space();
  compat.agents = { revive: async () => { if (!revive) throw new Error("no log to resume"); return revive(hub); } };
  return { hub, compat, sent };
}

test("on: a message to an ended Assistant is recorded before it starts again, then typed to the new one", async () => {
  let atRevive: ReturnType<typeof store> = [];
  const w = ended(async (hub) => {
    atRevive = store();
    hub.terminals.set("t2", { ...RESTING, address: "t2" });
    return "t2";
  });
  expect(await act(w.hub, { type: "send", chat: "p:sp1", text: "hello", cid: "e-1" }, w.compat)).toMatchObject({ ok: true });
  expect(atRevive).toMatchObject([{ id: "chat:e-1", body: "hello" }]);
  expect(w.sent).toEqual(["hello"]);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:e-1", state: "typed", seen: "not-yet-confirmed" }]);
});

test("on: an ended Assistant that couldn't start again, nor a fresh one: Not delivered, with why", async () => {
  const w = ended(null);
  // (12e, 12d's follow-up: a start that failed answers as a refusal, so the page shows Not delivered with Send again)
  expect(await act(w.hub, { type: "send", chat: "p:sp1", text: "hello", cid: "e-2" }, w.compat)).toMatchObject({ ok: false, notSent: true });
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:e-2", state: "failed", seen: "not-delivered" }]);
  expect(w.sent).toEqual([]);
});

// ---- 12d's review round: its blockers, each its repro ------------------------------------------------------------

test("review: safe delivery off, a turn hold the service stopped while typing is unknown after a restart, never typed twice", async () => {
  const w = space();
  working(w);
  await act(w.hub, { type: "send", chat: "p:sp1", text: "Fix the login page", cid: "s-11", hold: true }, w.compat);
  restart();
  // after the restart its agent rests and it goes: the disk as it was at that moment is kept
  const atTyping = join(dir, "held-at-typing-11.json");
  const after = space({ typing: () => copyFileSync(HELD(), atTyping) });
  await act(after.hub, { type: "send-state", cid: "s-11" }, after.compat);
  await until(() => after.sent.length > 0);
  await sends.idle();
  // the service stopped right there
  restart();
  copyFileSync(atTyping, HELD());
  const again = space();
  await act(again.hub, { type: "send-state", cid: "s-11" }, again.compat);
  await Bun.sleep(2500);
  expect(again.sent).toEqual([]);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:s-11", state: "unknown" }]);
});

test("review: safe delivery off, a turn hold older than a day still comes back after a restart and goes", async () => {
  const w = space();
  working(w);
  await act(w.hub, { type: "send", chat: "p:sp1", text: "Fix the login page", cid: "s-12", hold: true }, w.compat);
  restart();
  const rows = JSON.parse(readFileSync(HELD(), "utf8"));
  writeFileSync(HELD(), JSON.stringify(rows.map((r: any) => ({ ...r, at: Date.now() - 2 * 86_400_000 }))));
  const after = space();
  await act(after.hub, { type: "send-state", cid: "s-12" }, after.compat);
  await until(() => after.sent.length > 0);
  expect(after.sent).toEqual(["Fix the login page"]);
});

test("review: a replay under the same id of one that went in (typed) is never typed again, once the page's kept answer is gone", async () => {
  const w = space();
  await send(w, "Fix the login page", "s-13");
  await sends.idle();
  forgetAll();
  rmSync(join(dir, "data", "sent.json"), { force: true });
  const again = space();
  expect(await send(again, "Fix the login page", "s-13")).toMatchObject({ ok: true, already: true });
  expect(again.sent).toEqual([]);
});

test("review: a file message to an ended Assistant on another machine reaches it: one record before the restart and after the copy", async () => {
  // that machine's store: here, the same throwaway store through the real shepherdr-task
  sends.there = async (_m, argv, stdin) => {
    const r = spawnSync(["python3", TASK, ...argv], { env: process.env, stdin: stdin === undefined ? "ignore" : Buffer.from(stdin) });
    return { code: r.exitCode ?? 1, stdout: r.stdout.toString() };
  };
  try {
    const w = ended(async (hub) => {
      hub.terminals.set("mini/t2", { ...RESTING, address: "mini/t2" });
      return "mini/t2";
    });
    w.hub.terminals.delete("t1");
    w.hub.terminals.set("mini/t1", { ...RESTING, address: "mini/t1", state: "finished", status: null });
    w.compat.spaceList = [{ id: "mini/sp1", machine: "mini", folder: "/srv/garden", assistant: "mini/t1" }];
    w.compat.addrOf = (k: string) => (k === "p:mini:sp1" ? "mini/t1" : null);
    const pic = join(appHome(), "data", "chat-attach", "a.png");
    const r: any = await act(w.hub, { type: "send", chat: "p:mini:sp1", text: "See the picture", attachments: [pic], cid: "e-3" }, w.compat);
    expect(r).toMatchObject({ ok: true });
    // what went: its words and the file where it landed on that machine
    expect(w.sent).toEqual(["See the picture\n\n/remote/a.png"]);
    await sends.idle();
    expect(store()).toMatchObject([{ id: "chat:e-3", state: "typed" }]);
  } finally {
    sends.there = null;
  }
});

// ---- 12e: a started agent's first message reaches Delivered; 12d's follow-ups ---------------------------------------

/** a space sp2 with no Assistant yet, beside sp1's: its first message starts one (t9) through hc run */
function fresh(sent: { first_message: { sent: boolean } } = { first_message: { sent: true } }) {
  const w = space();
  w.compat.spaceList.push({ id: "sp2", machine: null, folder: "/srv/garden", assistant: null });
  writeFileSync(join(dir, "run.json"), JSON.stringify({ address: "t9", ...sent }));
  return w;
}
/** t9 came up, rests, and its log has `text` from the developer, then its answer */
function answered(w: ReturnType<typeof space>, text: string) {
  w.hub.terminals.set("t9", { ...RESTING, address: "t9" });
  const now = Date.now();
  w.compat.reader = (a: string) => (a === "t9" ? { conv: { items: [{ kind: "user", id: `u-${now}`, text, at: now }, { kind: "agent", id: "a1", text: "On it", at: now + 1 }] } } : null);
}

test("12e: a new space's Assistant: its first message is Delivered once its log shows it answered", async () => {
  const w = fresh();
  expect(await act(w.hub, { type: "send", chat: "p:sp2", text: "Plan the garden", cid: "f-1" }, w.compat)).toMatchObject({ ok: true, started: true, addr: "t9" });
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:f-1", state: "typed", seen: "not-yet-confirmed" }]);
  answered(w, FIRST("Plan the garden"));
  await boxWatch.pass(true);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:f-1", state: "taken", seen: "delivered" }]);
});

test("12e: a first message held for its Assistant's own screen is Delivered once its log shows it answered", async () => {
  const w = fresh();
  await sends.record("p:sp2", "f-2", "Plan the garden");
  w.hub.terminals.set("t9", { ...RESTING, address: "t9", turn: 0 });
  firstWhenIdle(w.hub, "t9", "Plan the garden", 50, "f-2");
  await until(() => w.sent.length > 0);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:f-2", state: "typed" }]);
  answered(w, "Plan the garden");
  // (the service's watch reads this hub's terminals and logs from its first action on)
  await act(w.hub, { type: "send-state", cid: "f-2" }, w.compat);
  await boxWatch.pass(true);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:f-2", state: "taken", seen: "delivered" }]);
});

test("12e: off, a new Assistant starts as before, and nothing watches its log", async () => {
  switchTo(false);
  const w = fresh();
  await act(w.hub, { type: "send", chat: "p:sp2", text: "Plan the garden", cid: "f-3" }, w.compat);
  expect(boxWatch.get("f-3")).toBeUndefined();
  expect(store()).toEqual([]);
});

test("12e: a new Assistant that didn't start is Not delivered, with Send again (a refusal), never Not yet confirmed", async () => {
  const w = space();
  w.compat.spaceList.push({ id: "sp2", machine: null, folder: "/srv/garden", assistant: null });
  const r: any = await act(w.hub, { type: "send", chat: "p:sp2", text: "Plan the garden", cid: "f-4" }, w.compat);
  expect(r).toMatchObject({ ok: false, notSent: true });
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:f-4", state: "failed", seen: "not-delivered" }]);
  // Send again: the same message, started afresh
  writeFileSync(join(dir, "run.json"), JSON.stringify({ address: "t9", first_message: { sent: true } }));
  expect(await act(w.hub, { type: "send", chat: "p:sp2", text: "Plan the garden", cid: "f-4" }, w.compat)).toMatchObject({ ok: true, started: true });
});

test("12e: one the service stopped while typing (unknown) is still Delivered once its agent's log shows it", async () => {
  const w = space();
  working(w);
  await act(w.hub, { type: "send", chat: "p:sp1", text: "Fix the login page", cid: "s-14", hold: true }, w.compat);
  restart();
  const atTyping = join(dir, "held-at-typing-14.json");
  const after = space({ typing: () => copyFileSync(HELD(), atTyping) });
  // its log, read as it went: nothing of these words yet
  after.compat.reader = (a: string) => (a === "t1" ? { conv: { items: [] } } : null);
  await act(after.hub, { type: "send-state", cid: "s-14" }, after.compat);
  await until(() => after.sent.length > 0);
  await sends.idle();
  // the service stopped right there: nothing after the typing reached the disk
  restart();
  boxWatch.forget(true);
  copyFileSync(atTyping, HELD());
  const again = space();
  const now = Date.now();
  again.compat.reader = (a: string) => (a === "t1" ? { conv: { items: [{ kind: "user", id: "u1", text: "Fix the login page", at: now }, { kind: "agent", id: "a1", text: "On it", at: now + 1 }] } } : null);
  await act(again.hub, { type: "send-state", cid: "s-14" }, again.compat);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:s-14", state: "unknown" }]);
  await boxWatch.pass(true);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:s-14", state: "taken", seen: "delivered" }]);
  expect(again.sent).toEqual([]);
});

test("12e: a started agent's first message counts only as exactly what its start typed (its template's words, then the developer's)", () => {
  const w = { text: "continue", body: FIRST("continue"), at: 1_000_000, prior: undefined };
  const log = (text: string) => [{ id: "u1", kind: "user", text, at: 1_000_100 }, { id: "a1", kind: "agent", text: "On it.", at: 1_000_200 }];
  expect(wholeIn(log(FIRST("continue")), w)).toBe(true);
  // review: another message that ends with the same words is not this one
  expect(wholeIn(log("Do not continue"), w)).toBe(false);
  expect(wholeIn(log(FIRST("Do not continue")), w)).toBe(false);
  expect(wholeIn(log(FIRST("continue and the shed")), w)).toBe(false);
});

test("12e, review: a new Assistant whose template's words aren't known here isn't watched: it stays Not yet confirmed", async () => {
  const w = fresh();
  // (herdr-core's own template, unread: what its start typed isn't known)
  (w.hub as any).client.call = async (m: string) => { if (m === "machine.exec") throw new Error("no exec"); throw new Error(`${m}: not in this test`); };
  await act(w.hub, { type: "send", chat: "p:sp2", text: "continue", cid: "f-5" }, w.compat);
  expect(boxWatch.get("f-5")).toBeUndefined();
});

test("12e, review: a send restored as unknown, or a first message, is watched in its log only: never Entered, cleared or Not sent", () => {
  const w = { addr: "t1", kind: "codex", cid: "x", body: "continue", text: "continue", at: 1, logOnly: true };
  // its exact words in the box (the developer's own new draft) with its agent resting: nothing is pressed
  expect(judge({ ...w, seen: 0 }, { box: "continue", state: AgentState.RESTING, dialog: false, replied: false }, 60_000)).toBe("clear");
  expect(judge(w, { box: "continue", state: AgentState.RESTING, dialog: false, replied: true }, 60_000)).toBe("taken");
  boxWatch.watch("t1", "codex", w);
  expect(boxWatch.holds("t1", "● ready\n────\n› continue\n────\n")).toBe(false);
  expect(boxWatch.blocks("t1")).toBe(false);
});

test("12e, review: a send restored as unknown whose log couldn't be read as it went stays unknown, whatever its log shows later", async () => {
  const w = space();
  working(w);
  await act(w.hub, { type: "send", chat: "p:sp1", text: "Fix the login page", cid: "s-15", hold: true }, w.compat);
  restart();
  const atTyping = join(dir, "held-at-typing-15.json");
  // (no log to read as it went)
  const after = space({ typing: () => copyFileSync(HELD(), atTyping) });
  await act(after.hub, { type: "send-state", cid: "s-15" }, after.compat);
  await until(() => after.sent.length > 0);
  await sends.idle();
  restart();
  boxWatch.forget(true);
  copyFileSync(atTyping, HELD());
  const again = space();
  const now = Date.now();
  // an earlier message of the same words, answered: it can't be told apart from this one
  again.compat.reader = (a: string) => (a === "t1" ? { conv: { items: [{ kind: "user", id: "u0", text: "Fix the login page", at: now }, { kind: "agent", id: "a0", text: "On it", at: now + 1 }] } } : null);
  await act(again.hub, { type: "send-state", cid: "s-15" }, again.compat);
  expect(boxWatch.get("s-15")).toBeUndefined();
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:s-15", state: "unknown" }]);
});

test("12e, review: a start that may have gone (its link lost as it started) is unknown, never a refusal, and never started again", async () => {
  let started = 0;
  const lost = Object.assign(new Error("Lost the link to mini as the action started: it may have run there."), { maybe: true });
  await expect(sends.starting("SHOP-7/worker", "st-7", "Carry on", async () => { started++; throw lost; })).rejects.toThrow("may have run");
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:st-7", state: "unknown", seen: "not-yet-confirmed" }]);
  await expect(sends.starting("SHOP-7/worker", "st-7", "Carry on", async () => (started++, { ok: true }))).rejects.toThrow(MAY_HAVE_GONE);
  expect(started).toBe(1);
});

test("12e, review: a new Assistant on another machine whose start failed may have started there: unknown, and Send again starts nothing", async () => {
  sends.there = async (_m, argv, stdin) => {
    const r = spawnSync(["python3", TASK, ...argv], { env: process.env, stdin: stdin === undefined ? "ignore" : Buffer.from(stdin) });
    return { code: r.exitCode ?? 1, stdout: r.stdout.toString() };
  };
  writeFileSync(join(dir, "machines.json"), JSON.stringify({ machines: [{ name: "mini", state: "connected" }] }));
  try {
    const w = space();
    w.compat.spaceList.push({ id: "mini/sp2", machine: "mini", folder: "/srv/garden", assistant: null });
    const r: any = act(w.hub, { type: "send", chat: "p:mini:sp2", text: "Plan the garden", cid: "f-6" }, w.compat);
    await expect(r).rejects.toThrow();
    await sends.idle();
    expect(store()).toMatchObject([{ id: "chat:f-6", state: "unknown" }]);
    // its start went through this time: the same id still starts nothing
    writeFileSync(join(dir, "run.json"), JSON.stringify({ address: "t9", first_message: { sent: true } }));
    await expect(act(w.hub, { type: "send", chat: "p:mini:sp2", text: "Plan the garden", cid: "f-6" }, w.compat)).rejects.toThrow(MAY_HAVE_GONE);
  } finally {
    sends.there = null;
    rmSync(join(dir, "machines.json"), { force: true });
  }
});

// ---- 12e's final check (Codex read 12e's last fix alone): each a doubled or lost message, or a wrong mark ----------

/** another machine's shepherdr-task over its link, here on this test's store; up(argv): whether the link holds for it */
const link = (up: (argv: string[]) => boolean) => async (_m: string, argv: string[], stdin?: string) => {
  if (!up(argv)) throw new Error("Lost the link to mini.");
  const r = spawnSync(["python3", TASK, ...argv], { env: process.env, stdin: stdin === undefined ? "ignore" : Buffer.from(stdin) });
  return { code: r.exitCode ?? 1, stdout: r.stdout.toString() };
};
const nowhere = async () => ({ code: 1, stdout: "" });

test("12e final check: a remote start whose link dropped before its record said unknown never starts again under its id", async () => {
  let up = true, started = 0;
  const s = new Sends(nowhere, () => true);
  s.there = link(() => up);
  const lost = maybeGoneOf(new Error("Lost the link to mini as the action started: it may have run there."));
  await expect(s.starting("p:mini:sp2", "fc-1", "Plan the garden", async () => { started++; up = false; throw lost; })).rejects.toThrow("may have run");
  await s.idle();
  up = true;
  // its unknown never reached the store there: it still says Waiting (starting)
  expect(store()).toMatchObject([{ id: "chat:fc-1", state: "held", cause: "starting" }]);
  await expect(s.starting("p:mini:sp2", "fc-1", "Plan the garden", async () => (started++, { ok: true }))).rejects.toThrow(MAY_HAVE_STARTED);
  // (that answer is from the store alone, no memory of this run's) and it moved the record on: unknown, Not yet confirmed
  await s.idle();
  expect(store()).toMatchObject([{ id: "chat:fc-1", state: "unknown", seen: "not-yet-confirmed" }]);
  // after a restart too
  const after = new Sends(nowhere, () => true);
  after.there = link(() => true);
  await expect(after.starting("p:mini:sp2", "fc-1", "Plan the garden", async () => (started++, { ok: true }))).rejects.toThrow(MAY_HAVE_GONE);
  expect(started).toBe(1);
});

test("12e final check: a start whose Waiting (starting) never reached its store starts nothing: Not delivered, with Send again", async () => {
  let started = 0;
  const s = new Sends(nowhere, () => true);
  s.there = link((argv) => argv[1] !== "held");
  await expect(s.starting("p:mini:sp2", "fc-2", "Plan the garden", async () => (started++, { ok: true }))).rejects.toMatchObject({ notSent: true });
  expect(started).toBe(0);
  expect(store()).toMatchObject([{ id: "chat:fc-2", state: "pending" }]);
  // the link whole again: Send again starts it, once
  s.there = link(() => true);
  expect(await s.starting("p:mini:sp2", "fc-2", "Plan the garden", async () => (started++, { ok: true }))).toEqual({ ok: true });
  expect(started).toBe(1);
});

test("12e final check: a new Assistant's first message isn't Delivered by a bare message of the developer's words", async () => {
  const w = fresh();
  await act(w.hub, { type: "send", chat: "p:sp2", text: "continue", cid: "fc-3" }, w.compat);
  await sends.idle();
  answered(w, "continue");
  await boxWatch.pass(true);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:fc-3", state: "typed", seen: "not-yet-confirmed" }]);
  // its own receipt, the template's words then the developer's: Delivered
  answered(w, FIRST("continue"));
  await boxWatch.pass(true);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:fc-3", state: "taken", seen: "delivered" }]);
});

test("12e final check: an answer to another message that holds its words never ends the watch for its receipt", async () => {
  const w = space();
  const items: any[] = [];
  w.compat.reader = (a: string) => (a === "t1" ? { conv: { items } } : null);
  await send(w, "continue", "fc-4");
  await sends.idle();
  const now = Date.now();
  items.push({ kind: "user", id: "u1", text: "Do not continue", at: now }, { kind: "agent", id: "a1", text: "Stopped.", at: now + 1 });
  await boxWatch.pass(true);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:fc-4", state: "typed" }]);
  // its own words reach the log later: Delivered
  items.push({ kind: "user", id: "u2", text: "continue", at: now + 2 }, { kind: "agent", id: "a2", text: "On it.", at: now + 3 });
  await boxWatch.pass(true);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:fc-4", state: "taken", seen: "delivered" }]);
});

test("12e final check: a send restored as unknown isn't Delivered by an older message of its words its log showed late", async () => {
  const w = space();
  working(w);
  await act(w.hub, { type: "send", chat: "p:sp1", text: "Fix the login page", cid: "fc-5", hold: true }, w.compat);
  restart();
  const atTyping = join(dir, "held-at-typing-fc5.json");
  const after = space({ typing: () => copyFileSync(HELD(), atTyping) });
  // its log as read when it went: a snapshot from before the developer's own earlier message of the same words
  after.compat.reader = (a: string) => (a === "t1" ? { conv: { items: [] } } : null);
  await act(after.hub, { type: "send-state", cid: "fc-5" }, after.compat);
  await until(() => after.sent.length > 0);
  await sends.idle();
  restart();
  boxWatch.forget(true);
  copyFileSync(atTyping, HELD());
  const again = space();
  // when it went, as the held line kept it (a slow machine's clock moves on a lot since)
  const went: number = JSON.parse(readFileSync(atTyping, "utf8")).find((h: any) => h.cid === "fc-5").going;
  // the earlier one, typed a second before this went and answered: not this one (review: within any slack)
  again.compat.reader = (a: string) => (a === "t1" ? { conv: { items: [{ kind: "user", id: "u0", text: "Fix the login page", at: went - 1_000 }, { kind: "agent", id: "a0", text: "On it", at: went - 999 }] } } : null);
  await act(again.hub, { type: "send-state", cid: "fc-5" }, again.compat);
  await boxWatch.pass(true);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:fc-5", state: "unknown" }]);
});

test("12e final check, review: a record a lost start left Waiting (starting) is never typed by a send to its live Assistant", async () => {
  const w = space();
  // (a start under this id ran, its link dropped before its end reached the store)
  await sends.record("p:sp1", "fc-6", "Fix the login page");
  await sends.move("fc-6", "held", { cause: HeldCause.STARTING });
  await expect(send(w, "Fix the login page", "fc-6")).rejects.toThrow(MAY_HAVE_STARTED);
  expect(w.sent).toEqual([]);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:fc-6", state: "unknown" }]);
});

test("12e final check, review: its own receipt counts though a message that only holds its words came after it", async () => {
  const w = space();
  const items: any[] = [];
  w.compat.reader = (a: string) => (a === "t1" ? { conv: { items } } : null);
  await send(w, "continue", "fc-7");
  await sends.idle();
  const now = Date.now();
  // one log update: its own words answered, then another message holding them, answered
  items.push({ kind: "user", id: "u1", text: "continue", at: now }, { kind: "agent", id: "a1", text: "On it.", at: now + 1 },
    { kind: "user", id: "u2", text: "Do not continue", at: now + 2 }, { kind: "agent", id: "a2", text: "Stopped.", at: now + 3 });
  await boxWatch.pass(true);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:fc-7", state: "taken", seen: "delivered" }]);
});

test("12e final check, audit: an ended Assistant whose Waiting (starting) couldn't be saved isn't started again: Not delivered", async () => {
  // shepherdr-task as the service runs it, its store refusing that one move
  const fake = join(dir, "task-no-held");
  writeFileSync(fake, `#!/bin/sh\nif [ "$2" = held ]; then echo '{"error":"Not saved"}'; exit 1; fi\nexec python3 ${JSON.stringify(TASK)} "$@"\n`, { mode: 0o755 });
  process.env.SHEPHERDR_HERDR_TASK = fake;
  try {
    let revived = 0;
    const w = ended(async (hub) => (revived++, hub.terminals.set("t2", { ...RESTING, address: "t2" }), "t2"));
    expect(await act(w.hub, { type: "send", chat: "p:sp1", text: "hello", cid: "fc-8" }, w.compat)).toMatchObject({ ok: false, notSent: true });
    expect(revived).toBe(0);
    expect(w.sent).toEqual([]);
    await sends.idle();
    expect(store()).toMatchObject([{ id: "chat:fc-8", state: "pending" }]);
  } finally {
    process.env.SHEPHERDR_HERDR_TASK = TASK;
  }
});

test("12e final check, audit: an ended Assistant's restart the service stopped in the middle of is never started again under its id", async () => {
  // (its Waiting (starting) was saved, then the service stopped before its end reached the store)
  await sends.record("p:sp1", "fc-9", "hello");
  await sends.move("fc-9", "held", { cause: HeldCause.STARTING });
  restart();
  let revived = 0;
  const w = ended(async (hub) => (revived++, hub.terminals.set("t2", { ...RESTING, address: "t2" }), "t2"));
  await expect(act(w.hub, { type: "send", chat: "p:sp1", text: "hello", cid: "fc-9" }, w.compat)).rejects.toThrow(MAY_HAVE_STARTED);
  expect(revived).toBe(0);
  expect(w.sent).toEqual([]);
});

// Answered means confirmed: a message its agent answered is received, however the answer reads. Each log fragment is
// recorded (Claude Code's and Codex's own lines, private words replaced), read by the chat's own reader
// (core/chat-log.js), as the service reads it; the marks expected are written by hand.
import * as CL from "../core/chat-log.js";
const { LOG, Conversation, records } = CL as any;
async function logItems(kind: "claude" | "codex", lines: unknown[]) {
  const d = mkdtempSync(join(tmpdir(), "answered-"));
  const f = join(d, "log.jsonl");
  writeFileSync(f, lines.map((l) => JSON.stringify(l)).join("\n") + "\n");
  const out = await new Response(Bun.spawn(["sh", "-c", LOG, "log", "tail", f, "0"], { stdout: "pipe", stderr: "ignore" }).stdout).text();
  rmSync(d, { recursive: true });
  const c = new Conversation(kind);
  c.feed(records(out).records);
  return c.items;
}
const CLAUDE_T1 = { ...RESTING, agent: "claude", argv: ["claude"], foreground: { name: "claude", argv: ["claude"], pid: 10 }, status: { state: "idle", app: "claude-code" }, labels: { ...SPACE, "shepherdr.agent": "claude" } };
const iso = (ms: number) => new Date(ms).toISOString();
const ASKED = "You've turned review off everywhere, and with merge set to happen on its own once checks pass, a task's changes will now land unreviewed. I'd suggest the Live product preset here.\n\n<hc suggest=\"Keep Prototype here\"/>\n<hc suggest=\"Review on for this repo\"/>";
const REPLY = "<hc reply-to=\"You've turned review off everywhere, and with merge set to happen on its own on…\"/>\nKeep Prototype here";
// (in Claude Code's own key order: a person's line opens "type":"user","message", its answer ends "type":"assistant","uuid")
const claudeLine = (type: "user" | "assistant", uuid: string, at: number, content: unknown, id?: string) => type === "user"
  ? { parentUuid: null, isSidechain: false, type, message: { role: "user", content }, uuid, timestamp: iso(at), userType: "external", entrypoint: "cli", version: "2.1.336" }
  : { parentUuid: null, isSidechain: false, message: { model: "claude-opus-5-5", id, type: "message", role: "assistant", content, stop_reason: "end_turn" }, type, uuid, timestamp: iso(at), userType: "external", entrypoint: "cli", version: "2.1.336" };
const codexLine = (role: "user" | "assistant", id: string, at: number, text: string) => ({ timestamp: iso(at), type: "response_item", payload: { type: "message", id, role, content: [{ type: role === "user" ? "input_text" : "output_text", text }], ...(role === "assistant" ? { phase: "final_answer" } : {}), internal_chat_message_metadata_passthrough: { content_item_kinds: [role === "user" ? "user.text" : "unknown"] } } });

test("answered: a reply its Claude Code answered with only a reaction (the 8:19 case) is Delivered", async () => {
  const w = space();
  w.hub.terminals.set("t1", { ...CLAUDE_T1 });
  const before = Date.now();
  let items: any[] = await logItems("claude", [claudeLine("assistant", "a0", before - 60_000, [{ type: "text", text: ASKED }], "m0")]);
  w.compat.reader = (a: string) => (a === "t1" ? { conv: { items } } : null);
  await act(w.hub, { type: "send", chat: "p:sp1", text: "Keep Prototype here", reply: items[0].id, cid: "an-1" }, w.compat);
  expect(w.sent).toEqual([REPLY]);
  const now = Date.now();
  items = await logItems("claude", [
    claudeLine("assistant", "a0", before - 60_000, [{ type: "text", text: ASKED }], "m0"),
    claudeLine("user", "u1", now, REPLY),
    claudeLine("assistant", "a1", now + 900, [{ type: "text", text: "<hc react=\"🫡\" to=\"Keep Prototype here\"/>\n<hc no-reply/>" }], "m1"),
  ]);
  await boxWatch.pass(true);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:an-1", state: "taken", seen: "delivered" }]);
});

test("answered: a message its Codex answered with only a reaction is Delivered", async () => {
  const w = space();
  let items: any[] = [];
  w.compat.reader = (a: string) => (a === "t1" ? { conv: { items } } : null);
  await act(w.hub, { type: "send", chat: "p:sp1", text: "Thanks, that's all for today", cid: "an-2" }, w.compat);
  const now = Date.now();
  items = await logItems("codex", [
    codexLine("user", "msg_u1", now, "Thanks, that's all for today"),
    codexLine("assistant", "msg_a1", now + 900, "<hc react=\"🙏\" to=\"Thanks, that's all for today\"/>\n<hc no-reply/>"),
  ]);
  await boxWatch.pass(true);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:an-2", state: "taken", seen: "delivered" }]);
});

test("answered: a message its Claude Code answered with commands and words (the 8:51 case) is Delivered", async () => {
  const w = space();
  w.hub.terminals.set("t1", { ...CLAUDE_T1 });
  const words = "Tell me. Today i add new person via web page. Get email instructions. They get link. When does link expire?";
  let items: any[] = [];
  w.compat.reader = (a: string) => (a === "t1" ? { conv: { items } } : null);
  await act(w.hub, { type: "send", chat: "p:sp1", text: words, cid: "an-3" }, w.compat);
  const now = Date.now();
  items = await logItems("claude", [
    claudeLine("user", "u1", now, words),
    claudeLine("assistant", "a1", now + 500, [{ type: "thinking", thinking: "", signature: "x" }], "m1"),
    claudeLine("assistant", "a2", now + 600, [{ type: "tool_use", id: "toolu_1", name: "Bash", input: { command: "grep -rn expires src", description: "Find the link's expiry" } }], "m1"),
    claudeLine("user", "u2", now + 900, [{ tool_use_id: "toolu_1", type: "tool_result", content: "src/links.ts:7", is_error: false }]),
    claudeLine("assistant", "a3", now + 2000, [{ type: "text", text: "The link expires 24 hours after you make it." }], "m2"),
  ]);
  await boxWatch.pass(true);
  await sends.idle();
  expect(store()).toMatchObject([{ id: "chat:an-3", state: "taken", seen: "delivered" }]);
});

for (const kind of ["claude", "codex"] as const) {
  test(`answered: a message its ${kind} took in but never answered stays Not yet confirmed`, async () => {
    const w = space();
    if (kind === "claude") w.hub.terminals.set("t1", { ...CLAUDE_T1 });
    let items: any[] = [];
    w.compat.reader = (a: string) => (a === "t1" ? { conv: { items } } : null);
    await act(w.hub, { type: "send", chat: "p:sp1", text: "Keep Prototype here", cid: `an-4-${kind}` }, w.compat);
    const now = Date.now();
    items = await logItems(kind, [kind === "claude" ? claudeLine("user", "u1", now, "Keep Prototype here") : codexLine("user", "msg_u1", now, "Keep Prototype here")]);
    await boxWatch.pass(true);
    await sends.idle();
    expect(store()).toMatchObject([{ id: `chat:an-4-${kind}`, state: "typed", seen: "not-yet-confirmed" }]);
  });
}

// Busy agent confirms messages: a message is Delivered as soon as its agent's log shows it took it, whatever the agent
// did first (a call, a thinking block, words), and however it took it in (at its prompt, or mid-turn while it worked):
// the watch looks again as soon as the log changes, never only on its timer. Each fragment is recorded from a real log
// (Claude Code 2.1.336; Codex's own line shapes), the person's words replaced; pass() here is a plain look, as the
// watch's own timer makes it, never an all-agents one.
const thinking = (uuid: string, at: number, id: string) => claudeLine("assistant", uuid, at, [{ type: "thinking", thinking: "", signature: "CAQSqwoK" }], id);
const bash = (uuid: string, at: number, id: string, call: string, command: string, description: string) =>
  claudeLine("assistant", uuid, at, [{ type: "tool_use", id: call, name: "Bash", input: { command, description } }], id);
const result = (uuid: string, at: number, call: string, content: string) => claudeLine("user", uuid, at, [{ tool_use_id: call, type: "tool_result", content, is_error: false }]);
/** one send to t1, read by its first look while its log has only the message; then its log grows (more) */
async function sendThenWork(kind: "claude" | "codex", cid: string, words: string, first: (now: number) => unknown[], more: (now: number) => unknown[]) {
  const w = space();
  if (kind === "claude") w.hub.terminals.set("t1", { ...CLAUDE_T1 });
  let items: any[] = [];
  w.compat.reader = (a: string) => (a === "t1" ? { conv: { items } } : null);
  await act(w.hub, { type: "send", chat: "p:sp1", text: words, cid }, w.compat);
  const now = Date.now();
  items = await logItems(kind, first(now));
  await boxWatch.pass();
  await sends.idle();
  const before = store();
  items = await logItems(kind, [...first(now), ...more(now)]);
  await boxWatch.pass();
  await sends.idle();
  return { before, after: store() };
}

test("busy: the 14:17 case, a message its Claude Code took and worked on before it wrote a word, is Delivered at the next look", async () => {
  const words = "Anything else on the way right now?";
  const got = await sendThenWork("claude", "bz-1", words, (now) => [claudeLine("user", "u1", now, words)], (now) => [
    thinking("a1", now + 900, "m1"),
    bash("a2", now + 1_700, "m1", "toolu_1", "shepherdr-task list --json | jq length", "Count the open tasks"),
    bash("a3", now + 3_200, "m1", "toolu_2", "gh issue list --state open", "List the open issues"),
    result("u2", now + 4_600, "toolu_1", "0"),
    result("u3", now + 4_700, "toolu_2", "#12 Something"),
    // (the third command runs: its call is in the log, its result not yet)
    bash("a4", now + 6_000, "m2", "toolu_3", "gh issue list --state open --json number", "List the open issues"),
  ]);
  expect(got.before).toMatchObject([{ id: "chat:bz-1", state: "typed", seen: "not-yet-confirmed" }]);
  expect(got.after).toMatchObject([{ id: "chat:bz-1", state: "taken", seen: "delivered" }]);
});

test("busy: a message its Claude Code only began to think about is Delivered", async () => {
  const words = "What does the new card look like on a phone?";
  const got = await sendThenWork("claude", "bz-2", words, (now) => [claudeLine("user", "u1", now, words)], (now) => [thinking("a1", now + 900, "m1")]);
  expect(got.after).toMatchObject([{ id: "chat:bz-2", state: "taken", seen: "delivered" }]);
});

test("busy: a message its Claude Code took in mid-turn (its queued_command) is Delivered once its turn goes on", async () => {
  const words = "Also check the phone layout";
  const earlier = (now: number) => [
    claudeLine("user", "u0", now - 30_000, "Fix the card's spacing"),
    bash("a0", now - 29_000, "m0", "toolu_0", "bun test web", "Run the web tests"),
  ];
  // (Claude Code's own line for a message typed while it works, read at its next step)
  const midTurn = (now: number) => ({ parentUuid: "a0", isSidechain: false, attachment: { type: "queued_command", prompt: words, source_uuid: "q1", delivery_id: "d1", commandMode: "prompt", origin: { kind: "human" }, timestamp: iso(now), typed: words, humanTurn: true }, type: "attachment", uuid: "q2", timestamp: iso(now) });
  const got = await sendThenWork("claude", "bz-3", words, (now) => [...earlier(now)], (now) => [
    result("u1", now + 200, "toolu_0", "12 pass"),
    midTurn(now + 250),
    thinking("a1", now + 1_100, "m1"),
    bash("a2", now + 1_900, "m1", "toolu_1", "bun web/demo/shots.ts list.json", "Screenshot the phone layout"),
  ]);
  expect(got.before).toMatchObject([{ id: "chat:bz-3", state: "typed", seen: "not-yet-confirmed" }]);
  expect(got.after).toMatchObject([{ id: "chat:bz-3", state: "taken", seen: "delivered" }]);
});

test("busy: a message its Codex took and ran a command for, before any words, is Delivered at the next look", async () => {
  const words = "Anything else on the way right now?";
  const call = (at: number) => ({ timestamp: iso(at), type: "response_item", payload: { type: "function_call", status: "completed", id: "fc_1", name: "exec_command", arguments: JSON.stringify({ cmd: "gh issue list --state open" }), call_id: "call_1" } });
  const got = await sendThenWork("codex", "bz-4", words, (now) => [codexLine("user", "msg_u1", now, words)], (now) => [call(now + 1_500)]);
  expect(got.before).toMatchObject([{ id: "chat:bz-4", state: "typed", seen: "not-yet-confirmed" }]);
  expect(got.after).toMatchObject([{ id: "chat:bz-4", state: "taken", seen: "delivered" }]);
});

test("busy: a log that didn't change waits for the watch's timer (nothing new, no look)", async () => {
  const words = "Keep Prototype here";
  const got = await sendThenWork("claude", "bz-5", words, (now) => [claudeLine("user", "u1", now, words)], () => []);
  expect(got.after).toMatchObject([{ id: "chat:bz-5", state: "typed", seen: "not-yet-confirmed" }]);
});
