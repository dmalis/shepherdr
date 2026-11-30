// dmalis/shepherdr#620: an Assistant's vision comes by Claude Code's --append-system-prompt-file; every restart and
// resume keeps the flag with its value (herdr-task then writes a fresh copy and replaces it: test/test_vision_start.py).
import { expect, test } from "bun:test";
import { chmodSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { argvFor, extraFlags, forkArgv, freshArgv, resumeArgv } from "./agents.js";
import { VISION_START, withVision } from "./vision-start.js";
import { MCP_WRAP, wrappedCommand } from "./clean-env.js";
import { startCommand } from "../service/spaces.ts";

const FILE = "/store/.vision/assistant/0123456789ab-0123456789abcdef.md";
const old = ["claude", "--append-system-prompt-file", FILE, "--system-prompt-snapshot", "off", "--model", "opus", "--resume", "abc", "first words"];

test("a restart keeps the file flag and its value together, and the snapshot switch with its value", () => {
  const { argv } = argvFor({ agent: "claude", model: "sonnet" }, { agent: "claude", argv: old, session: "abc" });
  const at = argv.indexOf("--append-system-prompt-file");
  expect(argv[at + 1]).toBe(FILE);
  expect(argv[argv.indexOf("--system-prompt-snapshot") + 1]).toBe("off");
  expect(argv).not.toContain("first words");
  expect(argv.slice(-2)).toEqual(["--resume", "abc"]);
});

test("a resume, a fresh start and a fork keep it too, and it is no extra flag of the person's", () => {
  for (const argv of [resumeArgv("claude", old, "def"), freshArgv("claude", old), forkArgv("claude", old, "abc")]) {
    expect(argv[argv.indexOf("--append-system-prompt-file") + 1]).toBe(FILE);
    expect(argv).not.toContain("first words");
  }
  expect(extraFlags("claude", old)).toEqual([]);
});

test("the start's sh line hands the argv to herdr-task and starts what it prints, or the argv as it was", () => {
  const dir = mkdtempSync(join(tmpdir(), "vision-start-"));
  try {
    // a fake herdr-task: the argv with a flag after its claude word, as vision_start.with_vision does
    writeFileSync(join(dir, "herdr-task"), `#!/bin/sh\n[ "$1" = _assistant-vision ] || exit 2\nshift 2\nw=$1; shift\nprintf "%s --append-system-prompt-file '/s/v 1.md'" "$w"; for a in "$@"; do printf " '%s'" "$a"; done\n`);
    chmodSync(join(dir, "herdr-task"), 0o755);
    const run = (path) => Bun.spawnSync(["sh", "-c", `set -- claude --model opus 'hi there'; ${VISION_START} printf '%s\\n' "$@"`], { env: { PATH: path } }).stdout.toString().trim().split("\n");
    expect(run(`${dir}:/usr/bin:/bin`)).toEqual(["claude", "--append-system-prompt-file", "/s/v 1.md", "--model", "opus", "hi there"]);
    expect(run("/usr/bin:/bin")).toEqual(["claude", "--model", "opus", "hi there"]);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("a fresh Assistant's command runs the line after the MCP wrap, just before it execs", () => {
  const cmd = withVision(startCommand("claude --model opus"));
  expect(cmd.endsWith(`; ${MCP_WRAP} ${VISION_START} exec "$@"`)).toBe(true);
  expect(cmd.replace(` ${VISION_START}`, "")).toBe(wrappedCommand("claude --model opus"));
  expect(startCommand("claude --model opus")).not.toContain("_assistant-vision");
  // a command that isn't an agent's own (no "$@" to hand over): as it was
  expect(withVision(startCommand("my-agent --x"))).toBe(startCommand("my-agent --x"));
});

test("it runs for real under sh: the agent starts with the argv herdr-task printed", () => {
  const dir = mkdtempSync(join(tmpdir(), "vision-start-"));
  try {
    writeFileSync(join(dir, "herdr-task"), `#!/bin/sh\n[ "$1" = _assistant-vision ] || exit 0\nprintf "claude --append-system-prompt-file /s/v.md --model opus"\n`);
    writeFileSync(join(dir, "claude"), `#!/bin/sh\nprintf '%s\\n' "$@"\n`);
    for (const f of ["herdr-task", "claude"]) chmodSync(join(dir, f), 0o755);
    const r = Bun.spawnSync(["sh", "-c", withVision(startCommand("claude --model opus"))], { env: { PATH: `${dir}:/usr/bin:/bin`, HOME: dir } });
    expect(r.stdout.toString().trim().split("\n")).toEqual(["--append-system-prompt-file", "/s/v.md", "--model", "opus"]);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
