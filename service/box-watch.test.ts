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
import { boxWatch, CHANGED, EDITED, GONE_WORDS, judge, priorIn, repliedIn, STEADY, type Watched } from "./box-watch.ts";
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

  test(`${agent}: words changed in its box show Not sent; Send again and Discard press nothing, and a later send waits`, async () => {
    const w = world(agent);
    await act(w.hub, { type: "send", chat: "p:sp1", text: WORDS, cid: `e-${agent}` }, w.compat);
    later(10_000);
    w.put(`${WORDS} and check the tests`);
    await twoLooks();
    expect(keys()).toEqual([]);
    expect(boxWatch.leftOf("t1").map((x) => x.left?.held)).toEqual(["edited"]);
    await expect(act(w.hub, { type: "unsent", do: "again", chat: "p:sp1", cid: `e-${agent}` }, w.compat)).rejects.toThrow(EDITED);
    // they are the developer's words now: never cleared, and still Not sent (they hold the line)
    await expect(act(w.hub, { type: "unsent", do: "discard", chat: "p:sp1", cid: `e-${agent}` }, w.compat)).rejects.toThrow(CHANGED);
    expect(keys()).toEqual([]);
    expect(readFileSync(screen, "utf8")).toContain("and check the tests");
    expect(boxWatch.leftOf("t1").map((x) => [x.left?.held, !!x.discarded])).toEqual([["edited", false]]);
    const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "a later delivery", cid: `n-${agent}` }, w.compat);
    expect(r).toMatchObject({ ok: true, waiting: true });
    expect(w.sent).toEqual([WORDS]);
  });

  test(`${agent}: a send right after another, while that one's words still show in its box, is never typed onto them`, async () => {
    const w = world(agent);
    await act(w.hub, { type: "send", chat: "p:sp1", text: WORDS, cid: `f-${agent}` }, w.compat);
    // still in its box (Claude Code reading its pictures, Codex steering it in): no look of the watch has seen it yet
    w.put(WORDS);
    const r: any = await act(w.hub, { type: "send", chat: "p:sp1", text: "a later delivery", cid: `g-${agent}` }, w.compat);
    expect(r).toMatchObject({ ok: true, waiting: true });
    await Bun.sleep(1_200);
    expect(w.sent).toEqual([WORDS]);
    expect(keys()).toEqual([]);
  });

  test(`${agent}: Send again after the developer sent it from its terminal types nothing (never twice)`, async () => {
    const w = world(agent);
    await act(w.hub, { type: "send", chat: "p:sp1", text: WORDS, cid: `s-${agent}` }, w.compat);
    w.t.status = { state: "working" };
    w.put(WORDS);
    await twoLooks();
    expect(boxWatch.leftOf("t1").length).toBe(1);
    // the developer pressed Enter in its terminal: its box is clear and its log has it, not yet answered
    w.put("");
    w.items.push({ kind: "user", id: "u9", text: WORDS, at: Date.now() });
    expect(await act(w.hub, { type: "unsent", do: "again", chat: "p:sp1", cid: `s-${agent}` }, w.compat)).toEqual({ ok: true });
    expect(w.sent).toEqual([WORDS]);
    expect(keys()).toEqual([]);
  });

  test(`${agent}: an earlier message of the same words, answered, never counts as this one taken`, async () => {
    const w = world(agent);
    w.items.push({ kind: "user", id: "u1", text: "Go ahead", at: Date.now() - 30_000 }, { kind: "agent", id: "a1", text: "Done.", at: Date.now() - 29_000 });
    await act(w.hub, { type: "send", chat: "p:sp1", text: "Go ahead", cid: `h-${agent}` }, w.compat);
    await boxWatch.pass(true);
    expect(boxWatch.get(`h-${agent}`)).toBeDefined();
    // its log gets it, then an Esc hands it back: found, and its Enter once
    w.items.push({ kind: "user", id: "u2", text: "Go ahead", at: Date.now() });
    later(10_000);
    w.put("Go ahead");
    await twoLooks();
    expect(keys()).toEqual(["enter"]);
    // answered now: taken
    w.put("");
    w.items.push({ kind: "agent", id: "a2", text: "On it.", at: Date.now() });
    await boxWatch.pass(true);
    expect(boxWatch.get(`h-${agent}`)).toBeUndefined();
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

test("claude: a send whose Enter didn't take (stuck in its box) is watched as any left words are", async () => {
  const w = world("claude");
  w.hub.send = async (_a: string, text: string) => { w.sent.push(text); w.put(text); return { code: 0, stdout: "{}", stderr: "" }; };
  await act(w.hub, { type: "send", chat: "p:sp1", text: WORDS, cid: "k1" }, w.compat).catch(() => null);
  expect(boxWatch.get("k1")).toMatchObject({ addr: "t1", body: WORDS });
  later(10_000);
  await twoLooks();
  expect(keys()).toEqual(["enter"]);
  expect(w.sent).toEqual([WORDS]);
}, 40_000);

test("the receipt: the log's last message of the same words before it went", () => {
  const items = [{ kind: "user", id: "u1", text: "Go ahead", at: 1 }, { kind: "agent", id: "a1", text: "Done", at: 2 }];
  expect(priorIn(items, "Go ahead")).toBe("u1");
  expect(priorIn(items, "Stop")).toBeUndefined();
  expect(repliedIn(items, { text: "Go ahead", at: 2, prior: "u1" })).toBe(false);
  expect(repliedIn([...items, { kind: "user", id: "u2", text: "Go ahead", at: 3 }, { kind: "agent", id: "a2", text: "ok", at: 4 }], { text: "Go ahead", at: 2, prior: "u1" })).toBe(true);
});

test("a service restart keeps what it watches", async () => {
  const w = world("claude");
  await act(w.hub, { type: "send", chat: "p:sp1", text: WORDS, cid: "r-1" }, w.compat);
  forgetHeld(false);
  expect(boxWatch.get("r-1")?.text).toBe(WORDS);
});

// The chat: Claude Code's real log of a message it handed back to its box (taken from its queue, then the Esc cut its
// turn before any answer). Its user item is there, so the chat showed it as yours and Read; now it says Not sent.
import * as CL from "../core/chat-log.js";
const { LOG, Conversation, records } = CL as any;
async function conv(lines: unknown[]) {
  const d = mkdtempSync(join(tmpdir(), "box-chat-"));
  const f = join(d, "log.jsonl");
  writeFileSync(f, lines.map((l) => JSON.stringify(l)).join("\n") + "\n");
  const out = await new Response(Bun.spawn(["sh", "-c", LOG, "log", "tail", f, "0"], { stdout: "pipe", stderr: "ignore" }).stdout).text();
  rmSync(d, { recursive: true });
  const c = new Conversation("claude");
  c.feed(records(out).records);
  return c;
}
test("the chat marks words left in the box Not sent, on its log's copy or where it was sent, and a discarded one quietly", async () => {
  const at = new Date(clock).toISOString();
  const user = (id: string, content: unknown) => ({ parentUuid: null, isSidechain: false, type: "user", message: { role: "user", content }, uuid: id, timestamp: at });
  const handedBack = [
    user("u0", "Run the loop"),
    { type: "queue-operation", operation: "enqueue", timestamp: at, sessionId: "s", content: WORDS },
    { type: "queue-operation", operation: "dequeue", timestamp: at, sessionId: "s" },
    user("x", [{ type: "text", text: "[Request interrupted by user for tool use]" }]),
    user("u1", WORDS),
  ];
  const c = new Compat() as any;
  c.chats.set("p:local:shop", "t2");
  c.terminalsOf = () => ({ name: "assistant-shop", labels: { "shepherdr.role": "coordinator" } });
  const t = { state: "live", labels: { "shepherdr.role": "coordinator" }, status: { state: "idle", app: "claude-code" } };
  let shown = "";
  boxWatch.bind({ hc: async (a) => { if (a[0] === "keys") shown = claudeBox(""); return { code: 0, stdout: a[0] === "read" ? shown : "", stderr: "" }; }, terminal: () => t, items: () => [], now: () => clock });
  const read = async (lines: unknown[]) => c.chat("p:local:shop", { conv: await conv(lines), start: 0, machine: null, addr: "t2", kind: "claude" }, t).messages.filter((m: any) => m.who === "you").map((m: any) => ({ text: m.text, cid: m.cid, unsent: m.unsent }));
  // sent from the page, then its words back in the box while it works: Not sent, since the first look that saw them
  c.noteSend("t2", { cid: "k1", text: WORDS, files: [], at: clock });
  boxWatch.watch("t2", "claude", { cid: "k1", body: WORDS, text: WORDS, at: clock });
  t.status.state = "working";
  shown = claudeBox(WORDS);
  const since = clock;
  await twoLooks();
  expect(await read(handedBack)).toEqual([{ text: "Run the loop", cid: undefined, unsent: undefined }, { text: WORDS, cid: "k1", unsent: { since, busy: true } }]);
  // its log never had it: shown where it was sent, with the same mark
  expect((await read(handedBack.slice(0, 1))).at(-1)).toEqual({ text: WORDS, cid: "k1", unsent: { since, busy: true } });
  // discarded: the log's copy stays, a quiet Not sent; nothing where the log never had it
  await boxWatch.discard("k1");
  expect((await read(handedBack)).at(-1)).toEqual({ text: WORDS, cid: "k1", unsent: { since: clock, discarded: true } });
  expect((await read(handedBack.slice(0, 1))).map((m: any) => m.text)).toEqual(["Run the loop"]);
});

// 12e's final check: a send watched in its log only (a restored unknown one, a started agent's first message) may find
// the developer's own new draft of the same words in its box: Send again and Discard never press a key there
for (const agent of ["claude", "codex"] as const) {
  test(`${agent}: Send again and Discard never touch a box whose message is watched in its log only`, async () => {
    const w = world(agent);
    await act(w.hub, { type: "send-state", cid: "none" }, w.compat);
    boxWatch.watch("t1", agent, { cid: `lo-${agent}`, body: WORDS, text: WORDS, at: Date.now(), logOnly: true });
    w.put(WORDS);
    await expect(act(w.hub, { type: "unsent", do: "again", chat: "p:sp1", cid: `lo-${agent}` }, w.compat)).rejects.toThrow(GONE_WORDS);
    await expect(act(w.hub, { type: "unsent", do: "discard", chat: "p:sp1", cid: `lo-${agent}` }, w.compat)).rejects.toThrow(GONE_WORDS);
    expect(keys()).toEqual([]);
    expect(w.sent).toEqual([]);
    expect(readFileSync(screen, "utf8")).toContain(WORDS);
    // still watched for its receipt
    expect(boxWatch.get(`lo-${agent}`)).toBeDefined();
  });
}
