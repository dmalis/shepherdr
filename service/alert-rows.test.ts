// Layer 7 (docs/specs/layers/7-alerts-then-the-outbox.md, part 1): each machine's alerts as durable Needs rows
// (shepherdr_task/need_rows.py) come with its task lists and show beside today's shepherdr.alert labels: two pending
// at once, one with no terminal, both shown and each told once; a row whose terminal ended is still listed (shown as
// ended); what the bound set aside is one line with its count and cause; a restart notice kept as a row restarts.
import { expect, test } from "bun:test";
import { agentAlerts, alertsOf, pushChanges } from "./push.ts";
import { rowTerminals, type MachineRows } from "./alert-rows.ts";
import { changedLists, needsOf, NEEDS_FILE } from "../core/tasklists.js";
import { restartAll } from "./actions.ts";

const snap = {
  places: [{ id: "sp1", name: "shop", chat: "sp1" }], tasks: [{ id: "SHOP-1", name: "Fix login", place: "sp1" }], needs: [], last: {}, read: {}, settings: [],
  machines: [{ id: "h", machine: "box1", name: "Build Box", here: true }, { id: "v", machine: "vmb", name: "Test VM" }],
};
const worker = { address: "t1", name: "worker", state: "live", labels: { "shepherdr.task": "shop#1", "shepherdr.role": "worker" } };
const sched = { address: "shepherdr-automations", name: "shepherdr-automations", state: "live", labels: {} };
const label = { ...worker, address: "t2", labels: { ...worker.labels, "shepherdr.alert": JSON.stringify({ id: "old1", at: 4, title: "From the label", body: "as before" }) } };
const rows: MachineRows[] = [{ machine: null, needs: [
  { id: "n1", source: "alert", why: "Deploy is down", body: "Checks fail on main", at: 5, terminal: "t1", role: "worker", task: "SHOP-1" },
  { id: "n2", source: "machine", why: "Disk almost full", body: "91% used on /", at: 6, about: true, ops: true, task: "build box" },
  { id: "n3", source: "alert", why: "Cleared already", at: 3, terminal: "t1", outcome: { how: "cleared", at: 7 } },
] }];
const terms = (list: any[], r = rows) => { const m = new Map(list.map((k) => [k.address, k])); return [...list, ...rowTerminals(m, r)]; };
const shown = (list: any[], r = rows) => agentAlerts(terms(list, r), snap, (a) => (a === "t1" || a === "t2" ? "SHOP-1/worker" : null), "/nonexistent");

test("two rows pending at once, one with no terminal, show beside the old label; a cleared one doesn't", () => {
  const out = shown([worker, sched, label]);
  expect(out.map((a) => a.id).sort()).toEqual(["n1", "n2", "old1"]);
  const deploy = out.find((a) => a.id === "n1")!;
  expect(deploy).toMatchObject({ what: "Deploy is down", body: "Checks fail on main", task: "SHOP-1", notify: true });
  expect(deploy.ended).toBeUndefined();
  // an agent's row stands too, until its clear (layer 7 part 2: the bell keeps it open past its 7 days)
  expect(deploy.stands).toBe(true);
  // the machine's own: from its machine as Settings names it, a warning that stands until its source clears it
  expect(out.find((a) => a.id === "n2")).toMatchObject({ title: "Build Box · Disk almost full", ops: true, stands: true });
});

test("a row whose terminal ended is still listed, shown as ended (a display rule: no row leaves but by its clear)", () => {
  const out = shown([sched]);
  expect(out.find((a) => a.id === "n1")).toMatchObject({ ended: true, task: "SHOP-1" });
});

test("another machine's rows are named by their machine, so two machines' ids never meet", () => {
  const theirs: MachineRows[] = [{ machine: "vmb", needs: [{ id: "n1", source: "machine", why: "Updates waiting", body: "3 packages", ops: true, at: 9 }] }];
  const out = shown([], [...rows, ...theirs]);
  expect(out.map((a) => a.id).sort()).toEqual(["n1", "n2", "vmb/n1"]);
  expect(out.find((a) => a.id === "vmb/n1")).toMatchObject({ title: "Test VM · Updates waiting", machine: "vmb" });
});

test("each is told once: two rows, two alerts; the same rows read again, none", () => {
  const one = alertsOf({ ...snap, alerts: shown([worker, sched]) });
  expect([...one.keys()].filter((k) => k.startsWith("alert:")).sort()).toEqual(["alert:n1", "alert:n2"]);
  const first = pushChanges(new Map(), one, 0).map((p) => p.key);
  expect(first).toContain("alert:n1");
  const again = alertsOf({ ...snap, alerts: shown([worker, sched]) });
  expect(pushChanges(one, again, 0)).toEqual([]);
});

test("what the bound set aside is one line, with its count and cause", () => {
  const out = shown([sched], [{ machine: null, needs: [], overflow: { count: 3, since: 2, why: "More than 100 alerts were open here: the oldest were set aside." } }]);
  expect(out).toHaveLength(1);
  expect(out[0]).toMatchObject({ what: "3 older alerts set aside", body: "More than 100 alerts were open here: the oldest were set aside.", ops: true });
});

test("the rows come with a machine's task lists, whole, and \"=\" keeps them", () => {
  const d = { v: 1, needs: [{ id: "n1", source: "alert", why: "Deploy is down" }], overflow: { count: 1 } };
  const read = `shop.json\t1:1\n${JSON.stringify({ folder: "/w/shop", tasks: [] })}\n@@shepherdr-task-list@@\n${NEEDS_FILE}\t2:2\n${JSON.stringify(d)}\n@@shepherdr-task-list@@\n`;
  const got = changedLists(read, new Map());
  expect(got.lists.map((l: any) => l.slug)).toEqual(["shop"]);
  expect(needsOf(got.files)).toEqual({ needs: d.needs, overflow: { count: 1 } });
  const same = changedLists(`${NEEDS_FILE}\t2:2\n=\n@@shepherdr-task-list@@\n`, got.files);
  expect(needsOf(same.files).needs).toEqual(d.needs);
  expect(needsOf(new Map()).needs).toEqual([]);
});

test("a restart notice kept as a row restarts its Assistants, as its label did", async () => {
  const stopped = { address: "vmb/a1", state: "live", foreground: { name: "bash", argv: ["bash"] }, labels: {} };
  const hub: any = { terminals: new Map<string, any>([["vmb/a1", stopped], ["vmb/shepherdr-automations", { ...sched, address: "vmb/shepherdr-automations" }]]) };
  const revived: string[] = [];
  const r: MachineRows[] = [{ machine: "vmb", needs: [{ id: "cut1", source: "machine", why: "Not back after the restart", body: "x", restart: ["a1"], about: true, at: 1 }] }];
  const { readRowsFrom } = await import("./alert-rows.ts");
  readRowsFrom(() => r);
  try {
    const compat: any = { agents: { revive: async (a: string) => { revived.push(a); return a; } }, reader: () => null };
    await restartAll(hub, "vmb/cut1", compat).catch((e) => { throw e; });
  } finally { readRowsFrom(() => []); }
  expect(revived).toEqual(["vmb/a1"]);
});
