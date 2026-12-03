// Toasts, as the window's (mods/toasts): the last three, each a dot in its level's color, its title on one line, its
// body wrapped to at most 3 lines, an X on hover; a click runs its action and closes it; each goes after its level's
// time, never while the pointer is on them. mods/toasts draws them in the window, web/plugins/alerts in the web app;
// both read these rules and words from here.
// Shared core: the source is core/toasts.js; bin/sync-shared copies it into the mods in lib/COPIES. Edit it here, never
// a copy.

import { REASONS } from "./needs.js";

export const clip = (s, n) => (s.length > n ? `${s.slice(0, n - 1).trimEnd()}…` : s);

// One title format for what an agent says: "HERD-4 · Needs you", "~ Assistant · Finished".
export const NEEDS_YOU = "Needs you";
export const FINISHED = "Ready for review";
export const toastTitle = (who, what) => `${who} · ${what}`;
// Who an Assistant is, by its space's name ("tt-repo Assistant"); a task's agent is its task's ref ("HERD-4"), on
// another machine with that machine's name, as the chat names an agent there (core/chat-view.js): "HERD-4 on vm".
// (3.2: the app never says Assistant: a space's chat is "#shop", Everything's is Shepherdr itself)
export const assistantWho = (spaceName) => (spaceName && !/^(home|~)$/i.test(spaceName) ? `#${spaceName}` : "Shepherdr");
export const taskWho = (ref, machine) => (machine ? `${ref} on ${machine}` : ref);

// Why an agent needs the person, as a Needs you toast's body says it (the web app's and the service's need: { question?:
// { kind, title }, secret?: { name }, text? }): its question, a plan to approve, the secret it asks for, or what it
// last said; else the standard reason (core/needs.js).
export function needReason(n) {
  if (n?.question) return n.question.kind === "Plan" ? REASONS.plan : n.question.title || REASONS.question;
  if (n?.secret) return `Asks for ${n.secret.name}`;
  return n?.text || REASONS.question;
}
