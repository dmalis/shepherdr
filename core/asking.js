// dmalis/shepherdr#59: a message sent while its agent waits on its own question (a question, a permission, a plan).
// Nothing is typed and no key closes it (AGENTS.md "Nothing that risks a ban"): the message waits for it to be
// answered, then goes by itself (service/actions.ts `held`). Where it is answered: on its card in the chat when one
// shows it (a hook ask, service/asks.ts), else in its terminal. Every line about it says the same words: the box and
// the waiting message's row (web/plugins/chat/asking-box.tsx), and what can't wait (a reaction: service/actions.ts;
// a send refused by hc: core/send.js sendBody).

/** A message waiting for the card above to be answered. */
export const AFTER = "Sends after you answer the card above.";
/** One waiting for a question only its terminal can answer (a CLI's own menu). */
export const AFTER_TERMINAL = "Sends after you answer it in its terminal.";
/** What can't wait for it: answer it first. */
export const ASKING = "Answer the card above first.";
export const ASKING_TERMINAL = "Answer it in its terminal first.";

/** card: a card in its chat answers the question. */
export const afterWords = (card) => (card ? AFTER : AFTER_TERMINAL);
export const askingWords = (card) => (card ? ASKING : ASKING_TERMINAL);

/** One waiting on the agent's own dialog (its status said idle, its screen shows a dialog): not delivered, since when. */
export const DIALOG = "Not delivered: waits on its own dialog, which only you can answer in its terminal";
// "since 10:35 AM" never breaks inside (no-break spaces)
export const dialogWords = (since) => (since ? `${DIALOG} · ${`since ${since}`.replace(/ /g, " ")}` : `${DIALOG}.`);
/** What can't wait for it: answer it first. */
export const DIALOG_FIRST = "It waits on its own dialog: answer it in its terminal first.";

/** A new Assistant's first message, held until it is ready (service/actions.ts firstWhenIdle). */
export const START = "Sends once its Assistant is ready.";
/** Held past its limit (FIRST_LIMIT_MS): not delivered yet, since when it was held (VISION promise 1). */
export const STALLED = "Not delivered yet: its Assistant isn't ready";
export const stalledWords = (since) => `${STALLED} · ${`since ${since}`.replace(/ /g, "\u00a0")}`;

/** One waiting for an answer, held past its limit (service/actions.ts HELD_LIMIT_MS): not delivered yet, what holds it
 *  (the server's words, else cause unknown) and since when it was held (VISION promise 1); Send now beside it. */
export const heldStalledWords = (why, since) => `Not delivered yet: ${String(why || "cause unknown").replace(/[.;]\s*$/, "")} · ${`since ${since}`.replace(/ /g, "\u00a0")}`;

/** a held message's waitsFor while its agent asks (web/shared/types.ts Message.waitsFor) */
export const WAITS_ANSWER = "answer";
