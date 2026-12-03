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

// Layer 11b (docs/specs/layers/11-guards-and-prompts.md): a command the guard held for the developer (a source prompt
// row) reaches the page as theirs: its command for Copy command, and Needs you's rule reads it as a prompt (row 1),
// in its task, or in its space when an Assistant was held; it stands until its row is cleared.
test("a held command's row is the developer's prompt, with its command, in its task or its Assistant's space", async () => {
  const { attentionOf } = await import("../web/shared/attention.ts");
  const { needsOf: needRecords } = await import("../web/shared/needs.ts");
  const assistant = { address: "t9", name: "assistant", state: "live", labels: { "shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp1" } };
  const held: MachineRows[] = [{ machine: null, needs: [
    { id: "prompt:t1:aa", source: "prompt", why: "Run `hc server restart` yourself?", body: "Recommended: …", at: 5, terminal: "t1", role: "worker", command: "hc server restart" },
    { id: "prompt:t9:bb", source: "prompt", why: "Run `shepherdr update` yourself?", body: "Recommended: …", at: 6, terminal: "t9", command: "shepherdr update" },
  ] }];
  const s: any = { ...snap, tasks: [{ id: "SHOP-1", name: "Fix login", place: "sp1", status: "work" }] };
  const out = agentAlerts(terms([worker, assistant], held), s, (a) => (a === "t1" ? "SHOP-1/worker" : a === "t9" ? "sp1" : null), "/nonexistent");
  expect(out.find((a) => a.id === "prompt:t1:aa")).toMatchObject({ prompt: true, command: "hc server restart", task: "SHOP-1", notify: true });
  expect(out.find((a) => a.id === "prompt:t9:bb")).toMatchObject({ prompt: true, command: "shepherdr update", place: "sp1", notify: true });
  const later = 10 * 60 * 60 * 1000;   // hours after: still standing, unlike an agent's 15-minute alert
  const acts = attentionOf({ ...s, alerts: out } as any, later).actions.filter((a) => a.kind === "alert");
  expect(acts.map((a) => [a.id, a.owner, a.task ?? null, a.place])).toEqual([["alert:prompt:t1:aa", "you", "SHOP-1", "sp1"], ["alert:prompt:t9:bb", "you", null, "sp1"]]);
  const records = needRecords({ ...s, alerts: out } as any, {}, later).filter((n: any) => n.id.startsWith("alert:prompt:"));
  expect(records.map((n: any) => [n.source, n.row, n.owner])).toEqual([["prompt", 1, "person"], ["prompt", 1, "person"]]);
});

// review round 1 of layer 11b: an Assistant restarted (its terminal and chat gone), a task's agent ended: the held
// command keeps its card, by the space and task its row kept
test("a held command's row stays in its space or task after its terminal is gone", async () => {
  const { attentionOf } = await import("../web/shared/attention.ts");
  const held: MachineRows[] = [
    { machine: null, needs: [{ id: "prompt:t9:bb", source: "prompt", why: "Run `shepherdr update` yourself?", body: "…", at: 6, terminal: "t9", role: "coordinator", space: "sp1", command: "shepherdr update" }] },
    { machine: "vmb", needs: [
      { id: "prompt:t3:cc", source: "prompt", why: "Run `hc server stop` yourself?", body: "…", at: 7, terminal: "t3", role: "coordinator", space: "sp2", command: "hc server stop" },
      { id: "prompt:t4:dd", source: "prompt", why: "Run `hc update` yourself?", body: "…", at: 8, terminal: "t4", task: "SHOP-2", command: "hc update" },
    ] },
  ];
  const s: any = { ...snap, tasks: [{ id: "vmb:SHOP-2", name: "Fix cart", place: "vmb/sp2", status: "work" }] };
  const out = agentAlerts(terms([], held), s, () => null, "/nonexistent");
  expect(out.map((a) => [a.id, a.place ?? null, a.task ?? null, a.prompt])).toEqual([
    ["prompt:t9:bb", "sp1", null, true], ["vmb/prompt:t3:cc", "vmb/sp2", null, true], ["vmb/prompt:t4:dd", "vmb/sp2", "vmb:SHOP-2", true]]);
  const acts = attentionOf({ ...s, alerts: out } as any, 10).actions.filter((a) => a.kind === "alert");
  expect(acts.map((a) => [a.id, a.place])).toEqual([["alert:prompt:t9:bb", "sp1"], ["alert:vmb/prompt:t3:cc", "vmb/sp2"], ["alert:vmb/prompt:t4:dd", "vmb/sp2"]]);
});

// Layer 11c: Copy command needs the command whole, its session and its folder, and whether its row cut it; the
// service no longer cuts it at 2,000 characters (a part pasted as if whole)
test("a held command reaches the page whole, with its session, folder and whether it was cut", () => {
  const long = "hc server restart " + "x".repeat(5000);
  const held: MachineRows[] = [{ machine: null, needs: [
    { id: "prompt:t1:aa", source: "prompt", why: "Run it yourself?", at: 5, terminal: "t1", command: long, session: "try-9", folder: "/w/shop" } as any,
    { id: "prompt:t1:bb", source: "prompt", why: "Run it yourself?", at: 6, terminal: "t1", command: "y".repeat(16000), session: "shepherdr", cut: true } as any,
  ] }];
  const out = agentAlerts(terms([worker], held), { ...snap, tasks: [] }, () => null, "/nonexistent");
  expect(out.find((a) => a.id === "prompt:t1:aa")).toMatchObject({ prompt: true, command: long, session: "try-9", folder: "/w/shop" });
  expect(out.find((a) => a.id === "prompt:t1:aa")?.cut).toBeUndefined();
  expect(out.find((a) => a.id === "prompt:t1:bb")).toMatchObject({ cut: true, session: "shepherdr" });
});
