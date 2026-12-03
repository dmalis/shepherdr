import { expect, test } from "bun:test";
import { spaceMenu, machineMenu, taskMenu, machineLabel } from "./menus.js";

const words = (list) => list.map((x) => (x.sep ? "—" : x.label));

test("a space's menu is the window's: Notify, Mark as read when unread, Pin, Rename, Space settings, worktrees, Close", () => {
  expect(words(spaceMenu())).toEqual(["Notify", "—", "Pin", "Rename…", "Space settings…", "—", "Close…"]);
  expect(words(spaceMenu({ unread: true, pinned: true, git: "linked" }))).toEqual(
    ["Notify", "—", "Mark as read", "Unpin", "Rename…", "Space settings…", "—", "New worktree", "Open worktree", "Remove worktree", "—", "Close…"]);
  expect(words(spaceMenu({ git: "main" }))).not.toContain("Remove worktree");
  // Notify's quiet note under its choices, the same in the window's menu and the web's
  expect(spaceMenu()[0].note).toBe("Tasks alert either way.");
  // a space with no Assistant's tab yet (any machine) offers to start one, first after Notify
  expect(words(spaceMenu({ assistant: false })).slice(0, 4)).toEqual(["Notify", "—", "Start Assistant", "Pin"]);});

test("the sidebar's other menus and a task row's", () => {
  expect(words(machineMenu())).toEqual(["Rename…"]);
  expect(words(taskMenu())).toEqual(["Pin"]);
  expect(words(taskMenu({ pinned: true }))).toEqual(["Unpin"]);
  // SHEP-38: a task not started yet starts later; a scheduled one is rescheduled, started now or unscheduled
  const later = (m) => m.map((x) => x.sep ? "—" : x.heading ? `# ${x.heading}` : x.label);
  expect(later(taskMenu({ status: "todo" }))).toEqual(["# Start later", "In 1 hour", "In 3 hours", "Tomorrow 9:00", "Monday 9:00", "Other time…", "—", "Pin", "Mark done…"]);
  expect(later(taskMenu({ status: "scheduled", pinned: true }))).toEqual(["# Reschedule", "In 1 hour", "In 3 hours", "Tomorrow 9:00", "Monday 9:00", "Other time…", "—", "Start now", "Unschedule", "—", "Unpin", "Mark done…"]);
  expect(later(taskMenu({ status: "working" }))).toEqual(["Pin", "Mark done…"]);
  // #1157: done by hand on any task not done yet; the web's only (the window's menus leave it out)
  expect(later(taskMenu({ status: "done" }))).toEqual(["Pin"]);
  expect(taskMenu({ status: "ready" }).find((x) => x.id === "done")).toMatchObject({ web: true });
  expect(machineLabel(null)).toBe("This computer");
  expect(machineLabel("vm", "Build box")).toBe("Build box");
});
