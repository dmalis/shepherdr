import { expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { NEEDS_YOU, FINISHED, toastTitle, assistantWho, taskWho, needReason } from "./toasts.js";
import { REASONS } from "./needs.js";

const root = join(import.meta.dir, "..");
const read = (p) => readFileSync(join(root, p), "utf8");

test("titles say who and what, as the window's", () => {
  expect(toastTitle("HERD-4", NEEDS_YOU)).toBe("HERD-4 · Needs you");
  expect(toastTitle(assistantWho("tt-repo"), FINISHED)).toBe("#tt-repo · Ready for review");
  // 3.2 never says Assistant: a space is "#name", the home space (or none) is Shepherdr itself
  expect(assistantWho(null)).toBe("Shepherdr");
  expect(assistantWho("Home")).toBe("Shepherdr");
  expect(assistantWho("~")).toBe("Shepherdr");
  // this computer's task by its ref alone; another machine's with that machine's name
  expect(taskWho("SHEP-17", null)).toBe("SHEP-17");
  expect(toastTitle(taskWho("SHEP-17", "MacBook"), NEEDS_YOU)).toBe("SHEP-17 on MacBook · Needs you");
});

test("why it needs you", () => {
  expect(needReason({ question: { kind: "Plan", title: "x" } })).toBe(REASONS.plan);
  expect(needReason({ question: { kind: "Question", title: "Rerun CI?" } })).toBe("Rerun CI?");
  expect(needReason({ secret: { name: "API_KEY" } })).toBe("Asks for API_KEY");
  expect(needReason({})).toBe(REASONS.question);
});

test("the service's alerts read their words here", () => {
  expect(read("service/push.ts")).toContain("../core/toasts.js");
});
