// Why something needs the person, in a line of at most 40 characters: the reasons the Tasks list, the inbox and
// the web app all show. Shared core: the source is core/needs.js; bin/sync-shared copies it into the mods in
// lib/COPIES (beside lib/inbox.js, which re-exports it). Edit it here, never a copy.

// At most this many characters, as Shepherdr's status lines (shepherdr-task's LINE_MAX).
export const LINE_MAX = 40;
export const REASONS = { plan: "Plan to approve", permission: "Asks permission", question: "Question for you",
  reply: "Waits for your reply", signedOut: "Signed out", stopped: "Agent stopped", trust: "Asks to trust this folder" };

// One line of at most n characters, cut at a word ("…" at the end) when longer (shepherdr-task's fit()).
export function fit(text, n = LINE_MAX) {
  const s = String(text ?? "").split(/\s+/).filter(Boolean).join(" ");
  if (s.length <= n) return s;
  let cut = s.slice(0, n - 1);
  if (cut.includes(" ") && s[n - 1] !== " ") cut = cut.slice(0, cut.lastIndexOf(" "));
  return cut.replace(/[ ,;:.-]+$/, "") + "…";
}
