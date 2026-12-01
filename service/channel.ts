// dmalis/shepherdr#848 (fork/specs/channels.md): which channel a project runs on, for the app. The rule is
// shepherdr_task/channel.py's of_project/runs_here: a repo's own `git config shepherdr.channel`, else Stable's; the home
// folder (the home space) is every channel's own. The service only reads it, for the notice that takes a space's message
// box's place ("This project runs on Stable"); shepherdr-task refuses the work itself.
import { realpathSync } from "node:fs";
import { spawn } from "./spawn.ts";

const LABELS: Record<string, string> = { stable: "Stable", insiders: "Insiders" };

/** the channel a project runs on: its repo's shepherdr.channel when that names a channel, else "stable" */
export async function projectChannel(folder: string): Promise<string> {
  try {
    const p = spawn(["git", "-C", folder, "config", "--get", "shepherdr.channel"], { stdout: "pipe", stderr: "ignore" });
    const out = (await new Response(p.stdout).text()).trim();
    return (await p.exited) === 0 && LABELS[out] ? out : "stable";
  } catch {
    return "stable";
  }
}

const real = (p: string) => { try { return realpathSync(p); } catch { return p; } };

/** the other channel's label when the project at folder runs there, else undefined (this channel's, or the home folder) */
export async function elsewhereLabel(mine: string, folder: string, home: string): Promise<string | undefined> {
  if (!folder || real(folder) === real(home)) return undefined;
  const theirs = await projectChannel(folder);
  return theirs === mine ? undefined : LABELS[theirs];
}

const TTL = 60_000;
const known = new Map<string, { label: string | undefined; at: number; reading?: boolean }>();

/** elsewhereLabel as last read (for the snapshot, which can't wait): read again at most once a minute, and `changed`
 *  runs when a read gives a new answer */
export function elsewhereNow(mine: string, folder: string, home: string, changed: () => void): string | undefined {
  const k = known.get(folder);
  if (!k || (!k.reading && Date.now() - k.at > TTL)) {
    const next = { label: k?.label, at: k?.at ?? 0, reading: true };
    known.set(folder, next);
    void elsewhereLabel(mine, folder, home).then((label) => {
      known.set(folder, { label, at: Date.now() });
      if (label !== next.label) changed();
    });
  }
  return known.get(folder)?.label;
}
