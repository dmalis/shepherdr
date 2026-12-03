// dmalis/shepherdr#670: an Assistant's question hook waits a day, given in its own launch --settings only.
import { expect, test } from "bun:test";
import { ASK_WAIT_COMMAND, CLAUDE_ASK_WAIT, withAskWait } from "./ask-wait.js";
import { argvFor } from "./agents.js";

const ours = { hooks: [{ type: "command", command: ASK_WAIT_COMMAND, timeout: CLAUDE_ASK_WAIT }] };

test("added once, beside what the launch's settings already have; an older copy is replaced", () => {
  const mine = { hooks: [{ type: "command", command: "my-own-hook", timeout: 5 }] };
  const once = withAskWait({ fastMode: true, hooks: { PermissionRequest: [mine], Stop: [] } });
  expect(once).toEqual({ fastMode: true, hooks: { PermissionRequest: [mine, ours], Stop: [] } });
  const old = { hooks: [{ type: "command", command: ASK_WAIT_COMMAND, timeout: 1800 }] };
  expect(withAskWait({ hooks: { PermissionRequest: [old] } }).hooks.PermissionRequest).toEqual([ours]);
  expect(withAskWait(once)).toEqual(once);
});

test("a Claude Assistant's start carries it; Codex's never does (its own hook stays 30 minutes)", () => {
  const claude = argvFor({ agent: "claude", model: "opus" }, { agent: null, argv: [] }).argv;
  expect(JSON.parse(claude[claude.indexOf("--settings") + 1]).hooks.PermissionRequest).toEqual([ours]);
  expect(argvFor({ agent: "codex", model: "gpt-6-sol" }, { agent: null, argv: [] }).argv.join(" ")).not.toContain("ask-hook");
  // the hook finds its own copy by this mark, and steps aside for it (hooks/ask-hook.sh)
  expect(ASK_WAIT_COMMAND.startsWith("SHEPHERDR_ASK_CHAINED=1 ")).toBe(true);
});

// dmalis/shepherdr#847: a PermissionRequest hook switches off the developer's CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS:
// Full access asks only its questions, through a PreToolUse hook on that one tool (launch.py ask_hooks, the same rule)
const question = { matcher: "AskUserQuestion", hooks: ours.hooks };

test("Full access carries only its question tool's hook, the person's own hooks kept", () => {
  const mine = { hooks: [{ type: "command", command: "my-own-hook", timeout: 5 }] };
  const full = withAskWait({ hooks: { PermissionRequest: [ours], PreToolUse: [mine], Stop: [] } }, true);
  expect(full).toEqual({ hooks: { PreToolUse: [mine, question], Stop: [] } });
  expect(withAskWait(full, true)).toEqual(full);
  // back from Full access: its question hook goes, the PermissionRequest one comes back
  expect(withAskWait(full)).toEqual({ hooks: { PermissionRequest: [ours], PreToolUse: [mine], Stop: [] } });
});

test("an Assistant's start carries the hook its mode wants", () => {
  const settingsOf = (argv) => JSON.parse(argv[argv.indexOf("--settings") + 1]);
  for (const perm of ["manual", "auto", "acceptEdits", "plan", "bypassPermissions"]) {
    const { hooks } = settingsOf(argvFor({ agent: "claude", model: "opus", perm }, { agent: null, argv: [] }).argv);
    if (perm === "bypassPermissions") expect(hooks).toEqual({ PreToolUse: [question] });
    else expect(hooks).toEqual({ PermissionRequest: [ours] });
  }
});
