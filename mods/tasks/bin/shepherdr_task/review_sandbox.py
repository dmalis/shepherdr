"""A Codex reviewer's sandbox: read everything, write only its task's own temp folder (dmalis/shepherdr#250).

A read-only Codex sandbox refuses every write, /tmp and $TMPDIR included, so a reviewer could never run a test that
makes a temporary file (pytest's tmp_path, Python's tempfile, bun's tests): "No usable temporary directory found".
Workspace-write would let it change the worktree. Like a CI runner's read-only checkout with a writable RUNNER_TEMP,
the reviewer gets a Codex permission profile instead, given on its command line with Codex's documented `-c`
overrides (learn.chatgpt.com/codex/permissions: `default_permissions`, `[permissions.<name>.filesystem]`, `:root`,
an absolute path), so nothing in ~/.codex changes:

  :root        read: it reads what it read before.
  the folder   write: its task's own temp folder (task_tmp.py), by its path, as shepherdr-task names it, never the
               worker's $TMPDIR as such. Only a folder Shepherdr names (task_tmp.roots(), task_tmp.NAME) that neither
               holds nor sits in the task's folder gets one; otherwise the line stays `--sandbox read-only`.
               The worktree, its .git, /tmp, the home and every other folder stay read-only; the network stays off.
               A folder that's missing, or a $TMPDIR elsewhere, leaves it read-only (seen in `codex sandbox`).

The profile replaces `--sandbox read-only`, never joins it: Codex's flag wins over a profile (seen with 0.172.0's
TUI: the profile was then ignored), and its docs say not to combine `default_permissions` with `sandbox_mode`. A Codex
too old for profiles never runs it: `--no-daemon`, which the line starts with, came later (0.160.0 has both, 0.150.0
neither), and Shepherdr already refuses a Codex without it (settings.codex_too_old).

dmalis/shepherdr#480: a throwaway server on 127.0.0.1 for its browser checks. With the network off, Codex's sandbox
refuses every socket, loopback too. The profile turns its network on behind Codex's own network proxy with no domain
allowed (`features.network_proxy`, `permissions.<name>.network.enabled`; learn.chatgpt.com/codex/permissions: "If the
active proxy has no allowed domains, it blocks external destinations"). Seen with 0.172.0 on Linux: each command gets
a private network of its own, so a server and its client in one command talk over 127.0.0.1, while the internet, DNS and
the machine's own servers (the live Shepherdr's, herdr-core's) stay out of reach, and unix sockets stay refused. Codex
points HTTP clients at its proxy (HTTP_PROXY, no NO_PROXY), so a check of its own server says NO_PROXY=127.0.0.1.
The feature is experimental, and Codex ignores a feature it doesn't know, which would leave the network on with no
proxy: only a Codex whose `codex features list` names it gets these words (settings.codex_proxy); else none, and its
network stays off as before.

A Claude Code reviewer (dmalis/shepherdr#252, #455, #457): don't-ask mode refuses every command that isn't
pre-approved, and a Read outside its folder (the diff its worker leaves in the task's temp folder). It gets Claude
Code's own sandbox with the same shape, in one --settings (code.claude.com/docs/en/sandboxing, settings-reference):
commands in it run without asking (autoAllowBashIfSandboxed, which works in any mode but plan), may write only the
task's temp folder (filesystem.allowWrite; denyWrite on its folder, which the sandbox would let it write) and never run
outside it (allowUnsandboxedCommands false: don't-ask refuses the retry anyway). Its network is Claude's own proxy with
no domain allowed. A machine where the sandbox can't start runs none of that: don't-ask still refuses what it would
have asked (seen with 2.1.332 without bubblewrap). Ubuntu's AppArmor profile for bubblewrap stops its seccomp step
("nested userns is capability-restricted"), so there each command fails to start, as before nothing ran; turning
that step off (network.allowAllUnixSockets) would let a reviewer reach herdr-core's and the session bus's sockets, so
it stays on."""

import json
import os
import re

from . import task_tmp

PROFILE = "shepherdr-reviewer"
READ_ONLY = ["--sandbox", "read-only"]
SELECT = f'default_permissions="{PROFILE}"'
# its network on, behind Codex's proxy with no domain allowed: loopback within one command, nothing outside
LOOPBACK = ["-c", "features.network_proxy=true", "-c", f"permissions.{PROFILE}.network.enabled=true"]
FILESYSTEM = re.compile(rf'permissions\.{re.escape(PROFILE)}\.filesystem=\{{":root"="read",("(?:[^"\\]|\\.)*")="write"\}}')


def _inside(a, b):
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def writable(path, folder=None):
    """The task temp folder a reviewer may write, or None: absolute, one Shepherdr names in its own root, and not
    holding nor inside the task's folder (its worktree)."""
    if not isinstance(path, str) or not os.path.isabs(path) or not task_tmp.NAME.match(os.path.basename(path)):
        return None
    real = os.path.realpath(path)
    if os.path.dirname(real) not in {os.path.realpath(r) for r in task_tmp.roots()}:
        return None
    if folder:
        f = os.path.realpath(os.path.expanduser(folder))
        if _inside(real, f) or _inside(f, real):
            return None
    return os.path.normpath(path)


def folder_of(s, task, folder=None):
    """The task's temp folder for its reviewer: the one recorded on it (a start's brief makes it first, launch.brief()),
    when writable(); None when there's none."""
    return writable(task.get("tmp"), folder)


def args(tmp, loopback=False):
    """The reviewer's sandbox words: the profile when it has a temp folder (with loopback, a Codex that has the network
    proxy: its own throwaway servers too), else read-only as before."""
    if not tmp:
        return list(READ_ONLY)
    return ["-c", f'permissions.{PROFILE}.filesystem={{":root"="read",{json.dumps(tmp)}="write"}}', "-c", SELECT,
            *(LOOPBACK if loopback else [])]


def as_read_only(cmd):
    """A Codex worker's allow-list (launch.helper_hc): a reviewer line with the profile, written as args() writes it
    for a folder writable() takes, as its read-only line; anything else as it is."""
    if cmd[:2] != ["codex", "--no-daemon"] or len(cmd) < 6 or cmd[2] != "-c" or cmd[4:6] != ["-c", SELECT]:
        return cmd
    m = FILESYSTEM.fullmatch(cmd[3])
    try:
        tmp = json.loads(m.group(1)) if m else None
    except ValueError:
        return cmd
    if not tmp or writable(tmp) != tmp or args(tmp) != cmd[2:6]:
        return cmd
    end = 6
    if cmd[6:10] == LOOPBACK:
        # its network on only behind a proxy this Codex really turns on (settings.codex_proxy), as reviewer_command
        from .settings import codex_proxy
        if not codex_proxy():
            return cmd
        end = 10
    return cmd[:2] + READ_ONLY + cmd[end:]


def claude_sandbox(tmp, folder):
    """A Claude Code reviewer's sandbox settings: its commands run without asking, write only its task's temp folder,
    never its own folder; None without a temp folder writable() takes (don't-ask refuses commands as before)."""
    tmp = writable(tmp, folder)
    if not tmp or not folder:
        return None
    return {"enabled": True, "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": False,
            "filesystem": {"allowWrite": [tmp], "denyWrite": [os.path.realpath(os.path.expanduser(folder))]}}


def claude_read(tmp):
    """The Read rule for its task's temp folder (the diff its worker leaves there), as Claude Code writes an absolute
    path (//path, code.claude.com/docs/en/permissions)."""
    return "--allowedTools=Read(/" + tmp.rstrip("/") + "/**)"


def claude_settings_ok(value, cwd=None):
    """A Codex worker's allow-list: a Claude reviewer's --settings exactly as settings.reviewer_command writes it, its
    speed and/or the sandbox for a temp folder writable() takes, never writing the folder it starts in (cwd)."""
    try:
        v = json.loads(value)
    except ValueError:
        return False
    if not isinstance(v, dict) or not v or set(v) - {"fastMode", "sandbox"}:
        return False
    if "fastMode" in v and not isinstance(v["fastMode"], bool):
        return False
    if "sandbox" not in v:
        return True
    try:
        tmp, deny = v["sandbox"]["filesystem"]["allowWrite"][0], v["sandbox"]["filesystem"]["denyWrite"][0]
    except (TypeError, KeyError, IndexError):
        return False
    here = os.path.realpath(cwd or os.getcwd())
    return isinstance(deny, str) and _inside(here, deny) and claude_sandbox(tmp, deny) == v["sandbox"]


def claude_read_ok(word_value):
    """A Codex worker's allow-list: claude_read()'s rule for a temp folder writable() takes."""
    m = re.fullmatch(r"Read\(/(/.+)/\*\*\)", word_value)
    return bool(m) and writable(m.group(1)) == m.group(1)
