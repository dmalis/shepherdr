// dmalis/shepherdr#670: a card only its terminal can answer says why, in one plain line; a hook question whose wait
// ran out says that, not that Claude asks on its own screen. Pins the hook's words this reads (hooks/ask-hook.sh).
import { expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { ONLY_TERMINAL, RAN_OUT, screenWhy } from "./only-terminal.js";

const dialog = { cli: "Claude Code", dialog: true, opened: 1_000_000_000, words: "Which order for the notes?", all: "Which order for the notes?\n❯ 1. By topic\n  2. By month" };

test("a dialog after a hook question ran out says how long it waited", () => {
  const ends = [
    { how: "Left to talk over on the web", at: 1, done: dialog.opened - 3_600_000 },
    { title: "Which order for the notes?", how: "No answer in the app in 24 hours, so it waits in its terminal", at: 2, done: dialog.opened - 4000 },
  ];
  expect(screenWhy(dialog, { ends })).toBe(ONLY_TERMINAL.ranOut("24 hours"));
  expect(ONLY_TERMINAL.ranOut("24 hours")).toBe("This waited 24 hours for an answer in the app, so now only its terminal can answer it.");
});

test("another prompt on the screen keeps the plain line, though a question ran out just before", () => {
  const ends = [{ title: "Which order for the notes?", how: "No answer in the app in 24 hours, so it waits in its terminal", at: 2, done: dialog.opened - 1000 }];
  const edit = { ...dialog, words: "Do you want to make this edit to notes.md?", all: "Edit file\nDo you want to make this edit to notes.md?\n❯ 1. Yes" };
  expect(screenWhy(edit, { ends })).toBe(ONLY_TERMINAL.dialog("Claude Code"));
  const run = { ...dialog, all: "Bash command\n  ls -la notes\nDo you want to proceed?" };
  expect(screenWhy(run, { ends: [{ ...ends[0], title: "Run: ls -la notes" }] })).toBe(ONLY_TERMINAL.ranOut("24 hours"));
});

test("another question that starts the same keeps the plain line", () => {
  const first = "For the rollout of the new checkout flow, which region goes first?";
  const second = { ...dialog, words: "For the rollout of the new checkout flow, who signs it off?", all: "For the rollout of the new checkout flow, who signs it off?\n❯ 1. Sam" };
  const ends = [{ title: first, how: "No answer in the app in 24 hours, so it waits in its terminal", at: 2, done: dialog.opened - 1000 }];
  expect(screenWhy(second, { ends })).toBe(ONLY_TERMINAL.dialog("Claude Code"));
  // wrapped across lines on the screen, the same question still matches
  const wrapped = { ...dialog, all: "For the rollout of the new checkout\n  flow, which region goes first?\n❯ 1. EU" };
  expect(screenWhy(wrapped, { ends })).toBe(ONLY_TERMINAL.ranOut("24 hours"));
});

test("one that ran out long before, or none, is the CLI's own dialog", () => {
  const old = [{ title: "Which order for the notes?", how: "No answer in the app in 30 minutes, so it waits in its terminal", at: 1, done: dialog.opened - 3_600_000 }];
  expect(screenWhy(dialog, { ends: old })).toBe(ONLY_TERMINAL.dialog("Claude Code"));
  expect(screenWhy(dialog)).toBe("Claude Code asks this on its own screen, which only its terminal can answer.");
});

test("a start screen, a trust screen, and an agent's menu (its card says it already)", () => {
  expect(screenWhy({ cli: "Codex", dialog: false })).toBe(ONLY_TERMINAL.start("Codex"));
  expect(screenWhy(dialog, { trust: true })).toBe(ONLY_TERMINAL.trust);
  expect(screenWhy(dialog, { menu: true })).toBeNull();
});

test("every line is one short sentence", () => {
  for (const w of [ONLY_TERMINAL.codex, ONLY_TERMINAL.trust, ONLY_TERMINAL.start("Claude Code"), ONLY_TERMINAL.dialog("Claude Code"), ONLY_TERMINAL.ranOut("30 minutes")]) {
    expect(w).not.toContain("\n");
    expect(w.length).toBeLessThanOrEqual(100);
  }
});

test("the hook's words are the ones read", () => {
  const hook = readFileSync(new URL("../hooks/ask-hook.sh", import.meta.url), "utf8");
  const line = /ranout\(\) \{ echo "(.+?)"; \}/.exec(hook)?.[1];
  expect(line).toBe("No answer in the app in $(span \"$(( $(date +%s) - began ))\"), so it waits in its terminal");
  expect(RAN_OUT.exec(line.replace(/\$\(span .+?\)\)"\)/, "24 hours"))?.[1]).toBe("24 hours");
});
