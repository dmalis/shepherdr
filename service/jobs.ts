// Shepherdr's background work that doesn't hang on what a window shows, run here once for every client:
// - the task tick (shepherdr-task tick: queued tasks start, merged ones are done) every 15 s and 2 s after a task's agent
//   changes, and about once a minute the automations scheduler's check, here and on other machines with tasks: every
//   service ticks its own machine; the machine that serves the web app (Serve from, service/host.ts tickOn) ticks the
//   others that have no service of their own (and those running an Assistant: their tick brings agents back after a
//   crash), and another service does that only while the host can't be reached (shepherdr-task's own lock keeps two ticks
//   of one machine from ever running at once);
// - a chat open on a web page: the question hook's flag (data/chat-asks/open/<terminal>), so its cards come to the page
//   (another machine's agent: its flag there, through herdr-core).
// SHEPHERDR_JOBS=off: this service runs none of it (a test, a second service on one machine).
import { existsSync, readdirSync, utimesSync, writeFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { type Hub, newsOf } from "./hub.ts";
import type { Host } from "./host.ts";
import { HOME, appHome, where, writable, command } from "./paths.ts";
import { spawn } from "./spawn.ts";
import { feedback } from "./feedback.ts";
import { Publisher, triageRun } from "./triage.ts";
import { log } from "./logs.ts";

const asksDir = () => join(appHome(), "data", "chat-asks", "open");

/** A helper by its installed path (systemd's PATH has no ~/.local/bin); a channel's own under its root (#848). */
function tool(name: string, inApp: string) {
  return command(name, [join(appHome(), inApp), join(HOME, ".local", "bin", name)]);
}

async function run(cmd: string[]) {
  try {
    const p = spawn(cmd, { stdout: "ignore", stderr: "ignore", stdin: "ignore" });
    return (await p.exited) === 0;
  } catch {
    return false;
  }
}

/** Whether this service runs the background work: always, unless SHEPHERDR_JOBS=off says no. */
export function jobsOn() {
  return process.env.SHEPHERDR_JOBS !== "off";
}

/** Other machines with a live Assistant or an agent that comes back after a crash (label shepherdr.resume). */
export function agentMachines(terminals: Iterable<any>): string[] {
  const out = new Set<string>();
  for (const k of terminals) {
    const at = String(k?.address ?? "").indexOf("/");
    if (at > 0 && k.state === "live" && (k.labels?.["shepherdr.role"] === "coordinator" || k.labels?.["shepherdr.resume"])) out.add(k.address.slice(0, at));
  }
  return [...out];
}

export class Jobs {
  readonly on = jobsOn();
  private ticking = false;
  /** a change's tick that came while one ran: it runs right after that one ends */
  private again = false;
  private rounds = 0;
  private soon: ReturnType<typeof setTimeout> | null = null;
  /** the task agents' states last seen; null until the first look (the service starting is no change) */
  private seen: string | null = null;
  /** terminals a web page shows now (service/live.ts tells) */
  watched: () => string[] = () => [];
  private flagged = new Map<string, number>();

  constructor(private hub: Hub, private host: Host | null = null) {}

  /** a task tick runs now (it starts queued tasks and lands merged ones): an exit for an update waits (restart-when-free.ts) */
  get busy() { return this.ticking; }

  start() {
    if (!this.on) { log.info("background work: off", { cause: "SHEPHERDR_JOBS=off" }); return; }
    log.info("background work: here");
    setInterval(() => void this.tick(), 15_000);
    void this.tick();
    this.hub.on((e) => {
      if (e.type === "reset" || newsOf(e)) this.onChange();
    });
    // the first look now (a title no longer makes it, #292): the first status change after it is news
    this.onChange();
    setInterval(() => this.flags(), 4000);
    // the Feedback page's filed issues on GitHub (friction loop #94, slice 5): hourly, only while something is followed
    const track = () => void feedback.track().catch(() => {});
    setTimeout(track, 60_000);
    setInterval(track, 3_600_000);
    // Triage's publisher (#235): on the serving machine only, every 10 minutes while its plugin is on, and soon after the
    // person's yes; the other machines' findings as the Feedback page read them
    const publisher = new Publisher(triageRun, () => Object.fromEntries([...feedback.there.lists].filter(([, l]) => l.rows.length).map(([m, l]) => [m, l.rows])));
    const publish = (soon = false) => { if (!this.host || this.host.serving()) void publisher.tick(Date.now(), soon).catch(() => {}); };
    feedback.yesKept = () => publish(true);
    setTimeout(() => publish(), 90_000);
    setInterval(() => publish(), 60_000);
  }

  private async tick(change = false) {
    if (this.ticking) { if (change) this.again = true; return; }
    this.ticking = true;
    try {
      const cli = tool("shepherdr-task", "mods/tasks/bin/shepherdr-task");
      const ensure = this.rounds++ % 4 === 0;
      await run([cli, "tick", "--json"]);
      if (ensure) await run([cli, "scheduler", "--ensure", "--json"]);
      let remote: string[] = [];
      if (this.host) remote = this.host.tickOn();
      else try { remote = readdirSync(join(where().tasks, ".remote")).filter((x) => /^[\w.-]+$/.test(x) && !x.endsWith(".secret")); } catch {}
      // and those running an Assistant with no tasks yet: their tick brings it back after a crash (shepherdr-task revive.py)
      if (!this.host || this.host.serving() || !this.host.reachable()) {
        const own = this.host?.participants() ?? new Set<string>();
        remote = [...new Set([...remote, ...agentMachines(this.hub.terminals.values())])].filter((m) => !own.has(m)
          && (!this.host || this.host.machines.get(m)?.state === "connected"));
      }
      for (const m of remote) {
        await run([cli, "--on", m, "tick", "--json"]);
        if (ensure) await run([cli, "--on", m, "scheduler", "--ensure", "--json"]);
      }
    } finally {
      this.ticking = false;
      if (this.again) { this.again = false; void this.tick(); }
    }
  }

  /** A task's agent that finishes, stops or ends: a tick two seconds later (as the window's tickOnChange). */
  private onChange() {
    const now = [...this.hub.terminals.values()].filter((k) => k.labels?.["shepherdr.task"])
      .map((k) => `${k.address}:${k.state}:${typeof k.status === "object" ? k.status?.state : k.status}`).join(",");
    if (now === this.seen) return;
    const first = this.seen === null;
    this.seen = now;
    if (first || this.soon) return;
    this.soon = setTimeout(() => { this.soon = null; void this.tick(true); }, 2000);
  }

  /** The hook asks a chat only while its flag is fresh (ask-hook.sh: 15 s): a page showing a local Claude agent's chat
   *  keeps it so. */
  private flags() {
    const now = new Date();
    for (const a of new Set(this.watched())) {
      const t: any = this.hub.terminals.get(a);
      if (!t || !/^([\w.-]+\/)?[\w.-]+$/.test(a) || t.state !== "live") continue;
      if ((t.status?.app ?? t.foreground?.name) !== "claude" && t.status?.app !== "claude-code") continue;
      if (a.includes("/")) {
        // another machine's agent: its flag there, every 8 s at most
        const [m, id] = a.split("/");
        if (Date.now() - (this.flagged.get(a) ?? 0) < 8000) continue;
        this.flagged.set(a, Date.now());
        void this.hub.call("machine.exec", { on: m, argv: ["sh", "-c", 'd="${HERDR_APP_HOME:-$HOME/.config/herdr-app}/data/chat-asks/open"; mkdir -p "$d" && touch "$d/$1"', "sh", id], timeout: 10 }, 15_000).catch(() => {});
        continue;
      }
      try {
        const f = writable(join(asksDir(), a));
        mkdirSync(asksDir(), { recursive: true });
        if (existsSync(f)) utimesSync(f, now, now); else writeFileSync(f, "");
      } catch {}
    }
  }
}
