import { describe, expect, test } from "bun:test";
import { agentGone, helperOfTask, onMachine, runsCommand } from "./model";
import * as T from "../core/tasks.js";
const { place } = T as any;

// #1022: a worker that died mid-turn leaves its plain shell, and hc keeps "working" on it: the web app's Tasks
// list counted it as the task's agent, the task Working for good. A shell that runs its agent (fish -ic, #780) stays.
describe("a task's agents leave out a dead agent's shell (as shepherdr-task's runs_command)", () => {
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
  // the web row of a worker its launch shell holds on a startup prompt shows that wait, as shepherdr-task list does
  test("a worker its shell holds before it starts keeps its saved wait on its row", () => {
    const launch = ["/usr/bin/zsh", "-ic", '"$@"; printf "\\n%s\\n" "[the agent exited]"; exec "$0" -i', "/usr/bin/zsh", "claude"];
    const held = { address: "t1", foreground: { name: "zsh", argv: launch } };
    expect(agentGone(held, null, "t1")).toBe(false);
    // as before: without that wait, or back at a plain shell after it exited, or a plain shell keeping "working"
    expect(agentGone(held, null, null)).toBe(true);
    expect(agentGone({ address: "t1", foreground: { name: "zsh", argv: ["zsh", "-i"] } }, null, "t1")).toBe(true);
    expect(agentGone({ address: "t1", foreground: { name: "zsh", argv: ["zsh", "-i"] } }, "working", null)).toBe(true);
    expect(agentGone({ address: "t1", foreground: { name: "claude", argv: ["claude"] } }, null, null)).toBe(false);
    const task = { id: 1, state: "running", trust_ask: "t1", waits: "Agent hasn't started: [oh-my-zsh] Would you like to update? [Y/n]" };
    const live = [{ address: "t1", status: null, role: "worker", turn: 0, since: 0 }];
    const p = place({ machine: null }, task, { live, helpers: [] });
    expect([p.section, p.needs, p.why]).toEqual(["needs", "asks", task.waits]);
    // its row without it (what the model gave before): no agent, "Agent stopped"
    expect(place({ machine: null }, task, { live: [], helpers: [] }).why).not.toBe(task.waits);
  });
  // the whole path: the stored task and hc's terminals through the model's own row
  test("the model's row shows the wait for a worker its shell holds, and a linked machine's reviewer", async () => {
    const { Model } = await import("./model.ts");
    const why = "Agent hasn't started: [oh-my-zsh] Would you like to update? [Y/n]";
    const rowsOf = (machine: string | null, stored: any[], terminals: any[]) => {
      const m = new Model({ terminals: new Map(terminals.map((k) => [k.address, k])), on: () => () => {} } as any, { put: () => {} } as any) as any;
      m.lists = new Map([[machine, [{ slug: "app", name: "app", prefix: "APP", folder: "/srv/app", machine, tasks: stored }]]]);
      if (machine) m.machines = [machine];
      m.value = () => undefined;
      let rows: any[] = [];
      m.onBuild = (b: any) => { rows = b.rows; };
      try { m.build(); } catch { /* the spaces half needs more of the service; the rows are made first */ }
      if (m.settleTimer) clearTimeout(m.settleTimer);
      return rows.length ? rows : m.rows;
    };
    const old = Date.now() - 10 * 60 * 1000;
    const task = { id: 1, title: "Fix it", state: "running", mode: "worktree", started_at: old, handed_at: old, trust_ask: "t1", waits: why };
    const zsh = { name: "zsh", argv: ["/usr/bin/zsh", "-ic", '"$@"; exec "$0" -i', "/usr/bin/zsh", "claude"] };
    const worker = { address: "t1", state: "live", labels: { "shepherdr.task": "app#1", "shepherdr.role": "worker" }, foreground: zsh, created_ms: old };
    const [row] = rowsOf(null, [task], [worker]);
    expect([row.section, row.needs, row.why]).toEqual(["needs", "asks", why]);
    // review round 4: it is no agent anywhere else: no worker, so no chat whose Send would type into that prompt
    expect(row.worker).toBe(null);
    expect(row.x.idle).not.toBe("idle");
    // once it began (a status), it is its worker again, with its chat
    const [up] = rowsOf(null, [{ ...task, trust_ask: null, waits: null }], [{ ...worker, status: { state: "working" } }]);
    expect([up.section, up.worker]).toEqual(["working", "t1"]);
    // a linked machine's reviewer, its worker replaced since: its saved "t5" is "dev/t5" here
    const ask = "Its reviewer hasn't started: Allow external CLAUDE.md file imports?";
    const linked = { ...task, trust_ask: "t5", waits: ask };
    const w2 = { address: "dev/t9", state: "live", labels: { "shepherdr.task": "app#1", "shepherdr.role": "worker" }, status: { state: "working" }, foreground: { name: "claude", argv: ["claude"] } };
    const rev = { address: "dev/t5", state: "live", parent: "dev/t1", labels: { "shepherdr.task": "app#1", "shepherdr.role": "reviewer", "shepherdr.helper": "1" }, foreground: { name: "claude", argv: ["claude"] } };
    const [row2] = rowsOf("dev", [linked], [w2, rev]);
    expect([row2.section, row2.needs, row2.why]).toEqual(["needs", "asks", ask]);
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
