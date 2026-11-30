// dmalis/shepherdr#620: a Claude Code Assistant starts with its project's vision in its instructions, by Claude Code's
// documented `--append-system-prompt-file` (a fresh copy shepherdr-task writes in its own store at each start, so only its
// path is in the argv). Run after MCP_WRAP (core/clean-env.js), with the agent's argv in "$@": shepherdr-task on the
// Assistant's own machine prints the argv to start with (mods/tasks/bin/shepherdr_task/vision_start.py, ASSISTANT_SH: the
// same line, and service/restart.sh's; test/test_vision_start.py keeps them equal). No shepherdr-task, one too old to know
// it, the plugin off, no vision or Codex: the command as it was.
export const VISION_START = 'v=$(shepherdr-task _assistant-vision -- "$@" 2>/dev/null) && [ -n "$v" ] && eval "set -- $v";';

const EXEC = ' exec "$@"';

/** An Assistant's start command (spaces.ts startCommand's: an agent's own, ending in `exec "$@"`) with VISION_START
 *  just before it execs; any other command as it was. */
export const withVision = (cmd) => (String(cmd).endsWith(EXEC) ? `${String(cmd).slice(0, -EXEC.length)} ${VISION_START}${EXEC}` : String(cmd));
