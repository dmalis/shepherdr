// dmalis/shepherdr#657, vision promise 6: a hand-up's choice straight to its task's wait while no Shepherdr runs in its
// space (the card: web/plugins/alerts/hand-up.tsx). It is herdr-task answer, as Shepherdr gives it: one per wait, kept
// for its worker, on the task's own machine. Fake spawn, made-up tasks.
import { expect, spyOn, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { act } from "./actions.ts";
import { Compat } from "./compat.ts";

function world() {
  const c = new Compat() as any;
  c.taskOf = (id: string) => (id === "SHOP-1" ? { ref: "SHOP-1", folder: "/srv/shop", machine: null } : id === "vm-a:SHOP-1" ? { ref: "SHOP-1", folder: "/srv/shop", machine: "vm-a" } : null);
  return { c, hub: { terminals: new Map() } as any };
}

async function spawned(run: () => Promise<unknown>, answer = { code: 0, stdout: '{"ok":true}', stderr: "" }) {
  const ran: string[][] = [];
  const spy = spyOn(Bun, "spawn").mockImplementation(((argv: string[]) => {
    ran.push(argv);
    return { stdout: new Blob([answer.stdout]).stream(), stderr: new Blob([answer.stderr]).stream(), exited: Promise.resolve(answer.code) } as any;
  }) as any);
  try { return { out: await run(), ran }; } finally { spy.mockRestore(); }
}

test("the answer goes to that wait on the task's own machine, its words after the flags", async () => {
  const w = world();
  const here = await spawned(() => act(w.hub, { type: "task-answer", chat: "SHOP-1/worker", wait: "a1b2c3d4e5f60718", text: "Ship it" }, w.c));
  expect(here.out).toEqual({ ok: true });
  expect(here.ran).toEqual([["herdr-task", "answer", "SHOP-1", "--wait", "a1b2c3d4e5f60718", "Ship it", "--folder", "/srv/shop", "--json"]]);
  // another machine's: herdr-task answers there only on a card's own decision (#617), so nothing is run, said plainly
  const there = await spawned(() => act(w.hub, { type: "task-answer", chat: "vm-a:SHOP-1/worker", wait: "a1b2c3d4e5f60718", text: "Ship it" }, w.c));
  expect(there.ran).toEqual([]);
  expect(there.out).toEqual({ ok: false, error: "This task runs on vm-a: reply in the task to give it your answer." });
});

test("a second answer to the same wait comes back as herdr-task's refusal; nothing else is run", async () => {
  const w = world();
  const again = await spawned(() => act(w.hub, { type: "task-answer", chat: "SHOP-1/worker", wait: "a1b2c3d4e5f60718", text: "Ship it" }, w.c),
    { code: 1, stdout: '{"error":"That wait on SHOP-1 is answered already: nothing sent again."}', stderr: "" });
  expect(again.out).toEqual({ ok: false, error: "That wait on SHOP-1 is answered already: nothing sent again." });
  expect(again.ran.length).toBe(1);
});

test("what isn't an answer this card gives never reaches herdr-task", async () => {
  const w = world();
  for (const b of [{ wait: "--all", text: "Ship it" }, { wait: "a1b2c3d4", text: "--force" }, { wait: "a1b2c3d4", text: "  " }, { wait: "not hex!", text: "Ship it" }]) {
    const r = await spawned(() => act(w.hub, { type: "task-answer", chat: "SHOP-1/worker", ...b }, w.c).catch((e) => (e as Error).message));
    expect(r.ran).toEqual([]);
    expect(String(r.out)).toContain("Not an answer this card gives.");
  }
});

test("pins: herdr-task's answer takes --wait and the words; a remote task is read again at once", () => {
  const cli = readFileSync(join(import.meta.dir, "../mods/tasks/bin/herdr_task/cli.py"), "utf8");
  expect(cli).toContain('c = cmd("answer", cmd_answer,');
  expect(cli).toContain('c.add_argument("--wait", required=True');
  expect(cli).toContain('if verb in ("ask", "answer") and lead and (verb == "ask" or not card or in_agent_terminal()):');
  const asks0 = readFileSync(join(import.meta.dir, "../mods/tasks/bin/herdr_task/asks.py"), "utf8");
  // the person's own process answers (only a task's own agents are refused)
  expect(asks0).toContain('if me.get("herdr.role") != "coordinator" and (me.get("herdr.task") or me.get("herdr.role") in ("reviewer", "helper")):');
  const asks = readFileSync(join(import.meta.dir, "../mods/tasks/bin/herdr_task/asks.py"), "utf8");
  expect(asks).toContain("is answered already: nothing sent again.");
  const main = readFileSync(join(import.meta.dir, "main.ts"), "utf8");
  expect(main.match(/const TASK_ACTS = new Set\(\[([^\]]+)\]\)/)?.[1]).toContain('"task-answer"');
});
