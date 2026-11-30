"""The Assistant gets its project's vision in its instructions (dmalis/shepherdr#620, on the Project vision plugin, #581).

A Claude Code Assistant on a project with a vision starts with Claude Code's documented
`--append-system-prompt-file <file>` (https://code.claude.com/docs/en/cli-reference, "System prompt flags": all of them
work in interactive sessions too), so the text is part of its session's instructions: it survives compaction and has no
hook cap, whatever its length up to vision.CAP. Its session note then carries no vision text, only a line when the file
changed since this session started (session_part).

- **Only the path is in the argv** (hc labels, Settings' launch lines show it): the file is a fresh copy Shepherdr
  writes in its own store at each start, resume included (FILES, named by the project's folder and the text's sha, so a
  session's argv says which copy it started with), never in ~/.claude or the project.
- **A resumed conversation** keeps the system prompt recorded on its first request until it is compacted (the CLI
  reference, "System prompt flags in resumed conversations"); its documented `--system-prompt-snapshot off` rebuilds it
  on every request instead. A resume passes it only when the copy differs from the one the conversation started with
  (the old argv's), and only where the installed Claude Code has the flag.
- **Every start of an Assistant goes through with_vision**: the service's fresh start and restart.sh by the sh line
  ASSISTANT_SH (core/vision-start.js, the same line; test_vision_start keeps them equal), herdr-task's own restart
  (revive.restart_assistant) by the call. An earlier start's flag (kept by the restart parsers with its value) is
  replaced, or dropped when the plugin is off, the project has no vision any more, or the CLI lacks the flag.
- **Codex:** its documented config has no additive instructions file (`developer_instructions` takes the text inline,
  which would put it in the argv; `model_instructions_file` replaces Codex's own), so a Codex Assistant keeps the
  session note and its command.

Documented start flags only: no agent config file is written, nothing is typed into a running agent, and a running
Assistant is never restarted for this (AGENTS.md, "Nothing that risks a ban")."""

import glob
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import time

from .base import STORE

FLAG = "--append-system-prompt-file"
SNAPSHOT = "--system-prompt-snapshot"
RESUMES = ("--resume", "-r", "--continue", "-c")
FILES = os.path.join(STORE, ".vision", "assistant")
KEEP_S = 30 * 86400   # an older copy of a project's vision is removed after this long (a session that started on it has
#                       compacted or ended by then; a start writes its own copy again)
# the start's sh line, after MCP_WRAP (core/vision-start.js VISION_START, service/restart.sh): "$@" is the agent's argv
ASSISTANT_SH = 'v=$(herdr-task _assistant-vision -- "$@" 2>/dev/null) && [ -n "$v" ] && eval "set -- $v";'


def agent_at(argv):
    """Where the agent's own word (claude, codex) is in argv, or -1 (as core/agents.js agentAt)."""
    for i, a in enumerate(argv):
        if (i == 0 or not str(a).startswith("-")) and os.path.basename(str(a)) in ("claude", "codex"):
            return i
    return -1


_help = {}


def help_of(prog):
    """`<prog> --help`'s text, once per program file (its path, size and time), or ""."""
    # where agent CLIs install, after this PATH (core/clean-env.js AGENT_PATH): Settings asks from the service's
    where = os.pathsep.join([os.environ.get("PATH", ""), os.path.expanduser("~/.local/bin"), "/opt/homebrew/bin", "/usr/local/bin"])
    path = shutil.which(prog, path=where) if os.sep not in prog else prog
    if not path:
        return ""
    try:
        st = os.stat(path)
        key = (os.path.realpath(path), st.st_size, int(st.st_mtime))
    except OSError:
        return ""
    if key not in _help:
        try:
            r = subprocess.run([path, "--help"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                               universal_newlines=True, timeout=10)
            _help[key] = r.stdout or ""
        except (OSError, subprocess.SubprocessError):
            _help[key] = ""
    return _help[key]


def supports(prog="claude"):
    """(file flag, snapshot flag): what the installed Claude Code's --help names (it lists the file form as
    `--append-system-prompt[-file]` in --bare's words, or the flag itself)."""
    h = help_of(prog)
    return (FLAG in h or "--append-system-prompt[-file]" in h), SNAPSHOT in h


def is_ours(p):
    try:
        return os.path.dirname(os.path.realpath(str(p))) == os.path.realpath(FILES)
    except (OSError, ValueError):
        return False


def ours_in(argv):
    """The path of our copy an argv passes, or None."""
    for i, a in enumerate(argv):
        a = str(a)
        if a == FLAG and i + 1 < len(argv) and is_ours(argv[i + 1]):
            return str(argv[i + 1])
        if a.startswith(FLAG + "=") and is_ours(a[len(FLAG) + 1:]):
            return a[len(FLAG) + 1:]
    return None


def sha_of(path):
    """The text's sha our copy's name says (<folder hash>-<sha>.md), or None."""
    m = re.match(r"^[0-9a-f]{12}-([0-9a-f]{16})\.md$", os.path.basename(str(path or "")))
    return m.group(1) if m else None


def without_ours(argv):
    """argv without our flag and its value, and the snapshot flag we put right after it."""
    out, i = [], 0
    argv = [str(a) for a in argv]
    while i < len(argv):
        a = argv[i]
        n = 0
        if a == FLAG and i + 1 < len(argv) and is_ours(argv[i + 1]):
            n = 2
        elif a.startswith(FLAG + "=") and is_ours(a[len(FLAG) + 1:]):
            n = 1
        if n:
            i += n
            if i + 1 < len(argv) and argv[i] == SNAPSHOT and argv[i + 1] == "off":
                i += 2
            elif i < len(argv) and argv[i] == f"{SNAPSHOT}=off":
                i += 1
            continue
        out.append(a)
        i += 1
    return out


def folder_of(cwd):
    from .store import locate
    try:
        return locate(cwd)["folder"]
    except Exception:  # noqa: BLE001: a folder git can't read is its own project
        return os.path.realpath(cwd)


def copy_for(folder, text, sha):
    """Writes the fresh copy for folder's vision and returns its path; older copies of it past KEEP_S go."""
    key = hashlib.sha256(os.path.realpath(folder).encode("utf-8")).hexdigest()[:12]
    os.makedirs(FILES, mode=0o700, exist_ok=True)
    p = os.path.join(FILES, f"{key}-{sha}.md")
    tmp = f"{p}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, p)
    for old in glob.glob(os.path.join(FILES, f"{key}-*.md")):
        try:
            if old != p and time.time() - os.path.getmtime(old) > KEEP_S:
                os.remove(old)
        except OSError:
            pass
    return p


def wanted(folder, space=None):
    """(rel, text, sha) of the vision a Claude Code Assistant on folder gets in its instructions, or None: the plugin
    off, the project turned it off, no vision there, or one that can't be used."""
    from . import vision
    from types import SimpleNamespace
    if not vision.on() or not folder:
        return None
    rel, _ = vision.path_of(SimpleNamespace(loc={"folder": folder}), None, space)
    if rel is None:
        return None
    got = vision.read(folder, rel)
    return (rel, got["text"], got["sha"]) if got["state"] == "used" else None


def with_vision(argv, cwd, space=None):
    """An Assistant's argv as it starts in cwd: a Claude Code one with our flag and a fresh copy of its project's vision
    (and, resuming a conversation that started on another copy, the snapshot flag that makes it use this one); our flag
    from an earlier start dropped when nothing is to be given. Codex and anything else: as it was. Never raises."""
    argv = [str(a) for a in argv or []]
    try:
        at = agent_at(argv)
        if at < 0 or os.path.basename(argv[at]) != "claude":
            return argv
        was = ours_in(argv)
        out = without_ours(argv)
        rest = out[at + 1:]
        if any(a == FLAG or a.startswith(FLAG + "=") for a in rest):
            return out   # the person's own file: theirs stays, the note carries the vision
        file_ok, snap_ok = supports(out[at])
        folder = folder_of(cwd)
        want = wanted(folder, space) if file_ok else None
        if not want:
            return out
        _, text, sha = want
        p = copy_for(folder, text, sha)
        add = [FLAG, p]
        resuming = any(a in RESUMES or a.startswith("--resume=") for a in rest)
        own_snap = any(a == SNAPSHOT or a.startswith(SNAPSHOT + "=") for a in rest)
        if resuming and snap_ok and not own_snap and sha_of(was) != sha:
            add += [SNAPSHOT, "off"]
        return [*out[:at + 1], *add, *rest]
    except Exception:  # noqa: BLE001: the vision never stops an Assistant's start
        return argv


def assistant_agent(folder, space=None):
    """The agent a new Assistant on folder starts as, by Settings › Agents (Assistant): "claude" (the assistant
    template's own) or "codex"."""
    from .assistant_settings import layers, resolve
    from .settings import read_settings
    pick = resolve(layers(read_settings(), space, folder)).get("coordinator") or {}
    agent = pick.get("agent") or (os.path.basename(str(pick["argv"][0])) if pick.get("argv") else "claude")
    return "codex" if agent == "codex" else "claude"


def in_instructions(folder, space=None):
    """Whether a new Assistant on folder gets a used vision in its instructions: a Claude Code one whose installed CLI
    has the flag."""
    try:
        return assistant_agent(folder, space) == "claude" and supports("claude")[0]
    except Exception:  # noqa: BLE001: unknown is said as the note's way, never as instructions
        return False


def started_with(k):
    """The copy a running Assistant's session started with (its terminal's hc get): its path, or None."""
    for argv in ((k or {}).get("foreground") or {}).get("argv"), (k or {}).get("argv"):
        p = ours_in([str(a) for a in argv or []])
        if p:
            return p
    return None


def session_part(how, folder, rel, path):
    """The session note's vision part for an Assistant that has it in its instructions: how it uses visions, and one
    line when the project's file changed (or went) since its session started."""
    from . import vision
    now = vision.read(folder, rel) if rel else {"state": "off"}
    q = shlex.quote(folder)
    if now["state"] == "used" and now["sha"] == sha_of(path):
        return how + f" This space's project vision ({rel}) is in your instructions, as it was when this session started."
    if now["state"] == "used":
        return (how + f" This space's project vision ({rel}) changed since this session started: your instructions have "
                f"the earlier copy. Run `herdr-task vision --folder {q}` to read the new one before you shape work here.")
    return (how + f" This space's project vision ({rel or vision.DEFAULT}) is {vision.WORDS.get(now['state'], now['state'])} "
            "now: the copy in your instructions is from this session's start.")


def cmd_assistant_vision(args):
    """`herdr-task _assistant-vision -- <argv>`: the argv an Assistant starts with here (with_vision), shell-quoted
    for ASSISTANT_SH's eval; nothing when it is unchanged."""
    words = list(args.words or [])
    if words[:1] == ["--"]:
        words = words[1:]
    out = with_vision(words, os.getcwd())
    if out != words:
        print(" ".join(shlex.quote(a) for a in out))
