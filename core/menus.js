// The menus Shepherdr shows, as data: each item's id and words, in order, given what it is for. The window's mods and
// the web app build their menus from these lists (each does an item its own way), so both offer the same things in
// the same words. A label ends in "…" when it opens a dialog.
// Shared core: the source is core/menus.js.

const sep = { sep: true };

// The sidebar: a space's menu, a machine header's own menu.
// git: null (not a repo), "main" (a repo's own folder) or "linked" (one of its worktrees). assistant: false when the
// space has no Assistant's tab yet (on any machine): Start Assistant opens it, taking one already running there.
export function spaceMenu({ unread = false, pinned = false, git = null, assistant = true } = {}) {
  return [
    // its Assistant's Notify, picked in place (the menu stays open), a quiet note under it
    { id: "notify", label: "Notify", setting: true, note: "Tasks alert either way." },
    sep,
    ...(assistant ? [] : [{ id: "assistant", label: "Start Assistant", icon: "network" }]),
    ...(unread ? [{ id: "read", label: "Mark as read", icon: "check-check" }] : []),
    pinned ? { id: "unpin", label: "Unpin", icon: "pin-off" } : { id: "pin", label: "Pin", icon: "pin" },
    { id: "rename", label: "Rename…", icon: "square-pen" },
    { id: "settings", label: "Space settings…", icon: "settings" },
    ...(git ? [sep, { id: "worktree-new", label: "New worktree", icon: "git-branch" }, { id: "worktree-open", label: "Open worktree", icon: "git-branch" }] : []),
    ...(git === "linked" ? [{ id: "worktree-remove", label: "Remove worktree", icon: "git-branch" }] : []),
    sep,
    { id: "close", label: "Close…", icon: "x" },
  ];
}

// A machine's menu: its name and emoji, and its place among the machines (SHEP-153; first and last can't go further).
export const machineMenu = ({ first = true, last = true } = {}) => [
  { id: "rename", label: "Rename…", icon: "square-pen" },
  ...(first && last ? [] : [{ sep: true }]),
  ...(first ? [] : [{ id: "up", label: "Move up", icon: "arrow-up" }]),
  ...(last ? [] : [{ id: "down", label: "Move down", icon: "arrow-down" }]),
];

// A task row's menu (the Tasks panel): its pin; a task not started yet (status: todo, queued or scheduled, SHEP-38) also
// starts by itself later: a few times to pick (shepherdr-task edit's --in or --at words), Other time… (typed: the web's), and
// a scheduled one Start now and Unschedule; any task not done, Mark done… (web: the web's only). A heading item has no id.
export const SCHEDULE_PICKS = [
  { label: "In 1 hour", in: "1h" }, { label: "In 3 hours", in: "3h" },
  { label: "Tomorrow 9:00", at: "tomorrow 9:00" }, { label: "Monday 9:00", at: "mon 9:00" },
];
export const taskMenu = ({ pinned = false, status = null } = {}) => {
  const later = ["todo", "queued", "scheduled"].includes(status);
  return [
    ...(later ? [{ heading: status === "scheduled" ? "Reschedule" : "Start later" },
      ...SCHEDULE_PICKS.map((p) => ({ id: "schedule", icon: "clock", ...p })),
      { id: "schedule-other", label: "Other time…", icon: "clock", typed: true }] : []),
    ...(status === "scheduled" ? [sep, { id: "start-now", label: "Start now", icon: "play" }, { id: "unschedule", label: "Unschedule", icon: "x" }] : []),
    ...(later ? [sep] : []),
    pinned ? { id: "unpin", label: "Unpin", icon: "pin-off" } : { id: "pin", label: "Pin", icon: "pin" },
    // #1157: done by hand, nothing merged, after a confirm (the web's; the window's Assistant does it there)
    ...(status && status !== "done" ? [{ id: "done", label: "Mark done…", icon: "check", web: true }] : []),
  ];
};

// What a machine is called: the name the person gave it (the sidebar's), else its own; this computer "This computer".
export const machineLabel = (machine, given = null) => given || machine || "This computer";
