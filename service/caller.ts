// Who called the service (dmalis/shepherdr#274): an agent, by its process family, or the person's app or own terminal.
// Every agent runs in a herdr-core terminal, so its processes descend from herdr-core (`herdr-core hold`, the terminal
// holder, or `herdr-core serve`). The token on 127.0.0.1 and a Tailscale header sent from this machine both reach the
// service over loopback; the process that opened that connection says whose call it is, whatever its environment
// says (herdr_task/caller.py looks the same way at herdr-task's own caller).
// - Linux: the kernel's socket table gives the caller side's inode, /proc/<pid>/fd who holds it, /proc/<pid>/stat its
//   parent and session.
// - macOS: netstat -anv (or lsof) names the pid (peer.ts), one `ps` listing its parents.
// A connection tailscaled opened (root: the person's browser on another device, through tailscale serve) is the app's.
// Read only; nothing here touches an agent's login, files or interface.
import { readdirSync, readFileSync, readlinkSync, existsSync } from "node:fs";
import { basename } from "node:path";
import { darwinPids, lsofSockets } from "./peer.ts";
import { spawnSync } from "./spawn.ts";

export type Caller = { agent: boolean; via: "app" | "terminal" };
/** the app's own calls made inside the service (the voice session's actions) */
export const APP: Caller = { agent: false, via: "app" };

export type Proc = { ppid: number; sid: number | null; name: string };
const CORE = "herdr-core";
const DEPTH = 64;
const LOOP4 = "0100007F";
const LOOP6 = "0000000000000000FFFF00000100007F";
const hex = (n: number) => n.toString(16).toUpperCase().padStart(4, "0");
const PS = ["/bin/ps", "/usr/bin/ps"].find((p) => existsSync(p)) ?? "ps";
const LSOF = ["/usr/sbin/lsof", "/usr/bin/lsof", "/bin/lsof"].find((p) => existsSync(p)) ?? "lsof";

/** Whether pid's parent chain, or its session leader's, reaches a herdr-core process (pid itself not counted): true,
 *  false (the chain ends at init), or null when it can't be told (a process it can't read, a loop, a chain too long).
 *  As herdr_task/caller.py's core_root. */
export function inCore(pid: number, info: (pid: number) => Proc | null): boolean | null {
  const seen = new Set<number>();
  const chain = (p: number): boolean | null => {
    for (let i = 0; i < DEPTH; i++) {
      if (p <= 1) return false;
      if (seen.has(p)) return null;
      seen.add(p);
      const got = info(p);
      if (!got) return null;
      if (got.name === CORE) return true;
      p = got.ppid;
    }
    return null;
  };
  const me = info(pid);
  if (!me) return null;
  const up = chain(me.ppid);
  if (up !== false) return up;
  // a parent gone (its child handed to init or a subreaper) still leaves the terminal's shell as its session leader;
  // a session leader gone, or never a terminal's, is no agent's by family
  return !!me.sid && me.sid !== pid && chain(me.sid) === true;
}

/** Linux: a process's parent, session and argv[0]'s name, or null. */
function linuxProc(pid: number): Proc | null {
  try {
    const stat = readFileSync(`/proc/${pid}/stat`, "utf8");
    const argv0 = readFileSync(`/proc/${pid}/cmdline`).toString("utf8").split("\0")[0] ?? "";
    const rest = stat.slice(stat.lastIndexOf(")") + 2).split(" ");
    const ppid = Number(rest[1]), sid = Number(rest[3]);
    return Number.isInteger(ppid) ? { ppid, sid: Number.isInteger(sid) ? sid : null, name: basename(argv0) } : null;
  } catch { return null; }
}

/** `ps -axo pid=,ppid=,command=`'s lines as a table (macOS, or any system without /proc). */
export function psTable(text: string): Map<number, Proc> {
  const m = new Map<number, Proc>();
  for (const line of text.split("\n")) {
    const f = /^\s*(\d+)\s+(\d+)\s*(\S*)/.exec(line);
    if (f) m.set(Number(f[1]), { ppid: Number(f[2]), sid: null, name: basename(f[3] ?? "") });
  }
  return m;
}

/** Linux: the inode of the caller's side of 127.0.0.1:<port> -> 127.0.0.1:<service>, established, from the kernel's
 *  tables' text; null when none or more than one. */
export function callerInode(tables: string[], port: number, service: number): string | null {
  const found = new Set<string>();
  const ok = (a: string, p: number) => a === `${LOOP4}:${hex(p)}` || a === `${LOOP6}:${hex(p)}`;
  for (const text of tables) {
    for (const line of text.split("\n").slice(1)) {
      const f = line.trim().split(/\s+/);
      if (f.length < 10 || f[3] !== "01") continue;
      if (ok(f[1]!, port) && ok(f[2]!, service) && f[9] !== "0") found.add(f[9]!);
    }
  }
  return found.size === 1 ? [...found][0]! : null;
}

/** Linux: the pids holding socket inode (only this user's processes can be read: an agent's are). */
function linuxHolders(inode: string): number[] {
  const want = `socket:[${inode}]`, out: number[] = [];
  let pids: string[] = [];
  try { pids = readdirSync("/proc").filter((d) => /^\d+$/.test(d)); } catch { return out; }
  for (const p of pids) {
    let fds: string[] = [];
    try { fds = readdirSync(`/proc/${p}/fd`); } catch { continue; }
    for (const fd of fds) {
      try { if (readlinkSync(`/proc/${p}/fd/${fd}`) === want) { out.push(Number(p)); break; } } catch {}
    }
  }
  return out;
}

const run = (argv: string[]) => {
  try { return spawnSync(argv, { stdin: "ignore", stdout: "pipe", stderr: "ignore" }).stdout.toString(); } catch { return ""; }
};

/** The pids holding the caller's side of a loopback connection to the service, as far as this machine shows them. */
export function callerPids(port: number, service: number): number[] {
  if (process.platform === "linux") {
    const tables = ["/proc/net/tcp", "/proc/net/tcp6"].map((t) => { try { return readFileSync(t, "utf8"); } catch { return ""; } });
    const inode = callerInode(tables, port, service);
    return inode ? linuxHolders(inode).filter((p) => p !== process.pid) : [];
  }
  if (process.platform === "darwin") {
    const pids = darwinPids(port, service);
    if (pids.length) return pids;
    return lsofSockets(run([LSOF, "-nP", `-iTCP@127.0.0.1:${port}`, "-sTCP:ESTABLISHED", "-Fpun"]))
      .filter(([pid, , n]) => pid !== process.pid && n === `127.0.0.1:${port}->127.0.0.1:${service}`).map(([pid]) => pid);
  }
  return [];
}

/** Whether any of pids runs in a herdr-core terminal: true, false, or null when one can't be told. */
export function fromAgent(pids: number[]): boolean | null {
  const linux = process.platform === "linux" && existsSync("/proc/self");
  const table = linux ? null : psTable(run([PS, "-axo", "pid=,ppid=,command="]));
  const each = pids.map((p) => inCore(p, linux ? linuxProc : (x) => table!.get(x) ?? null));
  return each.includes(true) ? true : each.includes(null) ? null : false;
}

/** Who made this request, after gate() let it in. An agent's when the process that opened the connection descends from
 *  herdr-core, or when that can't be told for a loopback request (no process found, or its family unreadable): the
 *  person's app runs where it can be. Via the tailnet with no process found here (tailscaled, root, opened it: the
 *  person's browser on another device), and every other request, it is the app's. look: the pid finder and family
 *  check (tests). */
export function callerOf(via: "tailnet" | "local", port: number | undefined, service: number,
  look: { pids: (port: number, service: number) => number[]; agent: (pids: number[]) => boolean | null } = { pids: callerPids, agent: fromAgent }): Caller {
  const pids = port ? look.pids(port, service) : [];
  if (!pids.length) return via === "tailnet" ? APP : { agent: true, via: "terminal" };
  return look.agent(pids) === false ? APP : { agent: true, via: "terminal" };
}
