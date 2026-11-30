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
  on every request instead. A resume passes it once the copy differs from the one the conversation recorded (the old
  argv's, or none), and from then on at every resume of that conversation (with_vision), only where the installed
  Claude Code has the flag. A stock start of the assistant template gets a one-off copy that runs the same line
  (stock_start).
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
import json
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
    """(file flag, snapshot flag): what the installed Claude Code's --help names (it lists the file form as
    `--append-system-prompt[-file]` in --bare's words, or the flag itself)."""
    h = help_of(prog)
    return (FLAG in h or "--append-system-prompt[-file]" in h), SNAPSHOT in h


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


def key_of(folder):
    return hashlib.sha256(os.path.realpath(folder).encode("utf-8")).hexdigest()[:12]


# What Shepherdr supplied, recorded in its own store: per conversation (its session id) whether it was started with a
# vision file of ours, and per launch (the argv it made, as a restart's record keeps it) where its snapshot switch is.
CONVERSATIONS = os.path.join(STORE, ".vision", "conversations")
LAUNCHES = os.path.join(STORE, ".vision", "launches")


def _write(p, data):
    try:
        os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
        tmp = f"{p}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, p)
    except OSError:
        pass


def _read(p):
    try:
        with open(p, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def _conversation(session):
    return os.path.join(CONVERSATIONS, f"{session}.json") if re.fullmatch(r"[A-Za-z0-9._-]{1,128}", str(session or "")) \
        and not str(session).startswith(".") else None


def had_file(session):
    """Whether the conversation `session` was started (or resumed) with a vision file Shepherdr supplied."""
    p = _conversation(session)
    return bool(p and (_read(p) or {}).get("file"))


def note_conversation(session, argv):
    """Records that the conversation `session` runs with a vision file Shepherdr supplied, when its agent's own argv
    names one (revive.record_of, each tick: a fresh start's id is known only once it runs)."""
    try:
        argv = [str(a) for a in argv or []]
        args = argv[agent_at(argv) + 1:]
        resumed = bool(session_in(args)) or any(a in RESUMES for a in args)
        # a resume keeps the prompt it recorded first unless its snapshot switch is off: our file isn't in that one
        if ours_in(argv) and (not resumed or snapshot_of(args) == "off"):
            mark_had(session)
    except Exception:  # noqa: BLE001: never costs the tick its other records
        pass


def mark_had(session):
    p = _conversation(session)
    if p and not had_file(session):
        _write(p, {"file": True, "at": int(time.time())})


def _launch(argv):
    """The launch record's file for this argv (revive.base_argv's words: what a restart's record keeps of it)."""
    from .revive import base_argv
    _, base = base_argv(argv)
    return os.path.join(LAUNCHES, hashlib.sha256(json.dumps(base).encode("utf-8")).hexdigest()[:32] + ".json") if base else None


def session_in(args):
    """The conversation id these agent arguments resume (`--resume <id>`), or None (a fresh one, or `--continue`)."""
    for i, a in enumerate(args):
        if a in ("--resume", "-r") and i + 1 < len(args) and not args[i + 1].startswith("-"):
            return args[i + 1]
        if a.startswith("--resume="):
            return a[len("--resume="):]
    return None


def without_our_switch(argv, at):
    """argv without the snapshot switch Shepherdr supplied to it (its launch record: this argv as Shepherdr made it, and
    the place of its switch); a switch it has no record of supplying is the person's own and stays."""
    rec = _read(_launch(argv) or "")
    i = at + rec["at"] if rec and isinstance(rec.get("at"), int) else -1
    return [*argv[:i], *argv[i + 2:]] if i > at and argv[i:i + 2] == [SNAPSHOT, "off"] else argv


def snapshot_of(args):
    """The snapshot switch these agent arguments set (the last one wins), or None."""
    v = None
    for i, a in enumerate(args):
        if a == SNAPSHOT:
            v = args[i + 1] if i + 1 < len(args) else None
        elif a.startswith(SNAPSHOT + "="):
            v = a[len(SNAPSHOT) + 1:]
    return v


def without_ours(argv):
    """argv without our flag and its value (a path in our store: never the person's)."""
    out, i = [], 0
    argv = [str(a) for a in argv]
    while i < len(argv):
        a = argv[i]
        if a == FLAG and i + 1 < len(argv) and is_ours(argv[i + 1]):
            i += 2
        elif a.startswith(FLAG + "=") and is_ours(a[len(FLAG) + 1:]):
            i += 1
        else:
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
    key = key_of(folder)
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


def eligible(argv, at):
    """Whether this Claude Code argv (ours taken out) can take our flag: the installed CLI has it, the person passes no
    file of their own, and beside an `--append-system-prompt` only from BOTH_APPEND."""
    rest = argv[at + 1:]
    if any(a == FLAG or a.startswith(FLAG + "=") for a in rest):
        return False   # the person's own file: theirs stays, the note carries the vision
    if not supports(argv[at])[0]:
        return False
    if any(a == "--append-system-prompt" or a.startswith("--append-system-prompt=") for a in rest):
        v = version_of(argv[at])
        return bool(v and v >= BOTH_APPEND)
    return True


def with_vision(argv, cwd, space=None):
    """An Assistant's argv as it starts in cwd: a Claude Code one with our flag and a fresh copy of its project's vision;
    our flag from an earlier start dropped when nothing is to be given (or its copy can't be written). Codex and
    anything else: as it was. Never raises.

    Shepherdr's own flags are worked out again at each start: the ones it supplied before (our flag by its path in our
    store, the snapshot switch by its launch record) come out, the person's own arguments are never touched, and only
    what the installed CLI's --help lists goes back in. A resumed conversation reuses the system prompt recorded on its
    first request until it is compacted, so a resume (`--resume <id>`) of a conversation whose prompt took a vision file
    of ours (had_file: recorded by the tick from its agent's own argv) passes `--system-prompt-snapshot off`, right after
    our flag or, with nothing to give now, right after the agent's word: the copy given now is the one used, and a
    switched-off or removed vision isn't brought back. Never for another conversation, and never beside a snapshot
    switch of the person's own; a resume without it keeps its first prompt, and its session note says so."""
    argv = [str(a) for a in argv or []]
    out = argv
    try:
        at = agent_at(argv)
        if at < 0 or os.path.basename(argv[at]) != "claude":
            return argv
        folder = folder_of(cwd)
        out = without_ours(without_our_switch(argv, at))
        rest = out[at + 1:]
        session = session_in(rest)
        keep_off = had_file(session) and snapshot_of(rest) is None and supports(out[at])[1]
        want = wanted(folder, space) if eligible(out, at) else None
        p = None
        if want:
            try:
                p = copy_for(folder, want[1], want[2])
            except OSError:
                p = None
        add = [FLAG, p] if p else []
        if keep_off:
            add += [SNAPSHOT, "off"]
        new = [*out[:at + 1], *add, *rest]
        if keep_off and _launch(new):
            _write(_launch(new), {"at": len(add) - 1, "session": session})   # the switch's place after the agent's word
        return new
    except Exception:  # noqa: BLE001: the vision never stops an Assistant's start
        return out


# The service's start line around an agent's command (core/clean-env.js AGENT_PATH and MCP_WRAP, wrappedCommand;
# test_vision_start keeps them equal): where agent CLIs and herdr-task install, and MCP Apps' wrap.
AGENT_PATH = 'PATH="${PATH:+$PATH:}$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin"; export PATH;'
MCP_WRAP = 'w=$(herdr-mcp --wrap -- "$@" 2>/dev/null) && [ -n "$w" ] && eval "set -- $w";'


def template_command(name):
    """(the template's text, its `command:` line's command without a leading exec, the end of its head), or None."""
    from .settings import TEMPLATES
    try:
        with open(os.path.join(TEMPLATES, f"{name}.md"), encoding="utf-8") as f:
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
    from .settings import TEMPLATES
    try:
        got = template_command(name)
        if not got or os.path.basename(got[1].split()[0]) != "claude":
            return name, lambda: None
        src, own, end = got
        one = f"herdr-{name}-{int(time.time() * 1000):x}"
        p = os.path.join(TEMPLATES, f"{one}.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(f"---\nname: {one}\ndescription: A one-off {name} start (herdr-task), removed after use.\n"
                    f"command: {CLEAN_ENV} {AGENT_PATH} {GUARD_SH} set -- {own}; {MCP_WRAP} {ASSISTANT_SH} exec \"$@\"\n"
                    f"---\n{src[end:]}")
    except (OSError, IndexError):
        return name, lambda: None

    def done():
        try:
            os.remove(p)
        except OSError:
            pass
    return one, done


CHOICE_KEY = "coordinator.choice"   # core/agents.js CHOICE_KEY: a space's chat pick in the service's own document
PICKS_ENV = "SHEPHERDR_CHAT_PICKS"   # the service's look passes them ({space: agent}, service/vision.ts)


def chat_pick(space):
    """The agent ("claude" or "codex") picked in space's chat before its first message (core/agents.js choiceOf): as
    the service passes them to its look (PICKS_ENV), else from its "shepherdr" document in herdr-core (service/store.ts
    DOC; here when this machine serves the web app); None: none."""
    if not space:
        return None
    try:
        if PICKS_ENV in os.environ:
            c = {"agent": (json.loads(os.environ[PICKS_ENV]) or {}).get(str(space))}
        else:
            from .base import SESSION
            path = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state"),
                                "herdr-core", SESSION, "docs.json")
            with open(path, encoding="utf-8") as f:
                c = ((((json.load(f).get("shepherdr") or {}).get("value") or {}).get(CHOICE_KEY)) or {}).get(str(space)) or {}
    except (OSError, ValueError, AttributeError):
        return None
    return c.get("agent") if isinstance(c, dict) and c.get("agent") in ("claude", "codex") else None


def start_argv(folder, space=None):
    """The argv a new Assistant on folder (in space) starts with, as the service's start picks it (service/spaces.ts
    execTemplate, with service/main.ts assistantPick): the agent picked in the space's chat before its first message
    (chat_pick), else Settings › Agents' pick for the Assistant, when its agent is installed; else the assistant
    template's own command."""
    from .assistant_settings import layers, resolve
    from .settings import read_settings
    chat = chat_pick(space)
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


def in_instructions(folder, space=None):
    """Whether a new Assistant on folder (in space) gets a used vision in its instructions: one that starts as Claude
    Code and can take our flag (eligible), as with_vision decides at its start."""
    try:
        argv = without_ours(start_argv(folder, space))
        at = agent_at(argv)
        return at >= 0 and os.path.basename(argv[at]) == "claude" and eligible(argv, at)
    except Exception:  # noqa: BLE001: unknown is said as the note's way, never as instructions
        return False


def started_with(k):
    """(the copy a running Assistant's session started with, by its terminal's hc get, or None; whether that copy is
    surely the one its prompt uses: a fresh conversation, or a resume with the snapshot switch off). The agent's own
    argv (foreground) when hc has it: the terminal's launch line still has the words before ASSISTANT_SH changed
    them."""
    fg = ((k or {}).get("foreground") or {}).get("argv")
    argv = [str(a) for a in (fg if fg else (k or {}).get("argv")) or []]
    p = ours_in(argv)
    if not p:
        return None, False
    args = argv[agent_at(argv) + 1:]
    resumed = any(a in RESUMES or a.startswith("--resume=") for a in args)
    return p, not resumed or snapshot_of(args) == "off"


# The note's how-to when this space's project vision is already in the Assistant's instructions: vision.HOW without
# "read it before you shape work", which here would have it read again what it has (other projects still by command).
HOW_GIVEN = ("Project visions (Shepherdr's Project vision plugin): this space's project vision is in your instructions "
             "(below says whether it changed since); for another project, read its vision before you shape work there "
             "(`herdr-task vision --folder <its folder>` prints it, or nothing when it has none). Answer workers' "
             "questions from it (`herdr-task vision <task> --folder <folder>`: the copy that task started with). It is "
             "direction, not a rule: the person's words always win. When an ask doesn't fit it, say so in one line and "
             "offer to update the vision; never block or delay the work for it, and never change the file without the "
             "person's yes.")


def session_part(how, folder, rel, path, sure=True):
    """The session note's vision part for an Assistant that has it in its instructions: how it uses visions, and one
    line when the project's file changed (or went) since its session started, or (not sure: a resumed conversation that
    may reuse the prompt it recorded first) the command to read the current one."""
    from . import vision
    now = vision.read(folder, rel) if rel else {"state": "off"}
    q = shlex.quote(folder)
    if now["state"] == "used" and now["sha"] == sha_of(path) and sure:
        return HOW_GIVEN + f" This space's project vision ({rel}) is in your instructions, as it was when this session started."
    if now["state"] == "used" and now["sha"] == sha_of(path):
        return (how + f" This space's project vision ({rel}) is in your instructions, but this resumed conversation may "
                f"use an earlier copy it recorded. Run `herdr-task vision --folder {q}` to read the current one before "
                "you shape work here.")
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
