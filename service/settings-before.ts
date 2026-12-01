// dmalis/shepherdr#730, slice 4: the task settings grouped by the task's life. No key is renamed or rewritten: Reviewers
// writes tasks.review_rounds and reviewer.agents, Merge's two choices write tasks.merge "checks" or "ask" (an older
// "auto" is kept and read as it always was), and the switches it dropped (Final check, tasks.assistant_rounds) are
// still read where they are set. Only tasks.daily_note is new. Before the first start after the update, the settings
// file is copied once as it was (BEFORE), so the person can always see what they had; the copy is never touched again.
import { copyFileSync, existsSync } from "node:fs";
import { settingsFile } from "./paths.ts";

export const BEFORE = ".before-grouping";

/** The one copy: made when there is a file and no copy yet. -> the copy's path, or null (none made). Never throws. */
export function keepBefore(file = settingsFile()): string | null {
  const to = file + BEFORE;
  try {
    if (!existsSync(file) || existsSync(to)) return null;
    copyFileSync(file, to);
    return to;
  } catch {
    return null;   // a copy that can't be made never stops the service: the file's .1 to .5 still are (settings-safe.ts)
  }
}
