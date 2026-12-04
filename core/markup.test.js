import { expect, test } from "bun:test";
import { describe as spot } from "./markup.js";

test("the pin in words", () => {
  expect(spot({ x: 0.42, y: 0.31 })).toBe("42% from the left, 31% from the top of the page (near the top center)");
  expect(spot({ x: 0.5, y: 0.5 })).toBe("50% from the left, 50% from the top of the page (near the middle)");
  expect(spot({ x: 2, y: -1 })).toBe("100% from the left, 0% from the top of the page (near the top right)");
});
