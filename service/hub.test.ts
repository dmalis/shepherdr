import { describe, expect, test } from "bun:test";
import { Hub, newsOf } from "./hub.ts";
import { refusal } from "../core/send.js";

// The person's words go with no caller: hc send would name the service as the sender, and another machine's core
// would wrap them in <hc from="<core>/ppid:…"> ("Another agent").
function linked(answer: (method: string, p: any) => any) {
  const hub = new Hub("hc"), calls: [string, any][] = [];
  (hub as any).client = { call: async (method: string, p: any) => { calls.push([method, p]); return answer(method, p); } };
  return { hub, calls };
}

test("send goes as the person: no caller, hc send's result", async () => {
  const { hub, calls } = linked(() => ({ started: true, status: "done", turn: 3 }));
  const r = await hub.send("mac-mini/t7", "hello?");
  expect(calls.filter(([m]) => m === "terminal.send")).toEqual([["terminal.send", { terminal: "mac-mini/t7", text: "hello?" }]]);
  expect(r.code).toBe(0);
});

test("a refusal reads as hc send's", async () => {
  const { hub } = linked(() => { throw Object.assign(new Error("t7 is asking something"), { kind: "blocked" }); });
  const r = await hub.send("t7", "hi");
  expect(r.code).not.toBe(0);
  expect(refusal(r)).toEqual({ kind: "blocked", message: "t7 is asking something" });
});

test("no core: it says so at once", async () => {
  const r = await new Hub("hc").send("t7", "hi");
  expect(refusal(r).kind).toBe("unavailable");
});

// SHEP-324: herdr-core lost the agent (or it exited) and left a plain shell: nothing is typed, the sender is told why.
const SHELL_T = { address: "t7", state: "live", labels: { "shepherdr.agent": "claude" }, foreground: { name: "bash", argv: ["/bin/bash"], pid: 9 } };
const CLAUDE_T = { ...SHELL_T, foreground: { name: "claude", argv: ["claude", "--resume", "x"], pid: 10 } };

test("a plain shell in front: nothing typed, refused as no_agent in plain words", async () => {
  const { hub, calls } = linked((m) => (m === "terminal.get" ? SHELL_T : { started: true }));
  const r = await hub.send("t7", "rm -rf build && say hi");
  expect(calls.map(([m]) => m)).toEqual(["terminal.get"]);
  expect(refusal(r).kind).toBe("no_agent");
  expect(refusal(r).message).toContain("plain shell");
});

test("the live list can lag: herdr-core's answer now decides", async () => {
  const { hub, calls } = linked((m) => (m === "terminal.get" ? SHELL_T : { started: true }));
  hub.terminals.set("t7", CLAUDE_T as any);
  expect((await hub.send("t7", "hi")).code).not.toBe(0);
  expect(calls.some(([m]) => m === "terminal.send")).toBe(false);
});

test("another program in front of a Claude Code terminal: nothing typed", async () => {
  const { hub, calls } = linked((m) => (m === "terminal.get" ? { ...SHELL_T, foreground: { name: "vim", argv: ["vim"] } } : { started: true }));
  expect(refusal(await hub.send("t7", "hi")).kind).toBe("no_agent");
  expect(calls.some(([m]) => m === "terminal.send")).toBe(false);
});

test("its agent in front (and fish running it, #780): the words go", async () => {
  for (const t of [CLAUDE_T, { ...SHELL_T, foreground: { name: "fish", argv: ["fish", "-ic", "claude; exec fish -i"] } }]) {
    const { hub, calls } = linked((m) => (m === "terminal.get" ? t : { started: true }));
    expect((await hub.send("t7", "hi")).code).toBe(0);
    expect(calls.map(([m]) => m)).toEqual(["terminal.get", "terminal.read", "terminal.send"]);
  }
});

// A Claude Code whose turn ended but whose background shell still runs says "working · 1 shell still running": the
// service keeps it at rest (core/send.js atRest), so no chat shows dots, no task or count says Working, no send steers.
test("background work alone is no turn: every record the hub keeps says done, with what still runs as bg", () => {
  const hub = new Hub("hc");
  const ev = (type: string, terminal: string, data: any) => (hub as any).event({ method: "event", params: { type, terminal, data } });
  const bg = { app: "claude-code", state: "working", msg: "1 shell still running" };
  (hub as any).event({ method: "missed", params: { terminals: [{ address: "t1", state: "live", status: bg }, { address: "t2", state: "live", status: { state: "working", msg: "Running npm test" } }] } });
  expect(hub.terminals.get("t1")?.status).toEqual({ app: "claude-code", state: "done", bg: "1 shell still running" } as any);
  expect(hub.terminals.get("t2")?.status?.state).toBe("working");
  // its background work wakes it: a real turn, working again
  ev("status", "t1", { status: { app: "claude-code", state: "working", msg: "Reading the watcher's output" }, status_ms: 2 });
  expect(hub.terminals.get("t1")?.status?.state).toBe("working");
  ev("status", "t1", { status: { app: "claude-code", state: "working", msg: "2 shells still running" }, status_ms: 3 });
  expect(hub.terminals.get("t1")?.status).toEqual({ app: "claude-code", state: "done", bg: "2 shells still running" } as any);
  ev("created", "t3", { address: "t3", state: "live", status: bg });
  expect(hub.terminals.get("t3")?.status?.state).toBe("done");
  ev("labels", "t3", { record: { address: "t3", state: "live", labels: { a: "b" }, status: bg } });
  expect(hub.terminals.get("t3")?.status?.state).toBe("done");
});

// Layer 6b (docs/specs/layers/6-agent-state.md, "The Hub's word"): the one subscription keeps each terminal's word, and
// tells its listeners of each word that changed, whatever brought the change: an event, or a missed one's snapshot.
describe("the hub's word per terminal", () => {
  const CC = { name: "claude", argv: ["claude"] };
  const live = (address: string, status: any, turn = 1) => ({ address, state: "live", status, status_ms: 10, turn, foreground: CC });
  function heard(at = { t: 1_000_000 }) {
    const hub = new Hub("hc"), told: [string, any][] = [];
    hub.clock = () => at.t;
    hub.on((e: any) => { if (e.type === "agent") told.push([e.terminal, e.data]); });
    const ev = (type: string, terminal: string, data: any) => (hub as any).event({ method: "event", params: { type, terminal, data } });
    const snap = (terminals: any[]) => (hub as any).event({ method: "missed", params: { terminals } });
    const beat = () => (hub as any).event({ method: "heartbeat", params: { seq: 1 } });
    return { hub, told, ev, snap, beat, at };
  }

  test("an event that changes a terminal's word tells the listeners once, with the word", () => {
    const { hub, told, ev, snap } = heard();
    snap([live("t1", { state: "idle" })]);
    told.length = 0;
    ev("status", "t1", { status: { app: "claude-code", state: "working" }, status_ms: 20 });
    expect(told).toEqual([["t1", expect.objectContaining({ state: "working", known: true })]]);
    expect(hub.word("t1")).toMatchObject({ state: "working", since: 20, known: true });
    // the same word again (a new status message, still working): nothing to tell
    ev("status", "t1", { status: { app: "claude-code", state: "working", msg: "Running tests" }, status_ms: 30 });
    expect(told.length).toBe(1);
    // a title is no change of word
    ev("title", "t1", { title: "⠋ claude" });
    expect(told.length).toBe(1);
    // herdr-core's recorded trust screen: asking for trust
    ev("status", "t1", { status: { app: "claude-code", kind: "permission", msg: "trust this folder", state: "blocked" }, status_ms: 40 });
    expect(told.at(-1)).toEqual(["t1", expect.objectContaining({ state: "asking", asks: "trust" })]);
    ev("finished", "t1", { reason: "exited", finished_ms: 50 });
    expect(told.at(-1)).toEqual(["t1", expect.objectContaining({ state: "gone", cause: "exited" })]);
    ev("removed", "t1", {});
    expect(told.at(-1)).toEqual(["t1", expect.objectContaining({ state: "gone", cause: "no terminal" })]);
    expect(hub.word("t1").state).toBe("gone");
  });

  test("a missed event recovered from the snapshot: each word that changed is told, the rest are not", () => {
    const { told, snap } = heard();
    snap([live("t1", { state: "idle" }), live("t2", { state: "working" }), live("t3", { state: "done" })]);
    expect(told.map(([t, w]) => [t, w.state])).toEqual([["t1", "resting"], ["t2", "working"], ["t3", "resting"]]);
    told.length = 0;
    // meanwhile t1 started working, t2's turn ended, t3 went away and t4 came: the events were missed
    snap([live("t1", { state: "working" }), live("t2", { state: "done" }, 2), live("t4", null, 0)]);
    expect(told.map(([t, w]) => [t, w.state]).sort()).toEqual([["t1", "working"], ["t2", "resting"], ["t3", "gone"], ["t4", "starting"]]);
  });

  test("a lost event stream is itself a state: no heartbeat for 45 s, every word says it isn't known since", () => {
    const { hub, told, snap, beat, at } = heard();
    snap([live("t1", { state: "working" })]);
    told.length = 0;
    at.t += 30_000;
    beat();
    at.t += 44_000;
    hub.sweep();
    expect(hub.known()).toBe(true);
    expect(told).toEqual([]);
    at.t += 2_000;
    hub.sweep();
    expect(hub.known()).toBe(false);
    const since = new Date(1_030_000).toISOString();
    expect(hub.word("t1")).toMatchObject({ state: "working", known: false, cause: `not known since ${since}` });
    expect(told).toEqual([["t1", expect.objectContaining({ known: false, cause: `not known since ${since}` })]]);
    // told once, not on every sweep
    hub.sweep();
    expect(told.length).toBe(1);
    // the stream back: a heartbeat, and the word is live again and told so
    beat();
    expect(hub.known()).toBe(true);
    expect(told.at(-1)).toEqual(["t1", expect.objectContaining({ state: "working", known: true, cause: null })]);
  });

  // layer 6c (review round 1 of 6b): a lost stream that comes back with a missed event's snapshot tells each word from
  // the snapshot, never the stale word as known first (a subscriber heard working, then resting)
  test("a recovery snapshot is applied before any word is told as known again", () => {
    const { hub, told, snap, at } = heard();
    snap([live("t1", { state: "working" })]);
    at.t += 50_000;
    hub.sweep();
    expect(hub.word("t1")).toMatchObject({ state: "working", known: false });
    told.length = 0;
    // meanwhile its turn ended: the stream comes back with the snapshot that says so
    snap([live("t1", { state: "done" }, 2)]);
    expect(told).toEqual([["t1", expect.objectContaining({ state: "resting", known: true, cause: null })]]);
    // and an event that ends a silence: its own change first, so its old word is never told as known
    at.t += 50_000;
    hub.sweep();
    told.length = 0;
    (hub as any).event({ method: "event", params: { type: "status", terminal: "t1", data: { status: { state: "working" }, status_ms: 99 } } });
    expect(told).toEqual([["t1", expect.objectContaining({ state: "working", known: true })]]);
  });

  // layer 6c (review round 1 of 6b): the Hub's word reads the prompts its program doesn't report from the terminal's open
  // screen card, as the engine's word does: Codex's trust screen asks as trust, not starting
  test("a screen-only prompt is in the Hub's word: Codex's trust screen asks as trust, told when the card opens and closes", () => {
    const { hub, told, snap } = heard();
    const screens = new Map<string, any>();
    hub.screenOf = (a: string) => screens.get(a) ?? null;
    const codex = { address: "t5", state: "live", status: null, turn: 0, labels: { "shepherdr.agent": "codex" }, foreground: { name: "codex", argv: ["codex"] } };
    snap([codex]);
    expect(told.at(-1)).toEqual(["t5", expect.objectContaining({ state: "starting" })]);
    screens.set("t5", { all: "  Trust this folder? Codex can read, edit, and run files here.\n› 1. Trust and continue\n  2. Quit", choices: [{ label: "Trust and continue" }, { label: "Quit" }] });
    hub.retell(["t5"]);
    expect(hub.word("t5")).toMatchObject({ state: "asking", asks: "trust", cause: "Asks to trust this folder" });
    expect(told.at(-1)).toEqual(["t5", expect.objectContaining({ state: "asking", asks: "trust" })]);
    // and Claude Code's Auto mode screen on an Assistant that reported idle: its own menu
    screens.set("t6", "  Make auto mode your default permission mode?\n\n  ❯ Yes, set auto mode as my default permission mode\n    No, keep Default");
    snap([codex, { address: "t6", state: "live", status: { app: "claude-code", state: "idle" }, turn: 0, labels: { "shepherdr.agent": "claude" }, foreground: { name: "claude", argv: ["claude"] } }]);
    expect(hub.word("t6")).toMatchObject({ state: "asking", asks: "menu", cause: "its Auto mode screen" });
    // answered in its terminal: the card closes, the word is told again
    screens.delete("t5");
    hub.retell();
    expect(told.at(-1)).toEqual(["t5", expect.objectContaining({ state: "starting" })]);
  });

  test("a word is news for nobody else: the task list's and the jobs' rebuilds don't run twice for it", () => {
    expect(newsOf({ type: "agent", terminal: "t1" })).toBe(false);
    expect(newsOf({ type: "status", terminal: "t1" })).toBe(true);
  });
});
