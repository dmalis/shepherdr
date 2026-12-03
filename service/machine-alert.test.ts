// dmalis/shepherdr#783: a machine's own alerts (shepherdr-task alert from a timer, with no agent's terminal:
// shepherdr_task/machine_alert.py, the scheduler's label shepherdr.machine-alerts, one entry per title) are machine
// warnings: from that machine as Settings names it, in the bell only, never pushed; said again in new words, a row is
// updated instead of a second one; cleared, its row says Resolved. The scheduler's own label keeps working beside them.
import { expect, test } from "bun:test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Inbox, KEEP_MS } from "./inbox.ts";
import { agentAlerts, alertsOf, pushChanges, wants } from "./push.ts";
import { BELL_ONLY } from "../web/shared/reach.ts";
import { stateOf } from "../web/plugins/inbox/words.ts";

const snap = {
  places: [{ id: "sp1", name: "shop", chat: "sp1" }], tasks: [], needs: [], last: {}, read: {}, settings: [],
  machines: [{ id: "h", machine: "box1", name: "Build Box", here: true }, { id: "v", machine: "vmb", name: "Test VM" }],
};
const scheduler = (list: object[], own?: object, address = "shepherdr-automations") => [{
  address, name: "shepherdr-automations", state: "live",
  labels: { ...(list.length ? { "shepherdr.machine-alerts": JSON.stringify(list) } : {}), ...(own ? { "shepherdr.alert": JSON.stringify(own) } : {}) },
}];
const alerts = (list: object[], own?: object, address?: string) => agentAlerts(scheduler(list, own, address), snap, () => null, "/nonexistent");
// as machine_alert.py writes one: task is the name the machine itself has (settings.machine_name)
const disk = (body: string) => ({ id: "md", at: 5, title: "Disk almost full", body, about: true, ops: true, task: "build box" });
const updates = { id: "mu", at: 6, title: "Updates waiting", body: "3 packages", about: true, ops: true, task: "build box" };
const bell = (list: object[], own?: object) => alertsOf({ ...snap, alerts: alerts(list, own) });

test("a machine's alert is from its machine, as Settings names it, a warning for the bell only: never pushed", () => {
  const [a] = alerts([disk("91% used on /")]);
  expect(a).toMatchObject({ id: "md", title: "Build Box · Disk almost full", body: "91% used on /", ops: true });
  // another machine's, through its link: that machine's name
  expect(alerts([disk("91% used on /")], undefined, "vmb/shepherdr-automations")[0].title).toBe("Test VM · Disk almost full");
  const now = alertsOf({ ...snap, alerts: [a] });
  expect(now.get("alert:md")).toMatchObject({ topic: "ops", stands: true });
  // ops is bell-only (web/shared/reach.ts BELL_ONLY): no device wants it, whatever it chose
  const out = pushChanges(new Map(), now, 0);
  expect(out.map((x) => x.topic)).toEqual(["ops"]);
  expect(out.some((x) => wants({ topics: ["needs", "ready", "done"] }, x))).toBe(false);
  expect(BELL_ONLY).toContain("ops");
});

test("each title is its own alert, beside the scheduler's own warning", () => {
  const guard = { id: "g1", at: 4, title: "Memory at 92%", body: "close something", about: true, task: "build box" };
  const now = bell([disk("91% used on /"), updates], guard);
  expect([...now.keys()].sort()).toEqual(["alert:g1", "alert:md", "alert:mu"]);
  expect(now.get("alert:g1")!.stands).toBeUndefined();
});

test("a label written by hand on the scheduler's terminal still alerts, as before", () => {
  const [a] = alerts([], { id: "h1", at: 5, title: "Backup failed", body: "see the log" });
  expect(a).toMatchObject({ id: "h1", body: "see the log", notify: true });
  expect(a.ops).toBeUndefined();
});

test("in new words, its bell row is updated: one row, on top, unread; cleared, it says Resolved", () => {
  let t = 1000;
  const box = new Inbox(join(mkdtempSync(join(tmpdir(), "malert-")), "inbox.json"), () => t);
  const first = bell([disk("91% used on /")]);
  box.record(new Map(), first);
  expect(box.list().map((x) => [x.body, stateOf(x)])).toEqual([["91% used on /", "Waiting"]]);
  box.read("all");
  // another timer's alert came meanwhile
  const both = bell([disk("91% used on /"), updates]);
  box.record(first, both);
  t = 2000;
  const again = bell([disk("95% used on /"), updates]);
  box.record(both, again);
  expect(box.list().map((x) => [x.key, x.body, !!x.read, x.at, stateOf(x)])).toEqual([
    ["alert:md", "95% used on /", false, 2000, "Waiting"], ["alert:mu", "3 packages", false, 1000, "Waiting"]]);
  // the same words again: nothing changes
  expect(box.record(again, again)).toBe(false);
  // the disk one cleared (shepherdr-task alert … --settled): its row stays, Resolved; the other stands
  t = 3000;
  const cleared = bell([updates]);
  expect(box.record(again, cleared)).toBe(true);
  expect(box.list().map((x) => [x.key, stateOf(x)])).toEqual([["alert:md", "Resolved"], ["alert:mu", "Waiting"]]);
});

// layer 7, part 2 (docs/specs/layers/7-alerts-then-the-outbox.md): an alert still open never leaves the bell by its 7
// days; it used to, and came back as a new row only when its words changed
test("one still open stays in the bell past 7 days, and says its new words when they change", () => {
  let t = 1000;
  const box = new Inbox(join(mkdtempSync(join(tmpdir(), "malert-")), "inbox.json"), () => t);
  const first = bell([disk("91% used on /")]);
  box.record(new Map(), first);
  t += KEEP_MS + 1;
  // still the same words: nothing new to say, and its row is still there, open
  box.record(first, first);
  expect(box.list().map((x) => [x.key, x.body, stateOf(x)])).toEqual([["alert:md", "91% used on /", "Waiting"]]);
  const again = bell([disk("97% used on /")]);
  box.record(first, again);
  expect(box.list().find((x) => x.body === "97% used on /")).toMatchObject({ key: "alert:md", at: t });
});
