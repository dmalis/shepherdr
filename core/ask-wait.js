// dmalis/shepherdr#670: how long a Claude Code agent waits on Shepherdr's question hook, given at its launch only, in
// the --settings it starts with (Claude Code's documented per-hook `timeout`, in seconds), never by changing the
// person's own Claude settings files, so the question keeps its card for a day. Task workers get theirs from
// shepherdr-task (launch.py own_argv); this is the Assistant's (core/agents.js argvFor) and the same words shepherdr-task
// gives every Assistant start and resume (launch.py ASK_WAIT_COMMAND, assistant_ask_wait; test_install's AskHookTimeout
// pins both).
// dmalis/shepherdr#847: Full access (bypass permissions) gets no PermissionRequest hook, which would switch off the
// developer's CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS, only a PreToolUse hook on the question tool, so its
// questions keep their card (launch.py ask_hooks, the same rule).

/** a day, as hooks/ask-hook.sh waits for Claude */
export const CLAUDE_ASK_WAIT = 86400;
/** the hook, run from Shepherdr's own install folder; SHEPHERDR_ASK_CHAINED=1 marks it as the launch's own copy */
export const ASK_WAIT_COMMAND = 'SHEPHERDR_ASK_CHAINED=1 sh "$HOME/.local/share/shepherdr/hooks/ask-hook.sh"';
/** the one tool a Full access launch's hook asks for: Claude Code's question tool */
export const QUESTION_TOOL = "AskUserQuestion";

/** A Claude launch's own settings with the hook added once (an older copy of it given the day); full: Full access. */
export function withAskWait(settings = {}, full = false) {
  const hooks = settings.hooks && typeof settings.hooks === "object" ? { ...settings.hooks } : {};
  const ours = (h) => h && typeof h === "object" && String(h.command ?? "").includes("SHEPHERDR_ASK_CHAINED=1 ");
  const others = (list) => (Array.isArray(list) ? list : []).filter((e) => !(e && Array.isArray(e.hooks) && e.hooks.some(ours)));
  const hook = { type: "command", command: ASK_WAIT_COMMAND, timeout: CLAUDE_ASK_WAIT };
  const asks = others(hooks.PermissionRequest), pre = others(hooks.PreToolUse);
  if (full) pre.push({ matcher: QUESTION_TOOL, hooks: [hook] });
  else asks.push({ hooks: [hook] });
  const out = { ...hooks, PermissionRequest: asks, PreToolUse: pre };
  if (!asks.length) delete out.PermissionRequest;
  if (!pre.length) delete out.PreToolUse;
  return { ...settings, hooks: out };
}
