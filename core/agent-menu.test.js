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
