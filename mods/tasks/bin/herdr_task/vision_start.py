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


def lead_snapshot(argv, at):
    """Whether the snapshot flag we keep for a resumed conversation sits right after the agent's word (where
    with_vision leaves it once our flag goes: a plugin switched off, a vision removed)."""
    return argv[at + 1:at + 3] == [SNAPSHOT, "off"] or argv[at + 1:at + 2] == [f"{SNAPSHOT}=off"]


def without_ours(argv):
    """argv without our flag and its value, and the snapshot flag we put right after it (or right after the agent's
    word: lead_snapshot)."""
    out, i = [], 0
    argv = [str(a) for a in argv]
    at = agent_at(argv)
    if at >= 0 and lead_snapshot(argv, at):
        argv = [*argv[:at + 1], *argv[at + (3 if argv[at + 1] == SNAPSHOT else 2):]]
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
    """An Assistant's argv as it starts in cwd: a Claude Code one with our flag and a fresh copy of its project's vision;
    our flag from an earlier start dropped when nothing is to be given (or its copy can't be written). Codex and
    anything else: as it was. Never raises.

    A resumed conversation reuses the system prompt recorded on its first request until it is compacted, so once its
    copy differs from that one (another vision, none, or one from before this), every later resume of it passes
    `--system-prompt-snapshot off` too: the flag stays in its argv (restarts keep it) until a fresh conversation, and
    stays after our flag goes, right after the agent's word, so a switched-off vision isn't brought back either."""
    argv = [str(a) for a in argv or []]
    out = argv
    try:
        at = agent_at(argv)
        if at < 0 or os.path.basename(argv[at]) != "claude":
            return argv
        was = ours_in(argv)
        out = without_ours(argv)
        # the snapshot flag we put there before: dropped with ours by without_ours, so the argv got shorter by more
        mine = 0 if not was else 1 if f"{FLAG}={was}" in argv else 2
        kept_snap = len(argv) - len(out) > mine
        rest = out[at + 1:]
        if any(a == FLAG or a.startswith(FLAG + "=") for a in rest):
            return out   # the person's own file: theirs stays, the note carries the vision
        file_ok, snap_ok = supports(out[at])
        resuming = any(a in RESUMES or a.startswith("--resume=") for a in rest)
        own_snap = any(a == SNAPSHOT or a.startswith(SNAPSHOT + "=") for a in rest)
        keep_off = resuming and snap_ok and not own_snap   # this resume may rebuild its prompt with our words
        if file_ok and any(a == "--append-system-prompt" or a.startswith("--append-system-prompt=") for a in rest):
            v = version_of(out[at])
            file_ok = bool(v and v >= BOTH_APPEND)
        folder = folder_of(cwd)
        want = wanted(folder, space) if file_ok else None
        if not want:
            # nothing to give: a conversation that had a copy (or kept the flag) still mustn't reuse it
            return [*out[:at + 1], SNAPSHOT, "off", *rest] if keep_off and (was or kept_snap) else out
        _, text, sha = want
        try:
            p = copy_for(folder, text, sha)
        except OSError:
            return [*out[:at + 1], SNAPSHOT, "off", *rest] if keep_off and (was or kept_snap) else out
        add = [FLAG, p]
        if keep_off and (kept_snap or sha_of(was) != sha):
            add += [SNAPSHOT, "off"]
        return [*out[:at + 1], *add, *rest]
    except Exception:  # noqa: BLE001: the vision never stops an Assistant's start
        return out


def stock_start(name, cwd):
    """A stock Assistant start (`hc run <template> <message>`, revive's when it has no conversation to resume): the name
    of a one-off copy of the template whose command runs ASSISTANT_SH before it execs (as core/vision-start.js does for
    the service's), and a function that removes it once started. The template itself (and a no-op) when its command
    isn't Claude Code's or the copy can't be written: that start keeps the session note's way."""
    from .settings import TEMPLATES
    try:
        with open(os.path.join(TEMPLATES, f"{name}.md"), encoding="utf-8") as f:
            src = f.read()
        head = re.match(r"^---\n([\s\S]*?)\n---\n?", src)
        own = re.search(r"^command:[ \t]*(.+)$", head.group(1), re.M).group(1).strip() if head else ""
        if not own or os.path.basename(own.split()[0]) != "claude" or "\n" in own:
            return name, lambda: None
        one = f"herdr-{name}-{int(time.time() * 1000):x}"
        p = os.path.join(TEMPLATES, f"{one}.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(f"---\nname: {one}\ndescription: A one-off {name} start (herdr-task), removed after use.\n"
                    f"command: set -- {own}; {ASSISTANT_SH} exec \"$@\"\n---\n{src[head.end():]}")
    except (OSError, AttributeError):
        return name, lambda: None

    def done():
        try:
            os.remove(p)
        except OSError:
            pass
    return one, done


def assistant_agent(folder, space=None):
    """The agent a new Assistant on folder (in space) starts as, by Settings › Agents (Assistant), as the service's
    start picks it (service/spaces.ts execTemplate): "codex" when that is the pick and it is installed, else "claude"
    (the assistant template's own)."""
    from .assistant_settings import layers, resolve
    from .settings import read_settings
    pick = resolve(layers(read_settings(), space, folder)).get("coordinator") or {}
    agent = pick.get("agent") or (os.path.basename(str(pick["argv"][0])) if pick.get("argv") else "claude")
    return "codex" if agent == "codex" and installed("codex") else "claude"


def in_instructions(folder, space=None):
    """Whether a new Assistant on folder gets a used vision in its instructions: a Claude Code one whose installed CLI
    has the flag."""
    try:
        return assistant_agent(folder, space) == "claude" and supports("claude")[0]
    except Exception:  # noqa: BLE001: unknown is said as the note's way, never as instructions
        return False


def started_with(k):
    """The copy a running Assistant's session started with (its terminal's hc get): its path, or None. The agent's own
    argv (foreground) when hc has it: the terminal's launch line still has the words before ASSISTANT_SH changed them."""
    fg = ((k or {}).get("foreground") or {}).get("argv")
    return ours_in([str(a) for a in (fg if fg else (k or {}).get("argv")) or []])


# The note's how-to when this space's project vision is already in the Assistant's instructions: vision.HOW without
# "read it before you shape work", which here would have it read again what it has (other projects still by command).
HOW_GIVEN = ("Project visions (Shepherdr's Project vision plugin): this space's project vision is in your instructions "
             "(below says whether it changed since); for another project, read its vision before you shape work there "
             "(`herdr-task vision --folder <its folder>` prints it, or nothing when it has none). Answer workers' "
             "questions from it (`herdr-task vision <task> --folder <folder>`: the copy that task started with). It is "
             "direction, not a rule: the person's words always win. When an ask doesn't fit it, say so in one line and "
             "offer to update the vision; never block or delay the work for it, and never change the file without the "
             "person's yes.")


def session_part(how, folder, rel, path):
    """The session note's vision part for an Assistant that has it in its instructions: how it uses visions, and one
    line when the project's file changed (or went) since its session started."""
    from . import vision
    now = vision.read(folder, rel) if rel else {"state": "off"}
    q = shlex.quote(folder)
    if now["state"] == "used" and now["sha"] == sha_of(path):
        return HOW_GIVEN + f" This space's project vision ({rel}) is in your instructions, as it was when this session started."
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
