// dmalis/shepherdr#657: a question card's answer reaches Shepherdr exactly once. The card sends by the question's one
// id (web/plugins/alerts/answer-once.ts answerKey); here the service's side of each case #592's checks found:
// - two tabs, or a reload while a send is unconfirmed: the same id with another answer is refused, told which went;
// - a newer pick while an older one is on its way or waits its turn: refused the same way, never a second send;
// - an Assistant hc couldn't hand the answer to (its start screen, first_message.sent false), or that ended first:
//   waiting, then went in only once it really goes, or failed; never typed into its start screen;
// - the same send replayed before a fresh Assistant shows here: one start, one answer.
// Fake hub and a stand-in hc, no real agent.
import { afterAll, beforeEach, expect, setDefaultTimeout, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Compat } from "./compat.ts";
import * as A from "./actions.ts";
import { forgetAll } from "./send-once.ts";
import { saidKey } from "../web/shared/said.ts";

const { act, forgetHeld } = A;
setDefaultTimeout(30_000);
// (the first message of a fresh Assistant is looked for this often here, not every 2 s)
if ((A as any).FIRST_WAIT) (A as any).FIRST_WAIT.every = 20;

const SPACE = { "herdr.role": "coordinator", "herdr.coordinator.space": "sp1", "herdr.space": "sp1", "herdr.agent": "codex" };
const Q = "“Ship it now or wait for the release?”";
const YES = `${Q}: Ship it now`, NO = `${Q}: Wait for the release`;

// hc for a fresh start: records each run, answers as herdr-core does; `first` says whether it handed over the message
const dir = mkdtempSync(join(tmpdir(), "shep-answer-once-")), ran = join(dir, "ran.txt"), first = join(dir, "first"), hcFile = join(dir, "hc");
writeFileSync(hcFile, `#!/bin/sh\nprintf '%s\\n' "$*" >> "${ran}"\n[ "$1" = run ] && echo "{\\"address\\":\\"t7\\",\\"first_message\\":{\\"sent\\":$(cat "${first}")}}"\nexit 0\n`, { mode: 0o755 });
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
  return { hub, compat, sent, slowly: (ms: number) => { slow = ms; }, shows: (a: string) => { addr = a; } };
}
const answer = (w: { hub: any; compat: any }, key: string, text: string) => act(w.hub, { type: "send", chat: "p:sp1", text, human: true, cid: key }, w.compat) as Promise<any>;
const state = (w: { hub: any; compat: any }, key: string) => act(w.hub, { type: "send-state", cid: key }, w.compat) as Promise<any>;

beforeEach(() => { forgetAll(); forgetHeld(true); writeFileSync(ran, ""); writeFileSync(first, "true"); });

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
  expect(await state(w, "hu-q6-1")).toMatchObject({ state: "failed", error: expect.stringContaining("ended") });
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
