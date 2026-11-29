import { describe, expect, test } from "bun:test";
import { helperOfTask, onMachine, runsCommand } from "./model";
import * as T from "../core/tasks.js";
const { place } = T as any;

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
  // the final check's case: a linked machine's scheduler saves "t5", this hub sees that reviewer as "dev/t5"
  test("a linked machine's saved wait names its reviewer as this hub sees it", () => {
    expect(onMachine("t5", "dev")).toBe("dev/t5");
    expect(onMachine("t5", null)).toBe("t5");
    expect(onMachine("dev/t5", "dev")).toBe("dev/t5");
    expect(onMachine(undefined, "dev")).toBe(null);
    const waits = onMachine("t5", "dev");
    expect(helperOfTask({ address: "dev/t5", parent: "dev/t1" }, new Set(["t9"]), waits)).toBe(true);
    const reviewer = { address: "dev/t5", status: null };
    const task = { id: 1, state: "running", trust_ask: waits, waits: "Its reviewer hasn't started: Allow imports?" };
    const p = place({ machine: "dev" }, task, { live: [{ address: "dev/t9", status: "working", role: "worker", turn: 1, since: 0 }], helpers: [reviewer] });
    expect([p.section, p.needs, p.why]).toEqual(["needs", "asks", "Its reviewer hasn't started: Allow imports?"]);
  });
});
