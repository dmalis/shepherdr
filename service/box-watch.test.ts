// #965 (layer 9): the developer's words never sit unsent in an Assistant's box. Through the send interface (act): a
// message sent from the app, then put back in the agent's box (Claude Code's Esc right after it took it; Codex's
// composer), is found at any later look, typed in once more by its Enter when it is exactly the message and the agent
// rests, and otherwise shown Not sent with Send again and Discard. Screens are the real ones (Claude Code 2.1.335, Codex
// 0.172, recorded on a throwaway core); hc is a fake that logs every key.
import { afterAll, afterEach, beforeAll, beforeEach, expect, setDefaultTimeout, setSystemTime, test } from "bun:test";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Compat } from "./compat.ts";
import { act, forgetHeld } from "./actions.ts";
import { boxWatch, EDITED, judge, repliedIn, STEADY, type Watched } from "./box-watch.ts";
import { forgetAll } from "./send-once.ts";
import { AgentState } from "../web/shared/protocol-gen.ts";

setDefaultTimeout(30_000);
const RULE = "─".repeat(60);
const claudeBox = (words: string) => `  ⎿  Interrupted · What should Claude do instead?\n\n${RULE}\n❯ ${words}\n${RULE}\n  Model: Haiku 5.5 | Ctx: 41.9k\n  ⏵⏵ bypass permissions on (shift+tab to cycle)`;
const codexBox = (words: string) => `• I'll stop here.\n\n  Worked for 2s • 3:15 PM\n\n› ${words}\n\n  GPT-6.2-Sol low · ~/dev/notes · Run shell command\n  ← for agents · ? for shortcuts`;
const WORDS = "Switch now, I'll reconnect later";

let dir = "", screen = "", keyLog = "", data = "", prevHc: string | undefined, prevData: string | undefined;
beforeAll(() => {
  dir = mkdtempSync(join(tmpdir(), "box-watch-"));
  screen = join(dir, "screen");
  keyLog = join(dir, "keys");
  data = join(dir, "data");
  mkdirSync(data);
  const hc = join(dir, "hc");
  // hc read prints the screen file; hc keys is logged and takes the box's words (Enter sends them, Ctrl+U clears them);
  // every other call fails loudly
  writeFileSync(hc, `#!/bin/sh\nif [ "$1" = read ]; then cat ${JSON.stringify(screen)}; exit 0; fi\n` +
    `if [ "$1" = keys ]; then echo "$3" >> ${JSON.stringify(keyLog)}; sed -i 's/^\\(❯\\|›\\) .*/\\1 /' ${JSON.stringify(screen)}; exit 0; fi\n` +
    `echo "hc $1: not in this test" >&2\nexit 1\n`, { mode: 0o755 });
  prevHc = process.env.SHEPHERDR_HC;
  prevData = process.env.SHEPHERDR_DATA;
  process.env.SHEPHERDR_HC = hc;
  process.env.SHEPHERDR_DATA = data;
});
afterAll(() => {
  if (prevHc === undefined) delete process.env.SHEPHERDR_HC; else process.env.SHEPHERDR_HC = prevHc;
  if (prevData === undefined) delete process.env.SHEPHERDR_DATA; else process.env.SHEPHERDR_DATA = prevData;
  rmSync(dir, { recursive: true, force: true });
});
let clock = 0;
beforeEach(() => {
  forgetAll();
  forgetHeld(true);
  writeFileSync(keyLog, "");
  clock = Date.now();
  setSystemTime(new Date(clock));
});
afterEach(() => setSystemTime());
const later = (ms: number) => { clock += ms; setSystemTime(new Date(clock)); };
const keys = () => (existsSync(keyLog) ? readFileSync(keyLog, "utf8").split("\n").filter(Boolean) : []);

function world(agent: "claude" | "codex") {
  const sent: string[] = [];
  const box = agent === "claude" ? claudeBox : codexBox;
  writeFileSync(screen, box(""));
  const t: any = { address: "t1", state: "live", argv: [agent], foreground: { name: agent }, status: { state: "idle", app: agent === "claude" ? "claude-code" : "codex" }, turn: 3, labels: { "shepherdr.role": "coordinator", "shepherdr.space": "sp1", "shepherdr.agent": agent } };
  const items: any[] = [];
  const hub: any = {
    terminals: new Map<string, any>([["t1", t]]),
    on: () => () => {},
    front: async () => "agent",
    send: async (_a: string, text: string) => { sent.push(text); return { code: 0, stdout: "{}", stderr: "" }; },
  };
  const compat = new Compat() as any;
  compat.spaceList = [{ id: "sp1", machine: null, folder: "/srv/shop", assistant: "t1" }];
  compat.addrOf = (k: string) => (k === "p:sp1" ? "t1" : null);
  compat.tasksFor = () => [];
  compat.asks = { of: () => [], open: new Map() };
  compat.reader = () => ({ conv: { items } });
  return { hub, compat, sent, t, items, put: (words: string) => writeFileSync(screen, box(words)) };
}
/** one look now, and one past STEADY: words seen once are not yet words left */
async function twoLooks() {
  await boxWatch.pass(true);
  later(STEADY + 1);
  await boxWatch.pass(true);
}

for (const agent of ["claude", "codex"] as const) {
  test(`${agent}: a message put back in its box after it went is found and typed in once more, once`, async () => {
    const w = world(agent);
    const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: WORDS, cid: `b-${agent}` }, w.compat);
    expect(r).toMatchObject({ ok: true });
    expect(w.sent).toEqual([WORDS]);
    // its log keeps the words (Claude Code wrote them before the Esc cut its turn), with nothing after them
    w.items.push({ kind: "user", text: WORDS, at: Date.now() });
    // Esc: the words are back in its box, and it rests at its prompt
    later(60_000);
    w.put(WORDS);
    await boxWatch.pass(true);
    expect(keys()).toEqual([]);
    later(STEADY + 1);
    await boxWatch.pass(true);
    expect(keys()).toEqual(["enter"]);
    expect(boxWatch.leftOf("t1")).toEqual([]);
    // put back again (another Esc): never a second Enter of Shepherdr's own; the chat says Not sent, since then
    later(5_000);
    w.put(WORDS);
    await twoLooks();
    expect(keys()).toEqual(["enter"]);
    const left = boxWatch.leftOf("t1");
    expect(left.map((x) => [x.cid, x.left?.held, x.left?.busy])).toEqual([[`b-${agent}`, "exact", false]]);
    // Send again presses its Enter, never types it twice
    expect(await act(w.hub, { type: "unsent", do: "again", chat: "p:sp1", cid: `b-${agent}` }, w.compat)).toEqual({ ok: true });
    expect(keys()).toEqual(["enter", "enter"]);
    expect(w.sent).toEqual([WORDS]);
    // its agent answers after it: taken, no longer watched
    w.items.push({ kind: "agent", text: "Switching.", at: Date.now() });
    await boxWatch.pass(true);
    expect(boxWatch.get(`b-${agent}`)).toBeUndefined();
  });

  test(`${agent}: words changed in its box show Not sent; Send again presses nothing, Discard clears nothing`, async () => {
    const w = world(agent);
    await act(w.hub, { type: "send", chat: "p:sp1", text: WORDS, cid: `e-${agent}` }, w.compat);
    later(10_000);
    w.put(`${WORDS} and check the tests`);
    await twoLooks();
    expect(keys()).toEqual([]);
    expect(boxWatch.leftOf("t1").map((x) => x.left?.held)).toEqual(["edited"]);
    await expect(act(w.hub, { type: "unsent", do: "again", chat: "p:sp1", cid: `e-${agent}` }, w.compat)).rejects.toThrow(EDITED);
    expect(await act(w.hub, { type: "unsent", do: "discard", chat: "p:sp1", cid: `e-${agent}` }, w.compat)).toEqual({ ok: true });
    expect(keys()).toEqual([]);
    expect(readFileSync(screen, "utf8")).toContain("and check the tests");
    // discarded: the chat says so, no longer Not sent with actions
    expect(boxWatch.leftOf("t1").map((x) => [!!x.left, !!x.discarded])).toEqual([[false, true]]);
  });

  test(`${agent}: busy with the words in its box: Not sent, no Enter; Discard clears exactly them`, async () => {
    const w = world(agent);
    await act(w.hub, { type: "send", chat: "p:sp1", text: WORDS, cid: `w-${agent}` }, w.compat);
    w.t.status = { state: "working" };
    w.put(WORDS);
    await twoLooks();
    expect(keys()).toEqual([]);
    expect(boxWatch.leftOf("t1").map((x) => [x.left?.held, x.left?.busy])).toEqual([["exact", true]]);
    // a new message meanwhile waits behind them, never glued onto them
    const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "a later delivery", cid: `n-${agent}` }, w.compat);
    expect(r).toMatchObject({ ok: true, waiting: true, waitsFor: "turn" });
    expect(w.sent).toEqual([WORDS]);
    await act(w.hub, { type: "unsent", do: "discard", chat: "p:sp1", cid: `w-${agent}` }, w.compat);
    expect(keys()).toEqual(["ctrl+u"]);
    expect(readFileSync(screen, "utf8")).not.toContain(WORDS);
    // then the later one goes, alone, once it rests
    w.t.status = { state: "idle" };
    for (let i = 0; i < 40 && w.sent.length < 2; i++) await Bun.sleep(100);
    expect(w.sent).toEqual([WORDS, "a later delivery"]);
  });
}

test("words in the box seen on one look only are not yet left (Codex shows a message there while it steers it in)", () => {
  const w: Watched = { addr: "t1", kind: "codex", cid: "c", body: WORDS, text: WORDS, at: 0 };
  const look = { box: WORDS, state: AgentState.WORKING, dialog: false, replied: false };
  expect(judge(w, look, 1000)).toBe("seen");
  expect(judge({ ...w, seen: 1000 }, look, 1000 + STEADY - 1)).toBe("seen");
  expect(judge({ ...w, seen: 1000 }, look, 1000 + STEADY)).toBe("left");
  // its own dialog open, or Shepherdr typed it in once already: left, never a second Enter
  expect(judge({ ...w, seen: 1000 }, { ...look, state: AgentState.RESTING, dialog: true }, 9000)).toBe("left");
  expect(judge({ ...w, seen: 1000, submitted: 500 }, { ...look, state: AgentState.RESTING }, 9000)).toBe("left");
  expect(judge({ ...w, seen: 1000 }, { ...look, state: AgentState.RESTING }, 9000)).toBe("submit");
  // a box that can't be read proves nothing; one without it is clear; an answer after it, taken
  expect(judge(w, { ...look, box: undefined }, 9000)).toBe("unknown");
  expect(judge(w, { ...look, box: "" }, 9000)).toBe("clear");
  expect(judge(w, { ...look, box: "", replied: true }, 9000)).toBe("taken");
  expect(judge(w, { ...look, state: AgentState.GONE }, 9000)).toBe("gone");
});

test("taken only once its agent answered after it: the log's user item alone is not enough", () => {
  const w = { text: WORDS, at: 10_000 };
  expect(repliedIn([{ kind: "user", text: WORDS, at: 10_500 }], w)).toBe(false);
  expect(repliedIn([{ kind: "user", text: WORDS, at: 10_500 }, { kind: "agent", text: "ok", at: 11_000 }], w)).toBe(true);
  // the same words long before (another day's message) are not this one
  expect(repliedIn([{ kind: "user", text: WORDS, at: 1 }, { kind: "agent", text: "ok", at: 2 }].map((x) => ({ ...x, at: x.at - 600_000 })), w)).toBe(false);
});

test("a service restart keeps what it watches", async () => {
  const w = world("claude");
  await act(w.hub, { type: "send", chat: "p:sp1", text: WORDS, cid: "r-1" }, w.compat);
  forgetHeld(false);
  expect(boxWatch.get("r-1")?.text).toBe(WORDS);
});
