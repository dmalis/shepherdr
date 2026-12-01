// dmalis/shepherdr#598 (messages are never cut silently): the words the Assistant or the person give a task reach its
// card whole; a display that must be shorter ends "(cut; all of it: shepherdr-task show <task>)"; an answer longer than
// a question card takes is refused before it goes. Made-up data.
import { expect, test } from "bun:test";
import { CARD_MAX, shown } from "./whole-words.ts";
import { handUpOf } from "./wait-record.ts";
import { answerTooLong, ANSWER_MAX } from "./answer-size.ts";
import { taskFacts } from "./applies.ts";
import { typedAskOf } from "./typed-ask.ts";

const LONG = Array.from({ length: 250 }, (_, i) => `w${String(i).padStart(4, "0")}`).join(" ") + ".";
const MARK = " (cut; all of it: shepherdr-task show SHOP-3)";

test("a display that must be shorter says so and where all of it is", () => {
  expect(shown("short", 200, "SHOP-3")).toBe("short");
  const cut = shown(LONG, 200, "SHOP-3");
  expect(cut.endsWith(MARK)).toBe(true);
  expect(cut.length).toBeLessThanOrEqual(200);
  expect(LONG.startsWith(cut.slice(0, -MARK.length))).toBe(true);
  expect(shown("x".repeat(300), 200).endsWith(" (cut; all of it: shepherdr-task show)")).toBe(true);
});

test("a hand-up's card keeps its question and its why whole", () => {
  expect(LONG.length).toBe(1500);
  expect(handUpOf({ at: 5, what: `Choose ${LONG}`, lead: "w1", why: LONG }, "SHOP-3")).toEqual({ at: 5, what: `Choose ${LONG}`, lead: "w1", why: LONG });
  // past what any command writes (it refuses first), the card still says where the rest is
  expect(handUpOf({ at: 5, what: "Pick", lead: "w1", why: "y".repeat(CARD_MAX + 1) }, "SHOP-3")!.why!.endsWith(MARK)).toBe(true);
});

test("a choice reaches its card whole, also one of emoji (a tap sends it as the answer)", () => {
  // 31 characters by shepherdr-task's count (it allows 40), 42 UTF-16 units: a slice to 40 cut it to 20 emoji
  const keep = `${"🧹".repeat(21)} keep logs`;
  expect(handUpOf({ at: 5, what: "Pick", lead: "w1", choices: [keep, "Drop them"] })!.choices).toEqual([keep, "Drop them"]);
  expect(typedAskOf({ id: "a1", at: 5, q: `Which? ${"🧹".repeat(150)}`, choices: [`${"🧹".repeat(40)}`] }, true)).toMatchObject({ q: `Which? ${"🧹".repeat(150)}`, choices: ["🧹".repeat(40)] });
});

test("an On hold card keeps its Assistant's words whole, lines and all; its row lines say where the rest is", () => {
  const why = `Hold for the person\n${LONG}`;
  const facts = taskFacts({ state: "ready", head: "abc", on_hold: { why, head: "abc" } }, "SHOP-3");
  expect(facts.onHoldWhy).toBe(why);
  for (const line of [facts.onHold!, facts.mergeWait!]) {
    expect(line.startsWith("On hold: Hold for the person w0000")).toBe(true);
    expect(line.endsWith(MARK)).toBe(true);
    expect(line.length).toBeLessThanOrEqual(200);
  }
});

test("an answer longer than a question card takes is refused before it goes, never cut", () => {
  expect(answerTooLong({ note: LONG, other: "fine", answers: ["Yes", { other: LONG }] })).toBeNull();
  for (const b of [{ note: "z".repeat(ANSWER_MAX + 1) }, { other: "z".repeat(ANSWER_MAX + 1) }, { answers: ["ok", { other: "z".repeat(ANSWER_MAX + 1) }] }, { answers: ["z".repeat(ANSWER_MAX + 1)] }])
    expect(answerTooLong(b)).toBe("An answer here takes at most 4,000 characters, and yours has 4,001. Shorten it, or answer in the chat. Nothing was sent.");
});
