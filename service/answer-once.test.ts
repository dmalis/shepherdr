// dmalis/shepherdr#657: a question card's answer reaches Shepherdr exactly once. The card sends by the question's one
// id (web/plugins/alerts/answer-once.ts answerKey); here the service's side of each case #592's checks found:
// - two tabs, or a reload while a send is unconfirmed: the same id with another answer is refused, told which went;
// - a newer pick while an older one is on its way or waits its turn: refused the same way, never a second send;
// - an Assistant hc couldn't hand the answer to (its start screen, first_message.sent false), or that ended first:
//   waiting, then went in only once it really goes, or failed; never typed into its start screen;
// - the same send replayed before a fresh Assistant shows here: one start, one answer.
// The review's: a replay while an answer kept across a restart goes in; a start kept for an offline machine; a first
// message left in Claude Code's box; a failure that keeps which answer it was.
// Fake hub and a stand-in hc, no real agent.
import { afterAll, beforeEach, expect, setDefaultTimeout, test } from "bun:test";
import { mkdtempSync, readFileSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Compat } from "./compat.ts";
import * as A from "./actions.ts";
import { forgetAll, noteBegun } from "./send-once.ts";
import { saidKey } from "../web/shared/said.ts";
import { SETTLE } from "../core/send.js";

const { act, forgetHeld } = A;
setDefaultTimeout(30_000);
// (the first message of a fresh Assistant is looked for this often here, not every 2 s)
if ((A as any).FIRST_WAIT) (A as any).FIRST_WAIT.every = 20;
if ((A as any).START_WAIT) (A as any).START_WAIT.every = 20;

const SPACE = { "herdr.role": "coordinator", "herdr.coordinator.space": "sp1", "herdr.space": "sp1", "herdr.agent": "codex" };
const Q = "“Ship it now or wait for the release?”";
const YES = `${Q}: Ship it now`, NO = `${Q}: Wait for the release`;

// hc for a fresh start: records each run, answers as herdr-core does; `first` says whether it handed over the message
const dir = mkdtempSync(join(tmpdir(), "shep-answer-once-")), ran = join(dir, "ran.txt"), first = join(dir, "first"), hcFile = join(dir, "hc"), machines = join(dir, "machines"), screen = join(dir, "screen"), slowRun = join(dir, "slow-run");
writeFileSync(hcFile, `#!/bin/sh\nprintf '%s\\n' "$*" >> "${ran}"\n[ "$1" = machine ] && cat "${machines}"\n[ "$1" = read ] && cat "${screen}"\n[ "$1" = run ] && [ -f "${slowRun}" ] && sleep 1\n[ "$1" = run ] && echo "{\\"address\\":\\"t7\\",\\"first_message\\":{\\"sent\\":$(cat "${first}")}}"\nexit 0\n`, { mode: 0o755 });
const hcWas = process.env.SHEPHERDR_HC;
process.env.SHEPHERDR_HC = hcFile;
afterAll(() => { if (hcWas === undefined) delete process.env.SHEPHERDR_HC; else process.env.SHEPHERDR_HC = hcWas; });
const runs = () => readFileSync(ran, "utf8").split("\n").filter((l) => l.startsWith("run "));

/** a space whose Assistant t1 runs (idle), or none yet (`fresh`); what reached each agent is kept */
function world(fresh = false) {
  const sent: { addr: string; text: string }[] = [];
  let slow = 0;
  const hub: any = {
    terminals: new Map<string, any>(fresh ? [] : [["t1", { address: "t1", state: "live", argv: ["codex"], foreground: { name: "codex" }, status: { state: "idle" }, labels: { ...SPACE } }]]),
    on: () => () => {},
    front: async () => "agent",
    // no templates here: the Assistant starts on its plain template, the answer its first message
    call: async () => { throw new Error("no machine.exec here"); },
    send: async (addr: string, text: string) => {
      if (hub.terminals.get(addr)?.state !== "live") return { code: 1, stdout: "", stderr: "That agent isn't running." };
      if (slow) await Bun.sleep(slow);
      sent.push({ addr, text });
      return { code: 0, stdout: "{}", stderr: "" };
    },
  };
  const compat = new Compat() as any;
  compat.spaceList = [{ id: "sp1", machine: null, folder: "/srv/shop", assistant: fresh ? null : "t1" }];
  let addr: string | null = fresh ? null : "t1";
  compat.addrOf = (k: string) => (k === "p:sp1" ? addr : null);
  compat.tasksFor = () => [];
  compat.replyTaskOf = () => null;
  compat.asks = { of: () => [], open: new Map() };
  compat.noteSend = () => {};
  // its chat log, as the agent got it: what reached each agent
  compat.reader = (a: string) => ({ conv: { items: sent.filter((s) => s.addr === a).map((s) => ({ kind: "user", text: s.text, at: Date.now() })) } });
  return { hub, compat, sent, slowly: (ms: number) => { slow = ms; }, shows: (a: string) => { addr = a; } };
}
const answer = (w: { hub: any; compat: any }, key: string, text: string) => act(w.hub, { type: "send", chat: "p:sp1", text, human: true, cid: key }, w.compat) as Promise<any>;
const state = (w: { hub: any; compat: any }, key: string) => act(w.hub, { type: "send-state", cid: key }, w.compat) as Promise<any>;

beforeEach(() => { forgetAll(); forgetHeld(true); writeFileSync(ran, ""); writeFileSync(first, "true"); writeFileSync(machines, JSON.stringify({ machines: [] })); writeFileSync(screen, ""); try { unlinkSync(slowRun); } catch {} });

test("two tabs: a second answer to the same question is refused and told which went; only the first reaches Shepherdr", async () => {
  const w = world();
  expect(await answer(w, "hu-q1-1", YES)).toMatchObject({ ok: true });
  // another tab (or this one after a reload) picks the other answer: never a second answer, never a yes
  expect(await answer(w, "hu-q1-1", NO)).toMatchObject({ ok: false, answered: true, said: saidKey(YES) });
  // the same answer again (a reload that lost the first's reply): its first answer, nothing sent again
  expect(await answer(w, "hu-q1-1", YES)).toMatchObject({ ok: true });
  expect(w.sent.map((s) => s.text)).toEqual([YES]);
  // a reloaded card asks what became of it: went in, and which answer it was
  expect(await state(w, "hu-q1-1")).toMatchObject({ state: "went", said: saidKey(YES) });
  // across a service restart too
  forgetAll();
  expect(await answer(w, "hu-q1-1", NO)).toMatchObject({ ok: false, answered: true, said: saidKey(YES) });
  expect(w.sent.length).toBe(1);
});

test("a newer pick while the older is still on its way: refused, the older said to be sending, sent once", async () => {
  const w = world();
  w.slowly(300);
  const older = answer(w, "hu-q2-1", YES);
  await Bun.sleep(20);
  // the link came back, the person picked again: the older one is at the service already
  expect(await answer(w, "hu-q2-1", NO)).toMatchObject({ ok: false, answered: true, said: saidKey(YES) });
  expect(await state(w, "hu-q2-1")).toMatchObject({ state: "sending", said: saidKey(YES) });
  expect(await older).toMatchObject({ ok: true });
  expect(w.sent.map((s) => s.text)).toEqual([YES]);
});

test("a newer pick while the older waits its turn (the Assistant asks something): refused, the older goes once", async () => {
  const w = world();
  const t = w.hub.terminals.get("t1");
  t.status = { state: "blocked" };
  expect(await answer(w, "hu-q3-1", YES)).toMatchObject({ ok: true, waiting: true });
  expect(await answer(w, "hu-q3-1", NO)).toMatchObject({ ok: false, answered: true, said: saidKey(YES) });
  expect(await state(w, "hu-q3-1")).toMatchObject({ state: "waiting", said: saidKey(YES) });
  // a restart while it waits (it is kept on disk): still the older one's
  forgetHeld();
  expect(await answer(w, "hu-q3-1", NO)).toMatchObject({ ok: false, answered: true, said: saidKey(YES) });
  t.status = { state: "idle" };
  for (let i = 0; i < 50 && !w.sent.length; i++) await Bun.sleep(100);
  expect(w.sent.map((s) => s.text)).toEqual([YES]);
  expect(await state(w, "hu-q3-1")).toMatchObject({ state: "went", said: saidKey(YES) });
});

test("replayed before the fresh Assistant shows here: one start, one answer", async () => {
  const w = world(true);
  const a = await answer(w, "hu-q4-1", YES);
  expect(a).toMatchObject({ ok: true, started: true, addr: "t7" });
  // the snapshot doesn't name t7 yet; the page lost the reply and asks again, and a second tab answers too
  expect(await answer(w, "hu-q4-1", YES)).toEqual(a);
  expect(await answer(w, "hu-q4-1", NO)).toMatchObject({ ok: false, answered: true });
  expect(runs().length).toBe(1);
  expect(runs()[0]).toMatch(/Ship it now$/);
  // once it shows, asked again: the same answer, nothing typed into it
  w.hub.terminals.set("t7", { address: "t7", state: "live", status: { state: "idle" }, labels: { ...SPACE } });
  w.shows("t7");
  expect(await answer(w, "hu-q4-1", YES)).toEqual(a);
  expect(w.sent).toEqual([]);
  expect(await state(w, "hu-q4-1")).toMatchObject({ state: "went" });
});

test("an Assistant on its start screen (first_message.sent false): waiting, went in only once it really goes", async () => {
  writeFileSync(first, "false");
  const w = world(true);
  const r = await answer(w, "hu-q5-1", YES);
  // never "in" while hc couldn't hand it over: the card keeps the hand-up and says it waits
  expect(r).toMatchObject({ ok: true, started: true, waiting: true });
  expect(await state(w, "hu-q5-1")).toMatchObject({ state: "waiting", said: saidKey(YES) });
  // on its trust screen (live, no status yet): Retry, or the card asked again, types nothing into it
  w.hub.terminals.set("t7", { address: "t7", state: "live", status: null, turn: 0, labels: { ...SPACE } });
  w.shows("t7");
  expect(await answer(w, "hu-q5-1", YES)).toMatchObject({ waiting: true });
  await Bun.sleep(100);
  expect(w.sent).toEqual([]);
  expect(await state(w, "hu-q5-1")).toMatchObject({ state: "waiting" });
  // the person answers the screen in its terminal: it goes, once, and only then counts as in
  w.hub.terminals.get("t7").status = { state: "idle" };
  for (let i = 0; i < 50 && !w.sent.length; i++) await Bun.sleep(20);
  expect(w.sent).toEqual([{ addr: "t7", text: YES }]);
  expect(await state(w, "hu-q5-1")).toMatchObject({ state: "went", said: saidKey(YES) });
  expect(await answer(w, "hu-q5-1", YES)).toMatchObject({ ok: true });
  expect(w.sent.length).toBe(1);
  expect(runs().length).toBe(1);
});

test("an Assistant that ends before the answer reached it: failed, and its Retry (the same id) goes again", async () => {
  writeFileSync(first, "false");
  const w = world(true);
  await answer(w, "hu-q6-1", YES);
  w.hub.terminals.set("t7", { address: "t7", state: "finished", status: null, labels: { ...SPACE } });
  for (let i = 0; i < 50; i++) { if ((await state(w, "hu-q6-1")).state === "failed") break; await Bun.sleep(20); }
  // its words kept: the card still shows which answer, with Retry (review: a failure lost them)
  expect(await state(w, "hu-q6-1")).toMatchObject({ state: "failed", error: expect.stringContaining("ended"), said: saidKey(YES) });
  expect(w.sent).toEqual([]);
  // Retry: a fresh start again (the space has no Assistant), the answer its first message
  writeFileSync(first, "true");
  w.hub.terminals.delete("t7");
  expect(await answer(w, "hu-q6-1", YES)).toMatchObject({ ok: true, started: true });
  expect(runs().length).toBe(2);
  expect(await state(w, "hu-q6-1")).toMatchObject({ state: "went" });
});

test("an Assistant that fails to start: the answer is not in, and Retry tries again", async () => {
  const w = world(true);
  writeFileSync(hcFile.replace(/hc$/, "hc-fail"), "#!/bin/sh\necho 'herdr-core: no such template' >&2\nexit 1\n", { mode: 0o755 });
  process.env.SHEPHERDR_HC = hcFile.replace(/hc$/, "hc-fail");
  try {
    await expect(answer(w, "hu-q7-1", YES)).rejects.toThrow("no such template");
    expect(await state(w, "hu-q7-1")).toMatchObject({ state: "unknown" });
  } finally {
    process.env.SHEPHERDR_HC = hcFile;
  }
  expect(await answer(w, "hu-q7-1", YES)).toMatchObject({ ok: true, started: true });
  expect(runs().length).toBe(1);
});

const until = async (ok: () => Promise<boolean> | boolean, ms = 5000) => { for (let t = Date.now(); Date.now() - t < ms && !(await ok()); ) await Bun.sleep(20); };

test("a restart, then a replay while the kept answer goes in: refused, or the same one, never a second send", async () => {
  const w = world();
  const t = w.hub.terminals.get("t1");
  t.status = { state: "blocked" };
  expect(await answer(w, "hu-q8-1", YES)).toMatchObject({ waiting: true });
  // a restart: what waits comes back from disk; nothing else is known here
  forgetHeld();
  forgetAll();
  w.slowly(1500);
  t.status = { state: "idle" };
  await until(async () => (await state(w, "hu-q8-1")).state === "sending");
  expect(await state(w, "hu-q8-1")).toMatchObject({ state: "sending", said: saidKey(YES) });
  // (main's line took it out of the held list first: another answer under its id went as a second message)
  expect(await answer(w, "hu-q8-1", NO)).toMatchObject({ ok: false, answered: true, said: saidKey(YES) });
  expect(await answer(w, "hu-q8-1", YES)).toMatchObject({ ok: true, waiting: true });
  await until(async () => (await state(w, "hu-q8-1")).state === "went");
  expect(w.sent.map((s) => s.text)).toEqual([YES]);
  expect(await answer(w, "hu-q8-1", NO)).toMatchObject({ ok: false, answered: true, said: saidKey(YES) });
});

test("a restart while kept answers go in: one already in, or one on its way, is never typed again", async () => {
  const w = world();
  const t = w.hub.terminals.get("t1");
  t.status = { state: "blocked" };
  expect(await answer(w, "hu-q11-1", YES)).toMatchObject({ waiting: true });
  expect(await answer(w, "hu-q11-2", NO)).toMatchObject({ waiting: true });
  w.slowly(800);
  t.status = { state: "idle" };
  // the first is in, the second on its way: the service stops here and starts again
  await until(async () => (await state(w, "hu-q11-1")).state === "went" && (await state(w, "hu-q11-2")).state === "sending");
  forgetHeld();
  forgetAll();
  await until(async () => (await state(w, "hu-q11-2")).state !== "sending" && (await state(w, "hu-q11-2")).state !== "waiting");
  await Bun.sleep(2500);
  // (the held line on disk kept both until its pass ended: the restart typed them again)
  expect(w.sent.map((s) => s.text)).toEqual([YES, NO]);
  expect(await state(w, "hu-q11-1")).toMatchObject({ state: "went" });
});

test("the service stops after an answer reached the agent, before it noted so: unsure, and Retry finds it in, never sends again", async () => {
  const w = world();
  w.slowly(400);
  const going = answer(w, "hu-q13-1", YES);
  await until(async () => (await state(w, "hu-q13-1")).state === "sending");
  // it stops here: what is on disk is all a new one knows (the send still lands in the agent)
  forgetHeld();
  forgetAll();
  await going.catch(() => null);
  expect(w.sent.map((s) => s.text)).toEqual([YES]);
  // (main's restart knew nothing of it: unknown, and Retry by the same id typed it a second time)
  expect(await state(w, "hu-q13-1")).toMatchObject({ state: "unsure", said: saidKey(YES) });
  expect(await answer(w, "hu-q13-1", NO)).toMatchObject({ ok: false, answered: true, said: saidKey(YES) });
  expect(await answer(w, "hu-q13-1", YES)).toMatchObject({ ok: true, already: true });
  expect(w.sent.map((s) => s.text)).toEqual([YES]);
  expect(await state(w, "hu-q13-1")).toMatchObject({ state: "went", said: saidKey(YES) });
});

test("the service stops before an answer reached the agent: unsure, and Retry sends it, once", async () => {
  const w = world();
  // it began (kept on disk) and the service stopped before anything was typed
  noteBegun("hu-q14-1", saidKey(YES));
  forgetHeld();
  forgetAll();
  expect(await state(w, "hu-q14-1")).toMatchObject({ state: "unsure", said: saidKey(YES) });
  expect(await answer(w, "hu-q14-1", YES)).toMatchObject({ ok: true });
  expect(await answer(w, "hu-q14-1", YES)).toMatchObject({ ok: true });
  expect(w.sent.map((s) => s.text)).toEqual([YES]);
  expect(await state(w, "hu-q14-1")).toMatchObject({ state: "went" });
});

test("a first message kept for an offline machine starts its Assistant once that is back: waiting until then, then in", async () => {
  const w = world(true);
  w.compat.spaceList = [{ id: "m1/sp2", machine: "m1", folder: "/srv/shop", assistant: null }];
  w.compat.addrOf = () => null;
  const send = (text: string) => act(w.hub, { type: "send", chat: "p:m1:sp2", text, human: true, cid: "hu-q9-1" }, w.compat) as Promise<any>;
  expect(await send(YES)).toMatchObject({ ok: true, waiting: true });
  expect(await state(w, "hu-q9-1")).toMatchObject({ state: "waiting", said: saidKey(YES) });
  expect(await send(NO)).toMatchObject({ ok: false, answered: true, said: saidKey(YES) });
  expect(runs()).toEqual([]);
  // its start takes a moment: asked meanwhile, it is on its way, never unknown (a card would stop asking, with Retry)
  writeFileSync(slowRun, "");
  writeFileSync(machines, JSON.stringify({ machines: [{ name: "m1", state: "connected" }] }));
  // (it was sent again through the send action, whose kept answer for its id still said waiting: no Assistant started)
  const seen = new Set<string>();
  await until(async () => { const s = (await state(w, "hu-q9-1")).state; seen.add(s); return s === "went"; });
  expect([...seen].filter((s) => s !== "waiting" && s !== "sending" && s !== "went")).toEqual([]);
  expect(seen.has("sending")).toBe(true);
  expect(runs().length).toBe(1);
  expect(runs()[0]).toContain("--on m1");
  expect(runs()[0]).toMatch(/Ship it now$/);
  expect(await state(w, "hu-q9-1")).toMatchObject({ state: "went", said: saidKey(YES) });
  expect(await send(YES)).toMatchObject({ ok: true });
  expect(runs().length).toBe(1);
});

test("Retry on a first message stuck in Claude Code's box presses Enter on what is in the box: in only once it leaves", async () => {
  const was = { ...SETTLE };
  Object.assign(SETTLE, { looks: 3, every: 10 });
  try {
    writeFileSync(first, "false");
    const w = world(true);
    // the Assistant's template: its words go first, the answer after them, in one message
    const TPL = "---\ncommand: claude\n---\nYou are this space's Assistant.\nRead the tasks first.\n";
    const b64 = (s: string) => Buffer.from(s).toString("base64");
    w.hub.call = async (_m: string, p: any) => ({ code: 0, stdout: b64(String(p?.argv?.[2] ?? "").includes('cat "$dir/$1.md"') ? TPL : ""), stderr: "" });
    expect(await answer(w, "hu-q12-1", YES)).toMatchObject({ waiting: true });
    writeFileSync(screen, "──────\n❯ You are this space's Assistant.\n──────\n");
    w.shows("t7");
    w.hub.terminals.set("t7", { address: "t7", state: "live", foreground: { name: "claude" }, status: { state: "idle" }, turn: 0, labels: { ...SPACE, "herdr.agent": "claude" } });
    await until(async () => (await state(w, "hu-q12-1")).state === "failed");
    expect(w.sent.map((s) => s.text)).toEqual([`You are this space's Assistant.\nRead the tasks first.\n\n${YES}`]);
    // Retry: the box still holds it, so Enter, and still there: stuck again, never "in"
    // (the answer's own words aren't what the box shows: the check took that as "the box let it go")
    expect(await answer(w, "hu-q12-1", YES).catch((e: Error) => ({ ok: false, error: e.message }))).toMatchObject({ ok: false, error: expect.stringContaining("message box") });
    expect(await state(w, "hu-q12-1")).toMatchObject({ state: "failed", said: saidKey(YES) });
    expect(readFileSync(ran, "utf8")).toContain("keys t7 enter");
    // Enter took this time: in, and never typed a second time
    writeFileSync(screen, "──────\n❯ \n──────\n");
    expect(await answer(w, "hu-q12-1", YES)).toMatchObject({ ok: true });
    expect(await state(w, "hu-q12-1")).toMatchObject({ state: "went" });
    expect(w.sent.length).toBe(1);
  } finally {
    Object.assign(SETTLE, was);
  }
});

test("a first message that stays in Claude Code's box: failed as stuck with its words, never counted as in", async () => {
  const was = { ...SETTLE };
  Object.assign(SETTLE, { looks: 3, every: 10 });
  try {
    writeFileSync(first, "false");
    const w = world(true);
    expect(await answer(w, "hu-q10-1", YES)).toMatchObject({ waiting: true });
    // past its start screen, but Claude Code took no Enter: the words sit in its box
    writeFileSync(screen, `──────\n❯ ${YES}\n──────\n`);
    w.hub.terminals.set("t7", { address: "t7", state: "live", foreground: { name: "claude" }, status: { state: "idle" }, turn: 0, labels: { ...SPACE, "herdr.agent": "claude" } });
    await until(async () => (await state(w, "hu-q10-1")).state === "failed");
    expect(w.sent).toEqual([{ addr: "t7", text: YES }]);
    // (main's first message counted hc send's word: "in" while it sat in the box)
    expect(await state(w, "hu-q10-1")).toMatchObject({ state: "failed", said: saidKey(YES) });
  } finally {
    Object.assign(SETTLE, was);
  }
});
