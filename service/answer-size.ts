// dmalis/shepherdr#598 (messages are never cut silently): the person's answer to a question card (a hook ask: its
// note, its "Other" words and each step's) is refused before it goes when it is longer than the card's answer takes
// (core/asks.js steps(): 4000), never sent cut. Its card shows the refusal and keeps what they wrote.

export const ANSWER_MAX = 4000;

const words = (v: unknown): string[] => (typeof v === "string" ? [v] : []);

/** why this answer can't go as written, or null. b: the answer action's body (service/actions.ts) */
export function answerTooLong(b: { note?: unknown; other?: unknown; answers?: unknown }): string | null {
  const steps = Array.isArray(b.answers) ? b.answers.flatMap((x: any) => (typeof x === "string" ? [x] : words(x?.other))) : [];
  const longest = Math.max(0, ...[...words(b.note), ...words(b.other), ...steps].map((s) => s.length));
  return longest > ANSWER_MAX
    ? `An answer here takes at most ${ANSWER_MAX.toLocaleString("en-US")} characters, and yours has ${longest.toLocaleString("en-US")}. Shorten it, or answer in the chat. Nothing was sent.`
    : null;
}
