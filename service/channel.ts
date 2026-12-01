// dmalis/shepherdr#848 (fork/specs/channels.md): which channel a project runs on, for the app. The rule is
// shepherdr_task/channel.py's of_project/runs_here: a repo's own `git config shepherdr.channel`, else Stable's; Stable's
// home folder is its own. A channel works only in its own home folder (paths.ts WORK_HOME, Insiders' test folder) and
// a task worktree of a repo there: everything else is Stable's. The service reads it for the notice that takes a
// space's message box's place ("This project runs on Stable") and New space's refusal; shepherdr-task refuses the work.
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
const inside = (p: string, top: string) => { const a = real(p), t = real(top).replace(/\/+$/, ""); return a === t || a.startsWith(t + "/"); };

/** the main checkout of the repo a worktree or subfolder belongs to, or null (no repo) */
async function repoFolder(folder: string): Promise<string | null> {
  try {
    const p = spawn(["git", "-C", folder, "rev-parse", "--path-format=absolute", "--git-common-dir"], { stdout: "pipe", stderr: "ignore" });
    const out = (await new Response(p.stdout).text()).trim();
    return (await p.exited) === 0 && out.endsWith("/.git") ? out.slice(0, -5) : null;
  } catch {
    return null;
  }
}

/** a channel's own folder: inside its home folder, or a worktree of a repo there */
async function inWork(folder: string, work: string) {
  if (inside(folder, work)) return true;
  const repo = await repoFolder(folder);
  return !!repo && inside(repo, work);
}

/** under a channel's root, the words that refuse work at folder (outside its home folder, `work`), else undefined:
 *  shepherdr_task/channel.py runs_here's for a channel */
export async function outsideWork(label: string, folder: string, work: string, home: string): Promise<string | undefined> {
  if (folder && (await inWork(folder, work))) return undefined;
  const h = home.replace(/\/+$/, "");
  return `Shepherdr ${label} works only in ${work.startsWith(h + "/") ? "~" + work.slice(h.length) : work}.`;
}

/** the other channel's label when the project at folder runs there, else undefined (this channel's, or Stable's home
 *  folder). For a channel, `work` is its home folder and anything outside it is Stable's. */
export async function elsewhereLabel(mine: string, folder: string, home: string, work = home): Promise<string | undefined> {
  if (!folder) return undefined;
  if (mine !== "stable") return (await inWork(folder, work)) ? undefined : LABELS.stable;
  if (real(folder) === real(home)) return undefined;
  const theirs = await projectChannel(folder);
  return theirs === mine ? undefined : LABELS[theirs];
}

const TTL = 60_000;
const known = new Map<string, { label: string | undefined; at: number; reading?: boolean }>();

/** elsewhereLabel as last read (for the snapshot, which can't wait): read again at most once a minute, and `changed`
 *  runs when a read gives a new answer */
export function elsewhereNow(mine: string, folder: string, home: string, work: string, changed: () => void): string | undefined {
  const k = known.get(folder);
  if (!k || (!k.reading && Date.now() - k.at > TTL)) {
    const next = { label: k?.label, at: k?.at ?? 0, reading: true };
    known.set(folder, next);
    void elsewhereLabel(mine, folder, home, work).then((label) => {
      known.set(folder, { label, at: Date.now() });
      if (label !== next.label) changed();
    });
  }
  return known.get(folder)?.label;
}
