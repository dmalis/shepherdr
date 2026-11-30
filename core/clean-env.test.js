import { expect, test } from "bun:test";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { AGENT_PATH, CLEAN_ENV, GUARD, cleanCommand } from "./clean-env.js";

// SHEP-86: an Assistant's one-off template command runs under sh -c in the holder's environment. Fake values only.
const parent = { PATH: process.env.PATH, CLAUDECODE: "1", CLAUDE_PID: "4242", CLAUDE_CODE_CHILD_SESSION: "1", CLAUDE_CODE_SESSION_ID: "fake-session",
  CLAUDE_CODE_MESSAGING_TOKEN: "fake-token", CLAUDE_CONFIG_DIR: "/tmp/fake-claude", CLAUDE_CODE_USE_BEDROCK: "1", FAKE_OTHER: "x" };

test("an Assistant's command runs without a parent Claude Code session's markers, keeping the person's config", () => {
  const r = Bun.spawnSync(["sh", "-c", cleanCommand("env")], { env: parent });
  const env = Object.fromEntries(r.stdout.toString().trim().split("\n").map((l) => [l.slice(0, l.indexOf("=")), l.slice(l.indexOf("=") + 1)]));
  for (const k of ["CLAUDECODE", "CLAUDE_PID", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_MESSAGING_TOKEN"]) expect(env[k]).toBeUndefined();
  expect([env.CLAUDE_CONFIG_DIR, env.CLAUDE_CODE_USE_BEDROCK, env.FAKE_OTHER]).toEqual(["/tmp/fake-claude", "1", "x"]);
});

test("the agent is exec'd once, whether the template's command had exec or not", () => {
  expect(cleanCommand("claude --model opus")).toBe(`${CLEAN_ENV} ${AGENT_PATH} ${GUARD} exec claude --model opus`);
  expect(cleanCommand("exec claude")).toBe(`${CLEAN_ENV} ${AGENT_PATH} ${GUARD} exec claude`);
});

// dmalis/shepherdr#247: the Assistant starts with the folder shepherdr-task names first on its PATH and the session it
// runs in to protect; a shepherdr-task that can't say (missing, or too old to know `_guard-dir`) starts it unguarded.
test("an Assistant starts guarded, and unguarded rather than not at all when shepherdr-task can't say where", () => {
  const home = mkdtempSync(`${tmpdir()}/clean-env-`);
  try {
    const bin = `${home}/.local/bin`, guard = `${home}/guard`;
    mkdirSync(bin, { recursive: true });
    mkdirSync(guard);
    writeFileSync(`${bin}/fake-agent`, '#!/bin/sh\necho "$PATH|${SHEPHERDR_GUARD_LIVE:-none}|${SHEPHERDR_GUARD_SESSION:-none}"\n', { mode: 0o755 });
    const start = () => Bun.spawnSync(["/bin/sh", "-c", cleanCommand("fake-agent")], { env: { HOME: home, PATH: "/usr/bin:/bin", HC_SESSION: "shepherdr" } });
    writeFileSync(`${bin}/shepherdr-task`, `#!/bin/sh\n[ "$1" = _guard-dir ] && echo ${guard}\n`, { mode: 0o755 });
    const [path, live, task] = start().stdout.toString().trim().split("|");
    expect([path.split(":")[0], live, task]).toEqual([guard, "shepherdr", "none"]);
    writeFileSync(`${bin}/shepherdr-task`, "#!/bin/sh\necho 'usage: shepherdr-task' >&2; exit 2\n", { mode: 0o755 });
    const r = start();
    expect([r.exitCode, r.stdout.toString().trim()]).toEqual([0, `/usr/bin:/bin:${bin}:/opt/homebrew/bin:/usr/local/bin|none|none`]);
  } finally { rmSync(home, { recursive: true, force: true }); }
});

test("a holder started over ssh (PATH only /usr/bin:/bin) still finds an agent in ~/.local/bin (GitHub #839)", () => {
  const home = mkdtempSync(`${tmpdir()}/clean-env-`);
  try {
    mkdirSync(`${home}/.local/bin`, { recursive: true });
    writeFileSync(`${home}/.local/bin/fake-agent`, "#!/bin/sh\necho started \"$@\"\n", { mode: 0o755 });
    const r = Bun.spawnSync(["/bin/sh", "-c", cleanCommand("fake-agent --model opus")], { env: { HOME: home, PATH: "/usr/bin:/bin:/usr/sbin:/sbin" } });
    expect([r.exitCode, r.stdout.toString().trim()]).toEqual([0, "started --model opus"]);
    // the holder's own PATH comes first: an agent it already finds is the one that runs
    const own = `${home}/own`;
    mkdirSync(own);
    writeFileSync(`${own}/fake-agent`, "#!/bin/sh\necho own\n", { mode: 0o755 });
    expect(Bun.spawnSync(["/bin/sh", "-c", cleanCommand("fake-agent")], { env: { HOME: home, PATH: `${own}:/usr/bin:/bin` } }).stdout.toString().trim()).toBe("own");
  } finally { rmSync(home, { recursive: true, force: true }); }
});
