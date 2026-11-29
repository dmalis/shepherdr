import { expect, test } from "bun:test";
import { lastWords, schedulesOf } from "./next.ts";

// dmalis/shepherdr#229: a run its check settled started no task; its words say so, in the row and its history
test("a run its check settled says so", () => {
  const now = new Date(2026, 10, 22, 10, 0).getTime();
  const at = new Date(2026, 10, 22, 9, 0).getTime();
  expect(lastWords({ runs: [{ at, why: "time", nothing: "check", said: "all quiet" }] }, now)).toBe("today 9:00 · checked, nothing to do");
  expect(lastWords({ runs: [{ at, why: "time", check_failed: "its command wasn't found (127)" }] }, now)).toBe("today 9:00 · its check failed");
  const [s] = schedulesOf([{ id: 1, title: "Watch", folder: "/a", every: { text: "hourly" }, last_error: { kind: "check", message: "Its check failed since 9:00: x" },
    runs: [{ at, why: "time", nothing: "check" }, { at: at + 1, why: "time", check_failed: "it took longer than 120 s" }, { at: at + 2, why: "time", task: "A-1" }] }],
  [], "ev", () => undefined).ev;
  expect(s.runs).toEqual([{ at, checked: true }, { at: at + 1, checkFailed: "it took longer than 120 s" }, { at: at + 2, task: "A-1" }]);
  expect(s.error).toBe("Its check failed since 9:00: x");
});

// dmalis/shepherdr#350: a schedule's latest settled check, on its row: its own record, else an older list's explicit one
test("a schedule's last check comes from its own record, else only an older list's check record", () => {
  const at = new Date(2026, 10, 22, 9, 0).getTime();
  const row = (a: any) => schedulesOf([{ id: 1, title: "Watch", folder: "/a", machine: "vm-b", every: { text: "hourly" }, ...a }], [], "ev", () => undefined).ev[0];
  // its own record wins over runs a Run now added after it
  const own = row({ check: "exit 1", last_check: { at, result: "nothing", said: "all quiet" }, runs: [{ at: at + 5, why: "run now", task: "A-1" }] });
  expect([own.checks, own.lastCheck, own.id]).toEqual([true, { at, result: "nothing", said: "all quiet" }, "vm-b|/a|1"]);
  expect(row({ check: "x", last_check: { at, result: "queued", said: "two tasks already run" } }).lastCheck).toEqual({ at, result: "queued", said: "two tasks already run" });
  // an older list: its newest run, only when that run is a check's own record
  expect(row({ check: "x", runs: [{ at, why: "time", nothing: "check", said: "quiet" }] }).lastCheck).toEqual({ at, result: "nothing", said: "quiet" });
  expect(row({ check: "x", runs: [{ at, why: "time", check_failed: "its command wasn't found (127)", tries: 3 }] }).lastCheck).toEqual({ at, result: "failed", said: "its command wasn't found (127)" });
  expect(row({ check: "x", runs: [{ at, why: "time", nothing: "check" }, { at: at + 1, why: "time", task: "A-1" }] }).lastCheck).toBeUndefined();
  // a Run now goes around the check: the quiet check before it is still the last one
  expect(row({ check: "x", runs: [{ at, why: "time", nothing: "check", said: "quiet" }, { at: at + 1, why: "run now", task: "A-1" }] }).lastCheck).toEqual({ at, result: "nothing", said: "quiet" });
  // a first failure starts its run anyway: its error, as new as that run, says the check failed
  const first = row({ check: "x", last_error: { at: at + 2, kind: "check", message: "Its check failed: its command wasn't found (127)" }, runs: [{ at: at + 1, why: "time", task: "A-1" }] });
  expect(first.lastCheck).toEqual({ at: at + 2, result: "failed", said: "its command wasn't found (127)" });
  expect(row({ check: "x", last_error: { at, kind: "check", message: "Its check failed: x" }, runs: [{ at: at + 1, why: "time", task: "A-1" }] }).lastCheck).toBeUndefined();
  // a first failure, then a Run now (which clears last_error): check_failing still says the check failed
  const after = row({ check: "x", check_failing: { since: at, message: "its command wasn't found (127)" },
    runs: [{ at: at + 1, why: "time", task: "A-1" }, { at: at + 5, why: "run now", task: "A-2" }] });
  expect(after.lastCheck).toEqual({ at, result: "failed", said: "its command wasn't found (127)" });
  // its retries: the newest one's time, through a Run now
  expect(row({ check: "x", check_failing: { since: at, message: "a" }, last_error: { at: at + 9, kind: "check", message: "Its check failed since 9:00: b" },
    runs: [{ at: at + 1, why: "time", task: "A-1" }, { at: at + 9, why: "time", check_failed: "b", tries: 2 }, { at: at + 10, why: "run now", task: "A-2" }] }).lastCheck)
    .toEqual({ at: at + 9, result: "failed", said: "b" });
  // a newer check Triage held (its plugin off) says nothing of how that check went: no stale Check failed
  expect(row({ check: "x", check_failing: { since: at, message: "a" }, runs: [{ at, why: "time", check_failed: "a" }, { at: at + 20, why: "time", nothing: "triage", said: "The Triage plugin is off" }] }).lastCheck).toBeUndefined();
  // a new outage after a recovery: its own message, not the last outage's
  expect(row({ check: "x", check_failing: { since: at + 30, message: "it couldn't run (126)" }, last_error: { at: at + 30, kind: "check", message: "Its check failed: it couldn't run (126)" },
    runs: [{ at, why: "time", check_failed: "its command wasn't found (127)", tries: 2 }, { at: at + 20, why: "time", nothing: "check" }, { at: at + 30, why: "time", task: "A-3" }] }).lastCheck)
    .toEqual({ at: at + 30, result: "failed", said: "it couldn't run (126)" });
  expect(row({ check: "x", last_error: { at: at + 2, kind: "start", message: "No agent" }, runs: [{ at: at + 1, why: "time", task: "A-1" }] }).lastCheck).toBeUndefined();
  expect(row({ check: "x", runs: [{ at, why: "time", nothing: "triage", said: "Triage is off" }] }).lastCheck).toBeUndefined();
  expect(row({ check: "x", last_check: { at, result: "made-up" } }).lastCheck).toBeUndefined();
  // no check: no line, whatever is kept
  const none = row({ last_check: { at, result: "nothing" }, runs: [{ at, why: "time", nothing: "check" }] });
  expect([none.checks, none.lastCheck]).toEqual([undefined, undefined]);
  expect(row({ check: "x" }).checks).toBe(true);
});
