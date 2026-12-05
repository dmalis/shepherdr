// The service starts again on new code by itself after an install (Service restarts itself). The installer leaves
// word in the service's data folder (restart-when-free) once the new files are all in; the service then finishes
// what is under way (a send going in, an action, a task tick, a voice call), exits, and its supervisor (systemd's
// Restart=always, launchd's KeepAlive) starts the new code.
// Chosen: the service ends itself between pieces of work. Turned down: the installer restarting it (an agent's install
// is held by the guard, so the old code ran on until the developer typed the restart) and a stop while files move
// (SHEP-295: the same hold; files go in by atomic rename, and the service only starts again once all are in).
import { existsSync, rmSync } from "node:fs";
import { join } from "node:path";

/** the installer's word: new code is in, start again once free (bin/shepherdr install_service writes it) */
export const MARKER = "restart-when-free";

let under = 0;

/** Runs `job` as work an exit for an update waits for: the service never ends while it is on its way. */
export async function work<T>(job: () => Promise<T>): Promise<T> {
  under++;
  try { return await job(); } finally { under--; }
}

/** how many pieces of work are under way now */
export const working = () => under;

export type Watch = {
  /** the service's data folder, where the installer leaves its word */
  data: string;
  /** why it can't end now (a voice call, a held message going in), or null */
  busy: () => string | null;
  /** ends this service: its port, service.json and lock let go, then the process exits (0) */
  exit: () => void;
  log?: (msg: string) => void;
  every?: number;
};

/** One look: exits when the installer's word is there and nothing is under way. -> what it did. */
export function look(w: Watch): "exit" | "wait" | "none" {
  const marker = join(w.data, MARKER);
  if (!existsSync(marker)) return "none";
  // synchronous from here to the exit: nothing new can start between the last look at the work and the exit
  const why = under > 0 ? `${under} piece${under === 1 ? "" : "s"} of work under way` : w.busy();
  if (why) return "wait";
  w.log?.("Starting again on the new install, now that nothing is under way.");
  try { rmSync(marker); } catch {}
  w.exit();
  return "exit";
}

/** At start: a word left for the code before this one is spent (this start runs the new code). Then a look every
 *  `every` ms (2 s). -> stops the looking (tests). */
export function watchInstall(w: Watch): () => void {
  try { rmSync(join(w.data, MARKER)); } catch {}
  let said = false;
  const t = setInterval(() => {
    const got = look(w);
    if (got === "wait" && !said) { said = true; w.log?.("A new install is in: starting again once the work under way is done."); }
  }, w.every ?? 2000);
  return () => clearInterval(t);
}
