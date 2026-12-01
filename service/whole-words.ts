// dmalis/shepherdr#598 (messages are never cut silently): words the person or the Assistant gave a task, as a card
// shows them. shepherdr-task keeps them whole on the task (and refuses past its own limits before anything is sent), so
// a card shows them whole; past `max` (a guard against a broken list, never reached by shepherdr-task's own words) only
// the card is shortened, and it ends with where all of it is.

/** the words for a card: whole up to max characters, else shortened with the marker naming the task (ref) that keeps
 *  all of it */
export function shown(text: string, max: number, ref?: string): string {
  if (text.length <= max) return text;
  const tail = ` (cut; all of it: shepherdr-task show${ref ? ` ${ref}` : ""})`;
  return text.slice(0, Math.max(0, max - tail.length)).trimEnd() + tail;
}

/** a hand-up card's words (its ask and its why): what `shepherdr-task alert --body` takes at most */
export const CARD_MAX = 4000;
