// dmalis/shepherdr#563: the cut Serve from carries on (service/host-cut.ts)
import { expect, test } from "bun:test";
import { cutOf, latestCut } from "./host-cut.ts";

test("a record's cut: its unproven, none, or a record from before's own time", () => {
  expect(cutOf({ id: "a", at: 5, unproven: 3 })).toBe(3);
  expect(cutOf({ id: "a", at: 5, unproven: null })).toBe(null);
  expect(cutOf({ id: "a", at: 5 })).toBe(5);
  expect(cutOf(null)).toBe(null);
  expect(cutOf({ id: "a", at: 5, unproven: "3" })).toBe(null);
});

test("the latest of every record read: one machine's older record can't drop another's gap", () => {
  // the machine running the move has no gap; the one the list is copied from has one
  expect(latestCut([{ id: "h", at: 9, unproven: null }, { id: "h", at: 8, unproven: 4 }])).toBe(4);
  expect(latestCut([{ id: "h", at: 9, unproven: 2 }, { id: "h", at: 7 }, undefined])).toBe(7);
  expect(latestCut([{ id: "h", at: 9, unproven: null }, null])).toBe(null);
});
