// One service per machine. The lock is a Unix socket: while a service runs it answers there, so a second copy
// sees it and leaves; a socket file nobody answers on is left over from a crash and is taken over.
import { existsSync, unlinkSync } from "node:fs";
import { connect } from "node:net";

function answers(path: string): Promise<boolean> {
  return new Promise((resolve) => {
    const s = connect(path);
    const done = (ok: boolean) => { s.destroy(); resolve(ok); };
    s.once("connect", () => done(true));
    // a holder ends each connection at once, so in another process the reset often comes before "connect": someone
    // listened there all the same (nobody: ECONNREFUSED or ENOENT)
    s.once("error", (e: NodeJS.ErrnoException) => done(e.code === "ECONNRESET" || e.code === "EPIPE"));
    setTimeout(() => done(false), 1000);
  });
}

/** Why a lock socket couldn't be made, from Bun.listen's error. A sandbox that refuses unix sockets (Codex's seccomp,
 * a reviewer's) makes Bun throw with no code at all; every other failure carries its errno's code. */
export function whyNoSocket(e: unknown): string {
  const code = (e as { code?: unknown } | null)?.code;
  switch (code) {
    case undefined: case null: case "":
      return "unix sockets are refused here (a sandbox, like a Codex reviewer's, refuses them)";
    case "ENOENT": return "its folder doesn't exist";
    case "EACCES": case "EPERM": case "EROFS": return `it may not make a file in its folder (${code})`;
    case "EINVAL": case "ENAMETOOLONG": return `the path is too long for a unix socket (${code})`;
    default: return String(code);
  }
}

/** Holds the lock and returns a release function, or null when another service already holds it. Throws, saying
 * why, when the socket can't be made at all: that is no other copy running, and must never read as one. `shared`:
 * the lock's older names (paths.ts sharedSocks); a copy still answering on one counts as holding it too. */
export async function holdLock(path: string, shared: string[] = []): Promise<(() => void) | null> {
  if (existsSync(path)) {
    if (await answers(path)) return null;
    unlinkSync(path);
  }
  try {
    const server = Bun.listen({ unix: path, socket: { data() {}, open(s) { s.end(); } } });
    const release = () => { server.stop(true); try { unlinkSync(path); } catch {} };
    // checked once ours is held, so two new copies starting together can't both pass it
    for (const p of shared) if (p !== path && existsSync(p) && await answers(p)) { release(); return null; }
    return release;
  } catch (e) {
    // lost a race with another copy starting at the same moment
    if ((e as { code?: unknown } | null)?.code === "EADDRINUSE" || await answers(path)) return null;
    throw new Error(`Shepherdr's service can't make its lock socket at ${path}: ${whyNoSocket(e)}.`);
  }
}
