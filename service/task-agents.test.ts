import { describe, expect, test } from "bun:test";
import { helperOfTask, runsCommand } from "./model";

// #1022: a worker that died mid-turn leaves its plain shell, and hc keeps "working" on it: the web app's Tasks
// list counted it as the task's agent, the task Working for good. A shell that runs its agent (fish -ic, #780) stays.
describe("a task's agents leave out a dead agent's shell (as herdr-task's runs_command)", () => {
  test("a plain shell runs no command", () => {
    expect(runsCommand(["/bin/bash", "-i"])).toBe(false);
    expect(runsCommand(["zsh"])).toBe(false);
    expect(runsCommand(["-bash", "-l"])).toBe(false);
  });
  test("a shell running the agent's launch command does", () => {
    expect(runsCommand(["/bin/bash", "-ic", "\"$@\"; exec \"$0\" -i", "/bin/bash", "codex"])).toBe(true);
    expect(runsCommand(["fish", "-ic", "claude go; exec fish -i"])).toBe(true);
    expect(runsCommand(["fish", "--command=claude"])).toBe(true);
  });
  test("its argv unknown: its status decides, as before", () => {
    expect(runsCommand(undefined)).toBe(true);
  });
});

// dmalis/shepherdr#560: a reviewer held before it starts (its task's trust_ask) stays on the card after its worker
// was replaced; any other helper of the old worker stays off it, as before (SHEP-54)
describe("a task's helpers", () => {
  const mine = new Set<string | undefined>(["t9"]);
  test("a child of one of its agents", () => {
    expect(helperOfTask({ address: "t5", parent: "t9" }, mine)).toBe(true);
    expect(helperOfTask({ address: "m/t5", parent: "m/t9" }, mine)).toBe(true);
  });
  test("the old worker's reviewer its startup wait names, and only that one", () => {
    expect(helperOfTask({ address: "t5", parent: "t1" }, mine, "t5")).toBe(true);
    expect(helperOfTask({ address: "t6", parent: "t1" }, mine, "t5")).toBe(false);
    expect(helperOfTask({ address: "t6", parent: "t1" }, mine, null)).toBe(false);
  });
});
