"""The Assistant gets its project's vision in its instructions (dmalis/shepherdr#620, on the Project vision plugin, #581).

A Claude Code Assistant on a project with a vision starts with Claude Code's documented
`--append-system-prompt-file <file>` (https://code.claude.com/docs/en/cli-reference, "System prompt flags": all of them
work in interactive sessions too), so the text is part of its session's instructions: it survives compaction and has no
hook cap, whatever its length up to vision.CAP. Its session note then carries no vision text, only a line when the file
changed since this session started (session_part).

- **Only the path is in the argv** (hc labels, Settings' launch lines show it): the file is a fresh copy Shepherdr
  writes in its own store at each start, resume included (FILES, named by the project's folder and the text's sha, so a
  session's argv says which copy it started with), never in ~/.claude or the project.
- **A resumed conversation** keeps the system prompt recorded on its first request until it is compacted or starts
  fresh (the CLI reference, "System prompt flags in resumed conversations"): a resume gets a fresh copy by the same
  flag, which a later compaction takes up, and its session note says to read the current file (session_part). A stock
  start of the assistant template gets a one-off copy that runs the same line (stock_start).
- **Every start of an Assistant goes through with_vision**: the service's fresh start and restart.sh by the sh line
  ASSISTANT_SH (core/vision-start.js, the same line; test_vision_start keeps them equal), shepherdr-task's own restart
  (revive.restart_assistant) by the call. An earlier start's flag (kept by the restart parsers with its value) is
  replaced, or dropped when the plugin is off, the project has no vision any more, or the CLI lacks the flag.
- **Codex:** its documented config has no additive instructions file (`developer_instructions` takes the text inline,
  which would put it in the argv; `model_instructions_file` replaces Codex's own), so a Codex Assistant keeps the
  session note and its command.

Documented start flags only: no agent config file is written, nothing is typed into a running agent, and a running
Assistant is never restarted for this (AGENTS.md, "Nothing that risks a ban")."""

import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from types import SimpleNamespace

from . import durable
from .base import STORE
from . import vision

FLAG = "--append-system-prompt-file"
RESUMES = ("--resume", "-r", "--continue", "-c")
FILES = os.path.join(STORE, ".vision", "assistant")
KEEP_S = 30 * 86400   # an older copy of a project's vision is removed after this long (a session that started on it has
#                       compacted or ended by then; a start writes its own copy again)
# the start's sh line, after MCP_WRAP (core/vision-start.js VISION_START, service/restart.sh): "$@" is the agent's argv
ASSISTANT_SH = 'v=$(shepherdr-task _assistant-vision -- "$@" 2>/dev/null) && [ -n "$v" ] && eval "set -- $v";'


def agent_at(argv):
    """Where the agent's own word (claude, codex) is in argv, or -1 (as core/agents.js agentAt)."""
    for i, a in enumerate(argv):
        if (i == 0 or not str(a).startswith("-")) and os.path.basename(str(a)) in ("claude", "codex"):
            return i
    return -1


def installed(prog):
    """prog's path (as given when it has a folder), or None: this PATH, then where agent CLIs install (core/clean-env.js
    AGENT_PATH; Settings asks from the service's PATH)."""
    if os.sep in prog:
        return prog
    where = os.pathsep.join([os.environ.get("PATH", ""), os.path.expanduser("~/.local/bin"), "/opt/homebrew/bin", "/usr/local/bin"])
    return shutil.which(prog, path=where)


_help = {}


def help_of(prog):
    """`<prog> --help`'s text, once per program file (its path, size and time), or ""."""
    path = installed(prog)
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
    """Whether the installed Claude Code's --help names our flag (it lists the file form as
    `--append-system-prompt[-file]` in --bare's words, or the flag itself)."""
    h = help_of(prog)
    return FLAG in h or "--append-system-prompt[-file]" in h


_version = {}


def version_of(prog="claude"):
    """The installed Claude Code's version as a tuple (`claude --version`: "2.1.332 (Claude Code)"), or None."""
    path = installed(prog)
    if not path:
        return None
    try:
        st = os.stat(path)
        key = (os.path.realpath(path), st.st_size, int(st.st_mtime))
    except OSError:
        return None
    if key not in _version:
        try:
            r = subprocess.run([path, "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               stdin=subprocess.DEVNULL, universal_newlines=True, timeout=10)
            m = re.match(r"\s*(\d+)\.(\d+)\.(\d+)", r.stdout or "")
            _version[key] = tuple(int(x) for x in m.groups()) if m else None
        except (OSError, subprocess.SubprocessError):
            _version[key] = None
    return _version[key]


# The CLI reference names `--append-system-prompt` with `--append-system-prompt-file` together only from this version
# ("System prompt flags"): an older one keeps an Assistant command that has the text flag as it was (the note's way).
BOTH_APPEND = (2, 1, 283)


def sha_of(path):
    """The text's sha our copy's name says (<folder hash>-<sha>.md), or None."""
    m = re.match(r"^[0-9a-f]{12}-([0-9a-f]{16})\.md$", os.path.basename(str(path or "")))
    return m.group(1) if m else None


def is_ours(p):
    """Whether p is a copy Shepherdr writes: a file in its store (FILES) by our copies' name."""
    try:
        return bool(sha_of(p)) and os.path.dirname(os.path.realpath(str(p))) == os.path.realpath(FILES)
    except (OSError, ValueError):
        return False


def ours_in(argv):
    """The path of our copy an argv passes (our flag, then one of our copies' paths, as two words: the pair Shepherdr
    writes), or None."""
    for i, a in enumerate(argv):
        if str(a) == FLAG and i + 1 < len(argv) and is_ours(argv[i + 1]):
            return str(argv[i + 1])
    return None


def key_of(folder):
    return hashlib.sha256(os.path.realpath(folder).encode("utf-8")).hexdigest()[:12]


def without_ours(argv):
    """argv without the pair Shepherdr supplied (our flag and one of our copies' paths); every other word is the
    person's and stays, their own file flag included."""
    out, i = [], 0
    argv = [str(a) for a in argv]
    while i < len(argv):
        if argv[i] == FLAG and i + 1 < len(argv) and is_ours(argv[i + 1]):
            i += 2
        else:
            out.append(argv[i])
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
    key = key_of(folder)
    os.makedirs(FILES, mode=0o700, exist_ok=True)
    p = os.path.join(FILES, f"{key}-{sha}.md")
    tmp = f"{p}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    durable.move(tmp, p)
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
    if not vision.on() or not folder:
        return None
    rel, _ = vision.path_of(SimpleNamespace(loc={"folder": folder}), None, space)
    if rel is None:
        return None
    got = vision.read(folder, rel)
    return (rel, got["text"], got["sha"]) if got["state"] == "used" else None


def eligible(argv, at):
    """Whether this Claude Code argv (ours taken out) can take our flag: the installed CLI has it, the person passes no
    file of their own, and beside an `--append-system-prompt` only from BOTH_APPEND."""
    rest = argv[at + 1:]
    if any(a == FLAG or a.startswith(FLAG + "=") for a in rest):
        return False   # the person's own file: theirs stays, the note carries the vision
    if not supports(argv[at]):
        return False
    if any(a == "--append-system-prompt" or a.startswith("--append-system-prompt=") for a in rest):
        v = version_of(argv[at])
        return bool(v and v >= BOTH_APPEND)
    return True


def with_vision(argv, cwd, space=None):
    """An Assistant's argv as it starts in cwd: a Claude Code one with our flag and a fresh copy of its project's vision
    right after the agent's word; our flag from an earlier start (only its exact pair, without_ours) dropped when
    nothing is to be given, the installed CLI's --help doesn't list it, or its copy can't be written. Codex and anything
    else: as it was. Never raises."""
    argv = [str(a) for a in argv or []]
    out = argv
    try:
        at = agent_at(argv)
        if at < 0 or os.path.basename(argv[at]) != "claude":
            return argv
        out = without_ours(argv)
        want = wanted(folder_of(cwd), space) if eligible(out, at) else None
        if not want:
            return out
        try:
            p = copy_for(folder_of(cwd), want[1], want[2])
        except OSError:
            return out
        return [*out[:at + 1], FLAG, p, *out[at + 1:]]
    except Exception:  # noqa: BLE001: the vision never stops an Assistant's start
        return out


# The service's start line around an agent's command (core/clean-env.js AGENT_PATH and MCP_WRAP, wrappedCommand;
# test_vision_start keeps them equal): where agent CLIs and shepherdr-task install, and MCP Apps' wrap.
AGENT_PATH = 'PATH="${PATH:+$PATH:}$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin"; export PATH;'
MCP_WRAP = 'w=$(shepherdr-mcp --wrap -- "$@" 2>/dev/null) && [ -n "$w" ] && eval "set -- $w";'


def template_command(name):
    """(the template's text, its `command:` line's command without a leading exec, the end of its head), or None."""
    from .settings import template_file
    try:
        with open(template_file(name), encoding="utf-8") as f:
            src = f.read()
    except OSError:
        return None
    head = re.match(r"^---\n([\s\S]*?)\n---\n?", src)
    own = re.search(r"^command:[ \t]*(.+)$", head.group(1), re.M) if head else None
    return (src, re.sub(r"^exec\s+", "", own.group(1).strip()), head.end()) if own else None


def stock_start(name, cwd):
    """A stock Assistant start (`hc run <template> <message>`, revive's when it has no conversation to resume): the name
    of a one-off copy of the template whose command is the service's start line (service/spaces.ts execTemplate:
    the parent session's markers cleared, the agents' PATH, the guard, MCP Apps' wrap) with ASSISTANT_SH before it
    execs, and a function that removes it once started. The template itself (and a no-op) when its command isn't
    Claude Code's or the copy can't be written: that start keeps the session note's way."""
    from .guard import GUARD_SH
    from .launch import CLEAN_ENV
    from .settings import TEMPLATE_PREFIX, TEMPLATES, template_name
    try:
        got = template_command(name)
        if not got or os.path.basename(got[1].split()[0]) != "claude":
            return template_name(name), lambda: None
        src, own, end = got
        one = f"{TEMPLATE_PREFIX or 'shepherdr-'}{name}-{int(time.time() * 1000):x}"
        p = os.path.join(TEMPLATES, f"{one}.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(f"---\nname: {one}\ndescription: A one-off {name} start (shepherdr-task), removed after use.\n"
                    f"command: {CLEAN_ENV} {AGENT_PATH} {GUARD_SH} set -- {own}; {MCP_WRAP} {ASSISTANT_SH} exec \"$@\"\n"
                    f"---\n{src[end:]}")
    except (OSError, IndexError):
        return template_name(name), lambda: None

    def done():
        try:
            os.remove(p)
        except OSError:
            pass
    return one, done


PICKS_ENV = "SHEPHERDR_CHAT_PICKS"   # the service's look passes them ({space: agent}, service/vision.ts chatPicks)


def start_argv(folder, space=None):
    """The argv a new Assistant on folder in space starts with, as the service's start picks it (service/spaces.ts
    execTemplate, with service/main.ts assistantPick): the agent picked in the space's chat before its first message,
    as the service passes its picks to its look (PICKS_ENV, from its own "shepherdr" document: service/store.ts), else
    pick_argv. None when that pick isn't known here for sure: no picks passed (a look on another machine, or not from
    the service), or no space."""
    if not space or PICKS_ENV not in os.environ:
        return None
    try:
        chat = (json.loads(os.environ[PICKS_ENV]) or {}).get(str(space))
    except (ValueError, AttributeError):
        return None
    return pick_argv(folder, space, chat if chat in ("claude", "codex") else None)


def pick_argv(folder, space=None, chat=None):
    """The argv of chat's agent, else Settings › Agents' pick for the Assistant, when its agent is installed; else the
    assistant template's own command."""
    from .assistant_settings import layers, resolve
    from .settings import read_settings
    pick = {"agent": chat} if chat else resolve(layers(read_settings(), space, folder)).get("coordinator") or {}
    if pick.get("argv"):
        return [str(a) for a in pick["argv"]]
    if pick.get("agent") in ("claude", "codex") and installed(pick["agent"]):
        return [pick["agent"]]
    got = template_command("assistant")
    try:
        return shlex.split(got[1]) if got else ["claude"]
    except ValueError:
        return ["claude"]


def takes_flag(argv):
    """Whether an Assistant that starts with argv gets a used vision in its instructions: Claude Code that can take our
    flag (eligible), as with_vision decides at its start."""
    try:
        argv = without_ours(argv)
        at = agent_at(argv)
        return at >= 0 and os.path.basename(argv[at]) == "claude" and eligible(argv, at)
    except Exception:  # noqa: BLE001: unknown is said as the note's way, never as instructions
        return False


def started_with(k):
    """(the copy a running Assistant's session started with, by its terminal's hc get, or None; whether that copy is
    surely the one its prompt uses: a fresh conversation, not a resume, which keeps the prompt it recorded first). The
    agent's own argv (foreground) when hc has it: the terminal's launch line still has the words before ASSISTANT_SH
    changed them."""
    fg = ((k or {}).get("foreground") or {}).get("argv")
    argv = [str(a) for a in (fg if fg else (k or {}).get("argv")) or []]
    p = ours_in(argv)
    if not p:
        return None, False
    args = argv[agent_at(argv) + 1:]
    args = args[:args.index("--")] if "--" in args else args   # after `--`, words are its first message
    return p, not any(a in RESUMES or a.startswith("--resume=") for a in args)


# The note's how-to when this space's project vision is already in the Assistant's instructions: vision.HOW without
# "read it before you shape work", which here would have it read again what it has (other projects still by command).
HOW_GIVEN = ("Project visions (Shepherdr's Project vision plugin): this space's project vision is in your instructions "
             "(below says whether it changed since); for another project, read its vision before you shape work there "
             "(`shepherdr-task vision --folder <its folder>` prints it, or nothing when it has none). Answer workers' "
             "questions from it (`shepherdr-task vision <task> --folder <folder>`: the copy that task started with). It is "
             "direction, not a rule: the person's words always win. When an ask doesn't fit it, say so in one line and "
             "offer to update the vision; never block or delay the work for it, and never change the file without the "
             "person's yes.")


def session_part(how, folder, rel, path, sure=True):
    """The session note's vision part for an Assistant that has it in its instructions: how it uses visions, and one
    line when the project's file changed (or went) since its session started, or (not sure: a resumed conversation that
    may reuse the prompt it recorded first) the command to read the current one."""
    now = vision.read(folder, rel) if rel else {"state": "off"}
    q = shlex.quote(folder)
    if now["state"] == "used" and now["sha"] == sha_of(path) and sure:
        return HOW_GIVEN + f" This space's project vision ({rel}) is in your instructions, as it was when this session started."
    if now["state"] == "used" and now["sha"] == sha_of(path):
        return (how + f" This space's project vision ({rel}) is in your instructions, but this resumed conversation may "
                f"use an earlier copy it recorded. Run `shepherdr-task vision --folder {q}` to read the current one before "
                "you shape work here.")
    if now["state"] == "used":
        return (how + f" This space's project vision ({rel}) changed since this session started: your instructions have "
                f"the earlier copy. Run `shepherdr-task vision --folder {q}` to read the new one before you shape work here.")
    return (how + f" This space's project vision ({rel or vision.DEFAULT}) is {vision.WORDS.get(now['state'], now['state'])} "
            "now: the copy in your instructions is from this session's start.")


def cmd_assistant_vision(args):
    """`shepherdr-task _assistant-vision -- <argv>`: the argv an Assistant starts with here (with_vision, its question
    hook's day: launch.assistant_ask_wait, and what chats start without: starts_without.apply), shell-quoted for
    ASSISTANT_SH's eval; nothing when it is unchanged."""
    words = list(args.words or [])
    if words[:1] == ["--"]:
        words = words[1:]
    from . import starts_without
    from .launch import assistant_ask_wait
    cwd = os.getcwd()
    out = assistant_ask_wait(with_vision(words, cwd))   # dmalis/shepherdr#670: its question hook's day
    out = starts_without.apply(out, "chat", SimpleNamespace(loc={"folder": folder_of(cwd)}), None, cwd)   # dmalis/shepherdr#1147
    if out != words:
        print(" ".join(shlex.quote(a) for a in out))
