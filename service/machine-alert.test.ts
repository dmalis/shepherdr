// dmalis/shepherdr#783: a machine's own alert (shepherdr-task alert from a timer, with no agent's terminal:
// shepherdr_task/machine_alert.py) is a machine's warning: from that machine, in the bell only, never pushed; said again
// in new words, it updates its bell row instead of adding a second one. A label written by hand there keeps working.
import { expect, test } from "bun:test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Inbox } from "./inbox.ts";
import { agentAlerts, alertsOf, pushChanges, wants } from "./push.ts";
import { BELL_ONLY } from "../web/shared/reach.ts";

const snap = { places: [{ id: "sp1", name: "shop", chat: "sp1" }], tasks: [], needs: [], last: {}, read: {}, settings: [] };
const scheduler = (alert: object) => [{ address: "shepherdr-automations", name: "shepherdr-automations", state: "live", labels: { "shepherdr.alert": JSON.stringify(alert) } }];
const alerts = (alert: object) => agentAlerts(scheduler(alert), snap, () => null, "/nonexistent");
const machine = (body: string) => ({ id: "m1", at: 5, title: "Disk almost full", body, about: true, ops: true, task: "Build box" });

test("a machine's alert is from its machine, a warning for the bell only: never pushed", () => {
  const [a] = alerts(machine("91% used on /"));
  expect(a).toMatchObject({ id: "m1", title: "Build box · Disk almost full", body: "91% used on /", ops: true });
  const now = alertsOf({ ...snap, alerts: [a] });
  expect(now.get("alert:m1")).toMatchObject({ topic: "ops" });
  // ops is bell-only (web/shared/reach.ts BELL_ONLY): no device wants it, whatever it chose
  const out = pushChanges(new Map(), now, 0);
  expect(out.map((x) => x.topic)).toEqual(["ops"]);
  expect(out.some((x) => wants({ topics: ["needs", "ready", "done"] }, x))).toBe(false);
  expect(BELL_ONLY).toContain("ops");
});

test("a label written by hand on the scheduler's terminal still alerts, as before", () => {
  const [a] = alerts({ id: "h1", at: 5, title: "Backup failed", body: "see the log" });
  expect(a).toMatchObject({ id: "h1", body: "see the log", notify: true });
  expect(a.ops).toBeUndefined();
});

test("the same machine alert in new words updates its bell row: one row, on top, unread", () => {
  let t = 1000;
  const box = new Inbox(join(mkdtempSync(join(tmpdir(), "malert-")), "inbox.json"), () => t);
  const at = (body: string) => alertsOf({ ...snap, alerts: alerts(machine(body)) });
  const first = at("91% used on /");
  box.record(new Map(), first);
  expect(box.list().map((x) => x.body)).toEqual(["91% used on /"]);
  box.read("all");
  // another alert came meanwhile
  const other = alertsOf({ ...snap, alerts: agentAlerts(scheduler({ id: "o1", at: 6, title: "Updates", body: "3 waiting", about: true, ops: true, task: "Build box" }), snap, () => null, "/x") });
  box.record(first, new Map([...first, ...other]));
  t = 2000;
  const again = at("95% used on /");
  box.record(new Map([...first, ...other]), new Map([...again, ...other]));
  const rows = box.list();
  expect(rows.map((x) => [x.key, x.body, !!x.read, x.at])).toEqual([["alert:m1", "95% used on /", false, 2000], ["alert:o1", "3 waiting", false, 1000]]);
  // the same words again: nothing changes
  expect(box.record(again, again)).toBe(false);
});
