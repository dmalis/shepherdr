// dmalis/shepherdr#670: how long a Claude Code agent waits on Shepherdr's question hook, given at its launch only, in
// the --settings it starts with (Claude Code's documented per-hook `timeout`, in seconds), never by changing the
// person's own Claude settings files. Its settings file's copy of the hook (installed with its 30 minutes) steps aside
// for an agent started with this one (hooks/ask-hook.sh), so the question keeps its card for a day. Task workers get
// theirs from shepherdr-task (launch.py own_argv); this is the Assistant's (core/agents.js argvFor) and the same words
// shepherdr-task gives every Assistant start and resume (launch.py ASK_WAIT_COMMAND, assistant_ask_wait;
// test_install's AskHookTimeout pins both).

/** a day, as hooks/ask-hook.sh waits for Claude */
export const CLAUDE_ASK_WAIT = 86400;
/** the hook, run from Shepherdr's own install folder; SHEPHERDR_ASK_CHAINED=1 marks it as the launch's own copy */
export const ASK_WAIT_COMMAND = 'SHEPHERDR_ASK_CHAINED=1 sh "$HOME/.local/share/shepherdr/hooks/ask-hook.sh"';

/** A Claude launch's own settings with the hook added once (an older copy of it given the day). */
export function withAskWait(settings = {}) {
  const hooks = settings.hooks && typeof settings.hooks === "object" ? { ...settings.hooks } : {};
  const ours = (h) => h && typeof h === "object" && String(h.command ?? "").includes("SHEPHERDR_ASK_CHAINED=1 ");
  const asks = (Array.isArray(hooks.PermissionRequest) ? hooks.PermissionRequest : [])
    .filter((e) => !(e && Array.isArray(e.hooks) && e.hooks.some(ours)));
  asks.push({ hooks: [{ type: "command", command: ASK_WAIT_COMMAND, timeout: CLAUDE_ASK_WAIT }] });
  return { ...settings, hooks: { ...hooks, PermissionRequest: asks } };
}
