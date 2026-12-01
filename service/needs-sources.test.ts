// dmalis/shepherdr#756, "The signals the person reads are true": a task On hold for the person (#730) and a settings
// request waiting for their confirm (#617) are the person's at once (their Assistant can't move either on), so each is
// an open action of theirs in the existing rule (web/shared/attention.ts): under Needs you, in the red count, the app
// badge and the Tasks button. Made-up data.
import { expect, test } from "bun:test";
import { attend } from "./attention.ts";
import { alertsOf } from "./push.ts";
import { waitOf } from "./wait-record.ts";
import { yours } from "../web/shared/attention.ts";
import { waiting } from "../web/shared/alerts.ts";
import { moreActions, needsItems } from "../web/shared/needs-open.ts";
import { filterCount, filterTasks, NO_FILTER } from "../web/shared/task-filter.ts";
import { needsCount, nowGroups, statusWord, taskLine } from "../web/shared/view.ts";

const NOW = 1_800_000_000_000;
const min = 60_000;
const place = (id: string, machine: string, x: any = {}) => ({ id, name: id.split(":").pop(), machine, level: 0, status: "idle", mode: "regular", chat: id, shepherdr: "running", ...x });
const agent = (id: string, status = "work") => ({ chat: `${id}/worker`, role: "worker", cli: "claude", status, running: true, age: "", note: "" });
const task = (id: string, x: any = {}) => ({ id, name: `Task ${id}`, place: "p:box:shop", status: "work", state: "running", created: "", age: "", at: NOW - 30 * min, agent: agent(id), ...x });
const snapOf = (x: any = {}) => ({ name: "", host: "box", user: "", demo: false, everything: "p:box:root", machines: [{ id: "m:box", machine: "box", name: "box", status: "idle", here: true }],
  places: [place("p:box:root", "box", { home: true }), place("p:box:shop", "box")], tasks: [], needs: [], automations: {}, artifacts: [], asks: {}, settings: [], ...x });

/** what the person reads: the Needs you list's rows, the red count, the app badge and the Tasks button */
function surfaces(s: any) {
  const snap = attend(structuredClone(s), NOW, new Map());
  const listed = nowGroups(snap.tasks).find((x) => x.name === "Needs you")!.tasks;
  return {
    snap,
    shown: [
      listed.length + snap.tasks.reduce((n: number, t: any) => n + moreActions(snap, t).length, 0),
      needsItems(snap).length,
      needsCount(snap),
      waiting(snap, NOW).count,
      filterCount(snap, NO_FILTER, "p:box:root"),
    ],
  };
}

const HOLD = { onHold: "On hold: the change touches billing", onHoldNext: "Next: read why, then Accept merges it as it is, or close it.", onHoldAt: NOW - 6 * min };
const ASK = { id: "r1", field: "review_rounds", value: 2, by: "its worker", at: NOW - 4 * min };

test("a task On hold for the person is under Needs you, in the count, the badge and the Tasks button", () => {
  const x = surfaces(snapOf({ tasks: [task("SHOP-1", { state: "ready", settings: HOLD })] }));
  expect(x.shown).toEqual([1, 1, 1, 1, 1]);
  expect(yours(x.snap)[0]).toMatchObject({ id: `review:SHOP-1:${HOLD.onHoldAt}`, owner: "you", kind: "review", card: "review:SHOP-1" });
  // its notice says why it is held, never "Finished"
  const note: any = [...alertsOf(x.snap).values()].find((a: any) => a.tag === "SHOP-1");
  expect(note).toMatchObject({ body: HOLD.onHold });
  // and it only opens its card: no Merge on the notice, which couldn't hold to the commit it was held at (onHoldHead)
  expect([note.actions, note.accept]).toEqual([undefined, undefined]);
  // without the hold it is Working, and nothing counts
  expect(surfaces(snapOf({ tasks: [task("SHOP-1", { state: "ready" })] })).shown).toEqual([0, 0, 0, 0, 0]);
});

test("a settings request waiting for the person's confirm is under Needs you, in the count, the badge and the Tasks button", () => {
  const x = surfaces(snapOf({ tasks: [task("SHOP-3", { settings: { overrideAsks: [ASK] } })] }));
  expect(x.shown).toEqual([1, 1, 1, 1, 1]);
  expect(yours(x.snap)[0]).toMatchObject({ id: "override:SHOP-3:r1", owner: "you", kind: "question", card: "override:r1", what: "Change Review rounds to 2 rounds?" });
  // its task works on meanwhile; the request is its row
  expect(nowGroups(x.snap.tasks).find((g) => g.name === "Working")!.tasks.map((t: any) => t.id)).toEqual(["SHOP-3"]);
  // answered: gone everywhere
  expect(surfaces(snapOf({ tasks: [task("SHOP-3", { settings: { overrideAsks: [] } })] })).shown).toEqual([0, 0, 0, 0, 0]);
});

// A task the person paused (their Stop) whose base moved meanwhile: its heads-up is kept on the task for its resume
// (shepherdr_task/ghnews.py resting, service/model.ts stopped_kept), never Needs you, never Working
const PAUSED_AT = new Date().setHours(9, 5, 0, 0);  // today, by the clock the row reads (core/tasks.js day)
const pausedTask = (x: any = {}) => task("SHOP-5", { status: "need", needsAt: PAUSED_AT, agent: agent("SHOP-5", "idle"),
  stopped: { by: "you", why: "Stopped by you", at: PAUSED_AT, kept: ["its base moved"] }, ...x });

test("a paused task whose base moved is Paused with since when: not Needs you, not Working, under Stopped", () => {
  const x = surfaces(snapOf({ tasks: [pausedTask()] }));
  expect(x.shown).toEqual([0, 0, 0, 0, 0]);
  const groups = Object.fromEntries(nowGroups(x.snap.tasks).map((g) => [g.name, g.tasks.map((t: any) => t.id)]));
  expect(groups).toMatchObject({ "Needs you": [], Working: [], Paused: ["SHOP-5"] });
  const view = (v: string) => filterTasks(x.snap, { ...NO_FILTER, view: v as any }, "p:box:root", NOW).map((t) => t.id);
  expect([view("needs"), view("working"), view("stopped")]).toEqual([[], [], ["SHOP-5"]]);
  expect(statusWord(x.snap.tasks[0])).toEqual({ word: "Paused", tone: "mute" });
  expect(taskLine(x.snap.tasks[0])).toBe("Paused since 9:05 · its base moved");
});

test("a question a paused task asked before its pause stays under Needs you", () => {
  const q = { id: "q1", chat: "SHOP-5/worker", place: "p:box:shop", task: "SHOP-5", at: PAUSED_AT - 10 * min, question: { title: "Which port?" } };
  const x = surfaces(snapOf({ tasks: [pausedTask()], needs: [q] }));
  expect(x.shown).toEqual([1, 1, 1, 1, 1]);
  expect(nowGroups(x.snap.tasks).find((g) => g.name === "Needs you")!.tasks.map((t: any) => t.id)).toEqual(["SHOP-5"]);
});

test("a wait handed up to the person before their Stop stays under Needs you while paused", () => {
  // the record as shepherdr_task/wait_record.py keeps it open over the Stop, read by the service as next.ts does
  const raw = { id: "w1", gen: 1, kind: "reply", first: PAUSED_AT - 20 * min, deadline: PAUSED_AT - 15 * min, up: { at: PAUSED_AT - 15 * min, what: "Which port?", lead: "w1" } };
  const wait = waitOf({ wait: raw }, "stopped", true).wait;
  expect(wait?.up?.what).toBe("Which port?");
  const x = surfaces(snapOf({ tasks: [pausedTask({ wait })] }));
  expect(x.shown).toEqual([1, 1, 1, 1, 1]);
  expect(yours(x.snap)[0]).toMatchObject({ id: "wait:w1", card: "handup:w1", up: "asked" });
  // settled, or never handed up: the pause holds it, as before
  expect(waitOf({ wait: { ...raw, up: { ...raw.up, settled: PAUSED_AT } } }, "stopped", true).wait).toBeUndefined();
  expect(waitOf({ wait: { ...raw, up: undefined } }, "stopped", true).wait).toBeUndefined();
});
