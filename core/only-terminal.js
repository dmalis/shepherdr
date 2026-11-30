// dmalis/shepherdr#670: a card that can only open its agent's terminal (cards.tsx TerminalCard) says in one plain line
// why the app can't answer it. A question Claude Code's hook carries has its own card with buttons; these are the
// rest: Codex's own questions (no hook carries them), a CLI's start or trust screen, a dialog on its own screen, and a
// hook question whose wait ran out (hooks/ask-hook.sh). Shepherdr never presses keys in an agent's screens (AGENTS.md
// "Nothing that risks a ban"), so the person answers these there.
// Shared core: the service builds the line (service/compat.ts), the web card shows it.

/** the hook's words when its wait ran out (hooks/ask-hook.sh ranout()): its span is "24 hours", "30 minutes"... */
export const RAN_OUT = /^No answer in the app in (.+?), so it waits in its terminal$/;

export const ONLY_TERMINAL = {
  codex: "Codex has no hook for its own questions, so only its terminal can answer them.",
  ranOut: (span) => `This waited ${span} for an answer in the app, so now only its terminal can answer it.`,
  trust: "Only you can trust a folder, in its terminal: Shepherdr never does it for you.",
  start: (cli) => `${cli} asks this on its own start screen, which only its terminal can answer.`,
  dialog: (cli) => `${cli} asks this on its own screen, which only its terminal can answer.`,
};

// a hook question that ran out this long before its screen's card opened is the one that card shows
const RAN_OUT_NEAR = 10 * 60_000;

/** The line for a screen card (core/screens.js: { cli, dialog, opened }), or null when its card says it already (an
 *  agent's own menu: core/screens.js MENU). trust: it is a folder-trust screen. ends: its agent's closed hook asks
 *  (service/asks.ts AskEnd: { how, at, done }), any order. */
export function screenWhy(card, { trust = false, menu = false, ends = [] } = {}) {
  if (menu) return null;
  if (trust) return ONLY_TERMINAL.trust;
  const cli = String(card?.cli || "The agent");
  if (!card?.dialog) return ONLY_TERMINAL.start(cli);
  const opened = Number(card.opened) || Date.now();
  const flat = (s) => String(s ?? "").replace(/\s+/g, " ").trim();
  const screen = flat(`${card.words ?? ""} ${card.all ?? ""}`);
  // only the ask this screen shows: its title's start is on it (an unrelated prompt keeps the plain line)
  const shown = (e) => { const t = flat(e?.title).replace(/^Run: /, "").slice(0, 40); return !!t && screen.includes(t); };
  const ran = [...ends]
    .filter((e) => RAN_OUT.test(String(e?.how ?? "")) && shown(e))
    .map((e) => ({ span: RAN_OUT.exec(String(e.how))[1], done: Number(e.done ?? e.at) || 0 }))
    .filter((e) => e.done <= opened + 5000 && opened - e.done <= RAN_OUT_NEAR)
    .sort((a, b) => b.done - a.done)[0];
  return ran ? ONLY_TERMINAL.ranOut(ran.span) : ONLY_TERMINAL.dialog(cli);
}
