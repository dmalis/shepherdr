// An agent's own menu (dmalis/shepherdr never-stalls 4a): Codex's rate-limit model switch, read only off its screen.
// test/agent-menu-screens.json holds the screens; shepherdr-task's twin (shepherdr_task/agent_menu.py) reads the same file.
import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { agentMenuOf, MENU, ScreenWatch } from "./screens.js";

const { screens } = JSON.parse(readFileSync(join(import.meta.dir, "..", "test", "agent-menu-screens.json"), "utf8"));
const RATE = { id: "rate-limit", cli: "Codex", what: "its rate-limit menu" };

describe("an agent's own menu, read off its screen", () => {
  for (const s of screens) {
    test(`${s.why}: ${s.menu ?? "none"}`, () => {
      expect(agentMenuOf(s.text.join("\n"))?.id ?? null).toBe(s.menu);
      // layer 6c: when its limit resets, its heading wrapped or not
      if (s.reset) expect(agentMenuOf(s.text.join("\n"))?.reset).toBe(s.reset);
    });
  }

  test("today's screen watch puts it up as an in-session dialog card, and the card is that menu", async () => {
    const text = screens[0].text.join("\n");
    const store = new Map(), sent = [];
    const io = { hc: async (a) => (a[0] === "read" ? { code: 0, stdout: text } : (sent.push(a), { code: 0, stdout: "{}" })), cards: (x) => store.get(x) ?? [], save: (x, l) => store.set(x, l) };
    const w = new ScreenWatch(io);
    // a reviewer whose turn ended: live, idle, turn 1
    const k = { address: "t9", state: "live", agent: "codex", status: { state: "idle" }, turn: 1, created_ms: 1 };
    await w.tick("t9", k, 100000);
    await w.tick("t9", k, 102500);
    const card = store.get("t9")?.[0];
    expect(card).toMatchObject({ dialog: true, state: "open", cli: "Codex" });
    expect(card.choices.map((c) => c.label)).toEqual(["Switch to gpt-6-luna · Uses fewer credits for upcoming turns", "Keep current model",
      "Keep current model (never show again) · Hide future rate limit reminders about switching models"]);
    expect(agentMenuOf(card)).toEqual(RATE);
    // nothing but reads: no key, no send, no kill
    expect(sent.filter((a) => a[0] !== "get")).toEqual([]);
    // answered in the terminal: the next reads show its prompt again, and the card closes
    const after = "• Keeping the current model.\n\n› \n\n  gpt-6.2-sol high · 80% context left";
    io.hc = async (a) => (a[0] === "read" ? { code: 0, stdout: after } : { code: 0, stdout: "{}" });
    await w.tick("t9", k, 105000);
    expect(store.get("t9")[0].state).toBe("closed");
    // a trust or other dialog card is no menu
    expect(agentMenuOf({ all: "Trust this folder?\n\n  1. Trust and continue\n  2. Quit" })).toBeNull();
    expect(agentMenuOf(null)).toBeNull();
  });

  // review round 1: at turn 0 with no status yet the watch makes a start-screen card (dialog: false, its whole screen,
  // the cursor's mark dropped); it is the menu all the same. And Codex's live footer ("enter select · esc back").
  test("every way the watch cards it is the menu: after a turn, at turn 0 with no status, the live footer", async () => {
    const shown = screens.filter((s) => s.menu === "rate-limit" && !/inside a box/.test(s.why)).map((s) => s.text.join("\n"));
    expect(shown.length).toBeGreaterThan(2);
    const ks = [{ status: { state: "idle" }, turn: 1 }, { status: null, turn: 0 }];
    for (const text of shown) for (const o of ks) {
      const store = new Map(), sent = [];
      const io = { hc: async (a) => (a[0] === "read" ? { code: 0, stdout: text } : (sent.push(a), { code: 0, stdout: "{}" })), cards: (x) => store.get(x) ?? [], save: (x, l) => store.set(x, l) };
      const w = new ScreenWatch(io), k = { address: "t9", state: "live", agent: "codex", created_ms: 1, ...o };
      await w.tick("t9", k, 100000);
      await w.tick("t9", k, 102500);
      const card = store.get("t9")?.[0];
      expect(card?.state).toBe("open");
      expect(agentMenuOf(card)).toEqual(RATE);
      expect(sent.filter((a) => a[0] !== "get")).toEqual([]);
    }
    // a start card's whole screen with no picker found in it is no menu (the quote): only a live picker stands for the cursor
    const quoted = screens.find((s) => s.menu === null && /whole menu/.test(s.why)).text.join("\n");
    expect(agentMenuOf({ dialog: false, all: quoted, choices: [] })).toBeNull();
  });

  test("its words: who waits, on what; unsure the plain words; never a usage figure", () => {
    expect(MENU.titleFor({ role: "worker", task: "Fix login" }, RATE)).toBe("Fix login waits on Codex's rate-limit menu");
    expect(MENU.titleFor({ role: "reviewer", task: "Fix login" }, RATE)).toBe("A reviewer of Fix login waits on Codex's rate-limit menu");
    expect(MENU.titleFor(null, RATE)).toBe("Codex waits on its rate-limit menu");
    expect(MENU.rowFor({ role: "reviewer", task: "Fix login" }, RATE)).toBe("A reviewer waits on Codex's rate-limit menu");
    expect(MENU.rowFor({ role: "worker", task: "Fix login" }, RATE)).toBe("Codex waits on its rate-limit menu");
    expect(MENU.where("sd-1-review")).toBe("It waits in the terminal sd-1-review.");
    expect(MENU.where(null)).toBe("");
    for (const w of [MENU.says(RATE), MENU.yours, MENU.titleFor(null, RATE)]) expect(w).not.toMatch(/\d+\s*%/);
  });
});

// layer 6b: Claude Code's usage-limit menu is its own menu, the person's, and its card says when the limit resets
test("Claude Code's usage-limit menu: who, and when its limit resets", () => {
  const shot = screens.find((s) => s.menu === "usage-limit");
  const menu = agentMenuOf(shot.text.join("\n"));
  expect(menu).toEqual({ id: "usage-limit", cli: "Claude Code", what: "its usage-limit menu", reset: "4pm (Europe/Ljubljana)" });
  expect(MENU.name(menu)).toBe("Claude Code's usage-limit menu");
  expect(MENU.says(menu)).toBe("Claude Code stopped at its usage limit, which resets 4pm (Europe/Ljubljana), and asks what to do.");
  // as a dialog card (the dialog alone, its footer left out) it is the same menu
  expect(agentMenuOf({ dialog: true, all: shot.text.slice(2, -1).join("\n") })).toEqual(menu);
});

// Claude Code's Auto mode opt-in (dmalis/shepherdr#925, from the end-to-end run on a new space's Assistant): a screen
// only the person answers, read as the trust and rate-limit screens are, from the same fixture the twin reads.
const AUTO = { id: "auto-mode", cli: "Claude Code", what: "its Auto mode screen" };
const autoScreens = screens.filter((s) => s.menu === "auto-mode");

describe("Claude Code's Auto mode screen, read off its screen", () => {
  // review round 3: a screen the fixture says is N columns wide has no line wider, so the watch, the card and the guard
  // are exercised on the wrapping a terminal that wide really draws; at 20 columns, the narrowest Shepherdr fits one
  test("a fixture screen of N columns has no line wider than N, the narrowest 20, the real one with no key line", () => {
    const widths = autoScreens.map((s) => Number(/(\d+) columns/.exec(s.why)?.[1] ?? 0));
    expect(Math.min(...widths.filter(Boolean))).toBe(20);
    for (const s of autoScreens) for (const w of [Number(/(\d+) columns/.exec(s.why)?.[1] ?? 0)].filter(Boolean)) {
      for (const line of s.text) expect([...line].length, `${s.why}: ${line}`).toBeLessThanOrEqual(w);
    }
    expect(autoScreens[0].text.join("\n")).not.toMatch(/Enter to confirm|to choose|Esc/);
  });

  test("the fixture has the real screen, its variants and the words about it", () => {
    expect(autoScreens.length).toBeGreaterThan(3);
    expect(screens.filter((s) => s.menu === null && /Auto mode|auto mode/.test(s.text.join("\n"))).length).toBeGreaterThan(1);
  });

  // an Assistant's terminal (it reported a status, took no turn yet or one) and a worker's (the same, or none yet at
  // turn 0): every way the watch cards it is that screen, and nothing but reads goes to the terminal
  test("every way the watch cards it is the Auto mode screen, on an Assistant's and a worker's terminal", async () => {
    const ks = [{ status: null, turn: 0 }, { status: { state: "idle" }, turn: 0 }, { status: { state: "idle" }, turn: 1 }];
    for (const s of autoScreens.filter((x) => !/inside a box/.test(x.why))) for (const o of ks) {
      const store = new Map(), sent = [];
      const io = { hc: async (a) => (a[0] === "read" ? { code: 0, stdout: s.text.join("\n") } : (sent.push(a), { code: 0, stdout: "{}" })), cards: (x) => store.get(x) ?? [], save: (x, l) => store.set(x, l) };
      const w = new ScreenWatch(io), k = { address: "t3", state: "live", agent: "claude", created_ms: 1, ...o };
      await w.tick("t3", k, 100000);
      await w.tick("t3", k, 102500);
      const card = store.get("t3")?.[0];
      expect(card?.state, `${s.why} / ${JSON.stringify(o)}`).toBe("open");
      expect(card.cli).toBe("Claude Code");
      expect(agentMenuOf(card), `${s.why} / ${JSON.stringify(o)}`).toEqual(AUTO);
      expect(sent.filter((a) => a[0] !== "get")).toEqual([]);
    }
  });

  // layer 6c's review: the send was refused in a pane 5 rows tall, but the card read only the visible rows and missed it
  test("a pane so short its first choice scrolled off still gets its Needs you card, read with history", async () => {
    const whole = autoScreens.find((s) => /at 20 columns: only its choices left/.test(s.why)).text;
    const visible = whole.slice(-4).join("\n"), reads = [];
    expect(agentMenuOf(visible)).toBeNull();
    for (const o of [{ status: null, turn: 0 }, { status: { state: "idle" }, turn: 1 }]) {
      const store = new Map(), sent = [];
      const io = { hc: async (a) => (a[0] === "read" ? (reads.push(a), { code: 0, stdout: a.includes("--lines") ? whole.join("\n") : visible }) : (sent.push(a), { code: 0, stdout: "{}" })), cards: (x) => store.get(x) ?? [], save: (x, l) => store.set(x, l) };
      const w = new ScreenWatch(io), k = { address: "t3", state: "live", agent: "claude", created_ms: 1, cols: 20, ...o };
      await w.tick("t3", k, 100000);
      await w.tick("t3", k, 102500);
      const card = store.get("t3")?.[0];
      expect(card?.state, JSON.stringify(o)).toBe("open");
      expect(agentMenuOf(card), JSON.stringify(o)).toEqual(AUTO);
      expect(sent.filter((a) => a[0] !== "get")).toEqual([]);
    }
    expect(reads.some((a) => a.includes("--lines"))).toBe(true);
    // a short pane with no menu in its history either: no card, as before
    const store = new Map();
    const io = { hc: async (a) => (a[0] === "read" ? { code: 0, stdout: "  ❯ \n" } : { code: 0, stdout: "{}" }), cards: (x) => store.get(x) ?? [], save: (x, l) => store.set(x, l) };
    const w = new ScreenWatch(io), k = { address: "t3", state: "live", agent: "claude", created_ms: 1, status: { state: "idle" }, turn: 1 };
    await w.tick("t3", k, 100000);
    await w.tick("t3", k, 102500);
    expect(store.get("t3") ?? []).toEqual([]);
  });

  test("answered in the terminal: its prompt back, the card closes and the screen is no menu", async () => {
    const text = autoScreens[0].text.join("\n"), store = new Map();
    const io = { hc: async (a) => (a[0] === "read" ? { code: 0, stdout: text } : { code: 0, stdout: "{}" }), cards: (x) => store.get(x) ?? [], save: (x, l) => store.set(x, l) };
    const w = new ScreenWatch(io), k = { address: "t3", state: "live", agent: "claude", status: { state: "idle" }, turn: 0, created_ms: 1 };
    await w.tick("t3", k, 100000);
    await w.tick("t3", k, 102500);
    expect(store.get("t3")[0].state).toBe("open");
    io.hc = async (a) => (a[0] === "read" ? { code: 0, stdout: screens.find((s) => /input prompt back under it/.test(s.why)).text.join("\n") } : { code: 0, stdout: "{}" });
    await w.tick("t3", k, 105000);
    expect(store.get("t3")[0].state).toBe("closed");
  });

  test("a start card's whole screen with no picker found in it is no Auto mode screen (the quote)", () => {
    const quoted = screens.find((s) => s.menu === null && /words about the Auto mode screen/.test(s.why)).text.join("\n");
    expect(agentMenuOf({ dialog: false, all: quoted, choices: [] })).toBeNull();
    expect(agentMenuOf({ dialog: true, all: "Teach auto mode about your environment?\n\n  1. Yes\n  2. No, don't ask again" })).toBeNull();
  });

  // review round 3: only this screen's own wording counts, never a generic "Yes, … / No, …" pair: an ordinary draft in the
  // composer raises no card and holds no message, wide or at 20 columns
  test("a draft of Yes, set … and No, keep … in the composer is no Auto mode screen, no card, nothing held", async () => {
    const drafts = screens.filter((s) => s.menu === null && /ordinary draft|same draft/.test(s.why));
    // and #925's last review: a reply above it that quotes the screen's own words, wide and at 20 columns
    expect(drafts.length).toBe(4);
    for (const s of drafts) {
      const text = s.text.join("\n");
      expect(agentMenuOf(text), s.why).toBeNull();
      expect(agentMenuOf({ dialog: false, all: text, choices: [] }), s.why).toBeNull();
      expect(agentMenuOf({ dialog: true, all: text }), s.why).toBeNull();
      for (const o of [{ status: null, turn: 0 }, { status: { state: "idle" }, turn: 1 }]) {
        const store = new Map(), sent = [];
        const io = { hc: async (a) => (a[0] === "read" ? { code: 0, stdout: text } : (sent.push(a), { code: 0, stdout: "{}" })), cards: (x) => store.get(x) ?? [], save: (x, l) => store.set(x, l) };
        const w = new ScreenWatch(io), k = { address: "t3", state: "live", agent: "claude", created_ms: 1, ...o };
        await w.tick("t3", k, 100000);
        await w.tick("t3", k, 102500);
        // no menu card, and none of any kind once the agent has reported a status (a start screen before its first turn
        // is read as the generic picker it looks like, as it was before the Auto mode screen: not this menu's concern)
        const open = (store.get("t3") ?? []).filter((c) => c.state === "open");
        expect(open.filter((c) => agentMenuOf(c)), `${s.why} / ${JSON.stringify(o)}`).toEqual([]);
        if (o.status) expect(open, `${s.why} / ${JSON.stringify(o)}`).toEqual([]);
        expect(sent.filter((a) => a[0] !== "get")).toEqual([]);
      }
    }
  });

  test("its words: who waits, on what, where; never an answer in them", () => {
    expect(MENU.titleFor({ role: "worker", task: "Fix login" }, AUTO)).toBe("Fix login waits on Claude Code's Auto mode screen");
    expect(MENU.titleFor(null, AUTO)).toBe("Claude Code waits on its Auto mode screen");
    expect(MENU.rowFor({ role: "reviewer", task: "Fix login" }, AUTO)).toBe("A reviewer waits on Claude Code's Auto mode screen");
    expect(MENU.says(AUTO)).toBe("Claude Code asks whether to make Auto mode its default permission mode.");
    expect(MENU.where("shop-1", "~/dev/shop")).toBe("It waits in the terminal shop-1, in ~/dev/shop.");
    expect(MENU.where(null, "~/dev/shop")).toBe("It waits in ~/dev/shop.");
    expect(MENU.where("shop-1", null)).toBe("It waits in the terminal shop-1.");
    expect(MENU.where(null, null)).toBe("");
  });
});
