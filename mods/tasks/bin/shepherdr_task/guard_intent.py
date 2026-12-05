"""The guard's one decision (core rebuild layer 11, docs/specs/layers/11-guards-and-prompts.md; #847).

guard(command, caller) -> Verdict: RUN, REFUSE (words: a mistake no agent should make, and how to do it right) or HOLD
(words and a need: the developer's to do or answer, never an agent's). One rule table (RULES) read over the command's
intent, not one exact line: `shlex` reads a shell line, the command is unwrapped from env, sudo, nohup, nice, timeout,
setsid, stdbuf, command, exec, xargs and `sh -c`, an assignment or `export` before it is its environment, and options
count in any order and either form (`--opt value`, `--opt=value`). A word inside an argument is never a command.

- A prompt only the developer answers (trust, permission, sign-in, an agent's own menu: layer 6's word over the
  terminal's record and screen) is held for `hc send|keys` into it, from any agent, on any terminal (promise 5).
- The Assistant is guarded like a task (#349): SHEPHERDR_GUARD_ASKED=1 is its own word that the developer asked, and is
  held for the developer instead of letting the command through.
- The developer is never stopped: the guard isn't on their PATH, and asked for them anyway it runs everything.
- 11f: a space's switch "Assistant may install and restart Shepherdr" (agents.may_install, off) lets that space's
  Assistant run the install and Stable's own service restart (own_kind), each recorded (record_let); a task's agent,
  herdr-core and Insiders stay as they are.

The PATH stand-in (guard.py's SCRIPT) asks this through `shepherdr-task _guard <program> <args…>` only while the switch
`guard-intent` is on and only for a call with one of RISKY's words; its own sh rules still run after a RUN until the
layer's contract part deletes them. caller_of() is the current caller check, until 5b's caller() replaces it."""

import fnmatch
import os
import shlex
import sys
from collections import namedtuple

from . import layout
from .protocol_gen import AgentState, Position, PromptKind

RUN, REFUSE, HOLD = "run", "refuse", "hold"
Verdict = namedtuple("Verdict", "kind words need", defaults=("", None))
OK = Verdict(RUN)
SWITCH = "guard-intent"

LIVE_SESSIONS = ("shepherdr", "default", "shepherdr-insiders")   # besides the agent's own (dmalis/shepherdr#848)
SHELLS = ("sh", "bash", "zsh", "dash", "ksh")
PROMPTS = frozenset(k.value for k in PromptKind)

# the rule table's words: what a stand-in's call must hold before the decision is asked (RISKY, into the sh script)
HC_SECOND_CORE = ("serve", "hold")   # hc verbs that start a core of their own on a session
HC_VERBS = ("server", *HC_SECOND_CORE, "update", "send", "keys")
SEND_OPTIONS = ("--if", "--timeout", "--force", "--json", "--wait", "-h", "--help")   # hc send's (keys: --json)
SYSTEMCTL_VERBS = ("stop", "restart", "try-restart", "reload-or-restart", "try-reload-or-restart", "kill", "disable",
                   "mask", "isolate", "reload", "edit", "revert", "link", "set-property")
SYSTEMCTL_UNITS = ("hc-serve*", "hc-hold*", "hc-shutdown*", "herdr-core*", "shepherdr*")
LAUNCHCTL_VERBS = ("stop", "kill", "kickstart", "bootout", "unload", "remove", "disable")
LAUNCHCTL_NAMES = ("shepherdr", "herdr")   # in a launchd label: dev.shepherdr.service and herdr-core's
KILL_NAMES = ("*herdr-core*", "*shepherdr*", "*hc-serve*", "*hc-hold*", "*service/main.ts*")
SHEPHERDR_VERBS = ("install", "update", "uninstall", "migrate", "web", "secrets")
COPIES = ("cp", "mv", "install", "ln")
RISKY = {"hc": HC_VERBS, "herdr-core": HC_VERBS, "systemctl": SYSTEMCTL_VERBS, "launchctl": LAUNCHCTL_VERBS,
         "pkill": None, "killall": None, "kill": None, "shepherdr": SHEPHERDR_VERBS}   # None: every call
# a copy asks only when a word could name a live command or the live install, or it runs in one of their folders
COPY_WORDS = "*shepherdr*|*herdr*|hc|*/hc|*.local*"
# the live commands (~/.local/bin, or another folder on PATH that has one) and the live install's code
LIVE_NAMES = ("hc", "herdr-core", "herdr", "shepherdr-task", "shepherdr-artifact", "shepherdr-secret",
              "shepherdr-browser", "shepherdr-desktop", "shepherdr")
LIVE_PARTS = ("bin", "core", "herdr", "hooks", "mods", "service", "web", "templates", "install.sh", "package.json")
# where they live under any home (layout.py's places, Stable's; a channel's root, Insiders')
_STABLE = layout.places(home="/~", env={})
INSTALL, COMMANDS = _STABLE["install"][2:], _STABLE["commands"][2:]
COPY_PWD = "|".join([f"*{COMMANDS}", f"*{COMMANDS}/*", f"*{INSTALL}"] + [f"*{INSTALL}/{p}" + ("" if "." in p else "*") for p in LIVE_PARTS])
# kill by number: the processes it would end (by ps), as the sh rule reads them
KILL_PROGRAMS = ("herdr-core", "hc")
KILL_LINES = ("*shepherdr-task scheduler*", f"*{INSTALL}/service/main.ts*",
              *(f"*/{c['root']}/*service/main.ts*" for c in layout.CHANNELS.values()))

OPS = {";", "&&", "||", "|", "|&", "&", "(", ")", ";;"}
# wrappers: their options that take a value, then the command
WRAP_VALUED = {"sudo": {"-u", "-g", "-p", "-C", "-D", "-h", "-r", "-t", "-U", "-T", "--user", "--group", "--prompt",
                        "--chdir", "--host", "--role", "--type", "--other-user", "--command-timeout"},
               "nice": {"-n", "--adjustment"}, "nohup": set(), "setsid": set(), "command": set(), "time": set(),
               "exec": {"-a"}, "stdbuf": {"-i", "-o", "-e", "--input", "--output", "--error"},
               "timeout": {"-s", "-k", "--signal", "--kill-after"},
               "xargs": {"-I", "-n", "-P", "-L", "-s", "-d", "-E", "-a", "-i", "-l", "--max-args", "--max-procs",
                         "--max-lines", "--max-chars", "--delimiter", "--eof", "--arg-file", "--replace"}}


def caller_of(env=None, procs=False):
    """Who runs the command: the guard's own marks, set at launch (guard.py), then 5b's caller() from kernel evidence
    (procs: its process chain, read here when False). A task's worker, reviewer or helper is staff, and so is an agent
    caller() can't place: it is not the developer."""
    env = os.environ if env is None else env
    if env.get("SHEPHERDR_GUARD_SESSION"):
        return Position.STAFF
    if env.get("SHEPHERDR_GUARD_LIVE"):
        return Position.ASSISTANT
    from .caller import caller, DEVELOPER
    who = caller(procs=procs)
    return Position.DEVELOPER if who == DEVELOPER else Position.ASSISTANT if who.startswith("assistant:") else Position.STAFF


# ---- reading a command ------------------------------------------------------------------------------------------

def _assign(word):
    name, eq, value = word.partition("=")
    return (name, value) if eq and name and (name[0].isalpha() or name[0] == "_") and name.replace("_", "a").isalnum() else None


def _tokens(line):
    """A shell line's words and operators. A line shlex can't read (an unclosed quote) is read by its words."""
    lex = shlex.shlex(line.replace("\n", " ; "), posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        return list(lex)
    except ValueError:
        out = []
        for w in line.replace("\n", " ; ").split():
            w = w.strip("'\"")
            out += [w[:-1], ";"] if w.endswith(";") and len(w) > 1 else [w]
        return out


def commands(line):
    """A shell line as its commands, each its words: split at ; && || | & and parentheses, redirections dropped with
    their target (`2>/dev/null`, `<<< 'text'`)."""
    out, cur, skip = [], [], False
    for t in _tokens(line):
        if skip:
            skip = False
        elif t in OPS or (t and set(t) <= set("();|&")):
            out, cur = out + [cur] * bool(cur), []
        elif t and set(t) <= set("<>&") and ("<" in t or ">" in t):
            skip = True
        else:
            cur.append(t)
    return out + [cur] * bool(cur)


def _unwrap(words, env):
    """(words, env) of the command a wrapper runs, or None when there is none (`command -v x`, a bare `env`). A shell's
    `-c <line>` comes back as ("line", text)."""
    while words:
        a = _assign(words[0])
        if a:
            env[a[0]] = a[1]
            words = words[1:]
            continue
        name = os.path.basename(words[0])
        rest = words[1:]
        if name == "env":
            i = 0
            while i < len(rest) and (rest[i].startswith("-") or _assign(rest[i])) and rest[i - 1:i] != ["--"]:
                w, a, nxt = rest[i], _assign(rest[i]), rest[i + 1] if i + 1 < len(rest) else ""
                if a:
                    env[a[0]] = a[1]
                elif w in ("-i", "--ignore-environment", "-"):
                    env.clear()
                elif w in ("-S", "--split-string"):
                    return ("line", " ".join([nxt, *map(shlex.quote, rest[i + 2:])])), env
                elif w in ("-u", "--unset", "-C", "--chdir"):   # their value is the next word
                    env.pop(nxt, None) if w in ("-u", "--unset") else None
                    i += 1
                i += 1
            words = rest[i:]
            continue
        if name in SHELLS:
            for i, w in enumerate(rest):
                if w.startswith("-") and not w.startswith("--") and "c" in w[1:]:
                    return (("line", rest[i + 1]), env) if i + 1 < len(rest) else (None, env)
                if not w.startswith("-") and not w.startswith("+"):
                    break
            return words, env
        if name in WRAP_VALUED:
            valued, i = WRAP_VALUED[name], 0
            if name == "command" and any(w in ("-v", "-V") for w in rest[:2]):
                return None, env
            while i < len(rest) and rest[i].startswith("-") and rest[i] != "-":
                if rest[i] == "--":
                    i += 1
                    break
                i += 2 if rest[i] in valued else 1
            if name == "timeout" and i < len(rest):
                i += 1   # its duration
            words = rest[i:]
            continue
        return words, env
    return None, env


# ---- the rules --------------------------------------------------------------------------------------------------

def _refusal(why, own, assistant, command):
    last = (f"If the developer asked for exactly this, tell them so: they run `{command}` from their own terminal."
            if assistant else "If the developer wants the live one changed, they do it from their own terminal.")
    return (f"Shepherdr refused: {why}.\nAn agent's terminal can't stop, restart, update or reconfigure the live session "
            f"it runs in ({own}), nor\nShepherdr's own services. Tests use a throwaway session named on the same command, "
            "every time:\n  HC_SESSION=<throwaway> hc server stop     (an export from an earlier shell call is gone)\n" + last)


def _hc(args, env, look):
    """hc and herdr-core: (REFUSE or HOLD, words, need) or None."""
    target = env.get("HC_SESSION") or "default"
    own = env.get("SHEPHERDR_GUARD_SESSION") or env.get("SHEPHERDR_GUARD_LIVE") or "shepherdr"
    live = target == own or target in LIVE_SESSIONS
    head = args[:args.index("--")] if "--" in args else args
    helping = bool({"-h", "--help"} & set(head))
    on = any(a == "--on" or a.startswith("--on=") for a in head)
    pos = [i for i, a in enumerate(head) if not a.startswith("-") and head[i - 1:i] != ["--on"]] + [None, None]
    at, cmd, sub = pos[0], *(head[i] if i is not None else None for i in pos[:2])
    if cmd in ("send", "keys"):
        held = None if on or not live else _typed_into(cmd, args[at + 1:], look, target)
        if held:
            return held
    if helping or cmd is None:
        return None
    if cmd == "server" and sub in ("stop", "restart") and live:
        return REFUSE, f'`hc server {sub}` here would {sub} the live session "{target}"', None
    if cmd == "update":
        return REFUSE, "`hc update` replaces the herdr-core every live session runs on", None
    if cmd in HC_SECOND_CORE and live:
        return REFUSE, f'`hc {cmd}` here would start a second core on the live session "{target}"', None
    return None


def _talked_to(rest):
    """The terminal `hc send|keys` types into: the first word that is neither an option nor the value of send's --if or
    --timeout (after `--`, any word). The text and key names after it are never read as terminals. Past an option hc
    doesn't know, which may take a value, the next word is read too (dmalis/shepherdr#495)."""
    end = rest.index("--") if "--" in rest else len(rest)
    at = [i for i, a in enumerate(rest) if i > end or (i < end and not a.startswith("-")
                                                       and rest[i - 1:i] not in (["--if"], ["--timeout"]))]
    unknown = any(a.startswith("-") and a.split("=")[0] not in SEND_OPTIONS for a in rest[:min([*at[:1], end])])
    return [rest[i] for i in at[:1 + unknown]]


def _typed_into(cmd, rest, look, session):
    if look is None:
        return None
    from .agent_word import agent_state
    for t in _talked_to(rest):
        record, screen = look(t, session)
        if not record:
            continue
        word = agent_state(record, screen)
        asks = str(word.asks) if word.asks is not None else None
        if word.state is AgentState.ASKING and asks in PROMPTS:
            what = "an agent's own menu" if asks == PromptKind.MENU.value else f"a {asks} prompt"
            return HOLD, (f"Shepherdr held: `hc {cmd} {t}` would answer {what} on that agent's screen. It is one only the "
                          "developer answers, in that agent's own terminal (under Needs you): leave it until they have."), \
                {"source": "prompt", "asks": asks, "terminal": t}
        labels = record.get("labels") or {}
        role = labels.get("shepherdr.role") or labels.get("herdr.role")   # old name on purpose (rename.py relabels)
        if cmd == "keys" and role in ("reviewer", "helper"):
            return REFUSE, (f"Shepherdr refused: `hc keys {t}` would press keys in your reviewer's or helper's own screen. "
                            "Its trust, sign-in and start screens are the developer's to answer: tell them \"Your reviewer "
                            "is waiting on a startup screen; answer it in its terminal\", then leave it to them."), None
    return None


def _verb_on(program, verbs, names):
    """A rule: one of `verbs` (None: any call) and a word `names` matches, in any order, is refused."""
    def rule(args, env, look):
        verb = next((a for a in args if a in verbs), None) if verbs else ""
        hit = next((a for a in args if not a.startswith("-") and names(a)), None)
        if verb is not None and hit:
            return REFUSE, f"`{program} {verb} {hit}`".replace("  ", " ") + " would end or change the live herdr-core or Shepherdr", None
    return rule


def _shepherdr(args, env, look):
    if {"-h", "--help"} & set(args):
        return None
    dry = "--dry-run" in args
    root = next((b for a, b in zip(args, args[1:]) if a == "--root"), None) or next(
        (a.split("=", 1)[1] for a in args if a.startswith("--root=")), None)
    cmd = next((a for a, before in zip(args, ["", *args]) if not a.startswith("-") and before != "--root"), None)
    home = env.get("HOME") or os.environ.get("HOME") or ""
    if root and home and os.path.realpath(os.path.expanduser(root)) == os.path.realpath(home):
        root = None   # a --root that is the real home is the live install all the same
    if cmd in ("install", "update", "uninstall", "migrate") and not (root or dry):
        return REFUSE, f"`shepherdr {cmd}` would change the live install (use --root <scratch> for a try)", None
    if cmd in ("web", "secrets") and not ({"status", "where"} & set(args)):
        return REFUSE, f"`shepherdr {cmd}` would reconfigure the live Shepherdr", None
    return None


def ps(pid):
    """(program, command line) of a process by `ps`, each None when it can't be read."""
    import subprocess
    out = []
    for field in ("comm=", "args="):
        try:
            r = subprocess.run(["ps", "-ww", "-o", field, "-p", str(pid)], capture_output=True, text=True, timeout=5)
            out.append(r.stdout.strip() or None if r.returncode == 0 else None)
        except (OSError, subprocess.SubprocessError):
            out.append(None)
    return tuple(out)


def _kill(args, env, look):
    """kill by number (not the shell's own builtin: `env kill`, `xargs kill`): what each process is, by ps. Signal 0
    only asks whether it is there."""
    if any(a in ("-0", "-s0", "-SIG0", "--signal=0") or (a == "0" and b in ("-s", "-n", "--signal"))
           for a, b in zip(args, ["", *args])):
        return None
    for a in args:
        p = a[1:] if a.startswith("-") else a
        if not p.isdigit() or int(p) < 2:
            continue
        program, line = ps(int(p))
        if os.path.basename(program or "") in KILL_PROGRAMS:
            return REFUSE, f"`kill {a}` would end the live herdr-core (process {p})", None
        if line and any(fnmatch.fnmatchcase(line, x) for x in KILL_LINES):
            return REFUSE, f"`kill {a}` would end Shepherdr's own service (process {p})", None
    return None


def _live(path, env):
    """Whether a path something would be written to, moved from or linked at is one of the live commands (by name, in
    ~/.local/bin or another folder on PATH that has it) or the live install's code."""
    p = path.rstrip("/") or "/"
    d, b = os.path.split(p) if "/" in p else (".", p)
    d = os.path.expanduser(d or "/")
    if not os.path.isdir(d):
        return False
    rd, home = os.path.realpath(d), env.get("HOME") or os.environ.get("HOME") or "~"
    if b in LIVE_NAMES:
        if rd == os.path.realpath(home + COMMANDS):
            return True
        if any(e and os.path.isfile(os.path.join(e, b)) and not os.path.isfile(os.path.join(e, "guard.sh"))
               and os.path.realpath(e) == rd for e in (env.get("PATH") or "").split(":")):
            return True
    share = home + INSTALL
    rel = os.path.relpath(os.path.join(rd, b), os.path.realpath(share)) if os.path.isdir(share) else ".."
    return rel.split(os.sep)[0] in LIVE_PARTS


def _copy(me):
    """cp, mv, install, ln: where each would land (a -t folder, else the last word: a folder takes each source's
    name); short options may be grouped (-ft <dir>, -ft<dir>, -Dm755)."""
    def rule(args, env, look):
        t, no_t, dirs, end, words, i = None, False, False, False, [], 0
        while i < len(args):
            a, i = args[i], i + 1
            if end or not a.startswith("-") or a == "-":
                words.append(a)
            elif a == "--":
                end = True
            elif a.startswith("--"):
                name, eq, value = a.partition("=")
                takes = name in ("--target-directory", "--suffix") or (me == "install" and name in ("--mode", "--owner", "--group"))
                if name == "--target-directory":
                    t = value if eq else (args[i] if i < len(args) else None)
                no_t, dirs = no_t or name == "--no-target-directory", dirs or (me == "install" and name == "--directory")
                i += takes and not eq
            else:
                o = a[1:]
                while o:
                    c, o = o[0], o[1:]
                    if c == "t" or c == "S" or (me == "install" and c in "mog"):
                        if c == "t":
                            t = o or (args[i] if i < len(args) else None)
                        i += not o
                        break
                    no_t, dirs = no_t or c == "T", dirs or (me == "install" and c == "d")
        if me == "mv":
            hit = next((w for w in words if _live(w, env)), None)
            if hit:
                return REFUSE, f"`mv {hit}` would move one of the live commands or the live install's files", None
        if dirs:
            hit = next((w for w in words if _live(w, env)), None)
            return (REFUSE, f"`install -d {hit}` would change the live install", None) if hit else None
        if not words or (t is None and len(words) == 1 and me != "ln"):
            return None
        sources = words
        if t is None and len(words) == 1:
            t = "."
        elif t is None:
            last, sources = words[-1], words[:-1]
            if no_t or not os.path.isdir(last):
                return (REFUSE, f"`{me} ... {last}` would write over one of the live commands or the live install", None) \
                    if _live(last, env) else None
            t = last
        hit = next((s for s in sources if _live(os.path.join(t, os.path.basename(s.rstrip("/"))), env)), None)
        return (REFUSE, f"`{me} ... {t}` would write over the live {os.path.basename(hit.rstrip('/'))}", None) if hit else None
    return rule


# ---- 11f: Assistant may install and restart Shepherdr ------------------------------------------------------------

MAY_INSTALL = "agents.may_install"        # the switch (settings-schema.json), a space's own, off by default
MAY_INSTALL_WORDS = "Assistant may install and restart Shepherdr"
OWN_UNITS = ("shepherdr", "shepherdr.service")              # Stable's own unit; never Insiders' or herdr-core's
OWN_LABEL = "dev.shepherdr.service"                        # its launchd label on macOS
OWN_SYSTEMCTL = ("stop", "restart", "try-restart", "reload-or-restart", "try-reload-or-restart")
OWN_LAUNCHCTL = ("kickstart", "stop", "bootout")


def installed_source(home):
    """The source the live install recorded (bin/shepherdr's installed.json), or None."""
    import json
    try:
        with open(os.path.join(home, INSTALL.lstrip("/"), "installed.json")) as f:
            src = json.load(f).get("source")
        return os.path.realpath(src) if isinstance(src, str) and src else None
    except (OSError, ValueError, AttributeError):
        return None


def _own_install(args, env):
    """The install or update of the live home; an install's --source only the one the live install recorded."""
    cmd = next((a for a, b in zip(args, ["", *args]) if not a.startswith("-") and b not in ("--root", "--source")), None)
    if cmd not in ("install", "update"):
        return None
    src = next((b for a, b in zip(args, args[1:]) if a == "--source"), None) or next(
        (a.split("=", 1)[1] for a in args if a.startswith("--source=")), None)
    if src is not None:
        home = env.get("HOME") or os.environ.get("HOME") or ""
        if cmd != "install" or installed_source(home) != os.path.realpath(os.path.expanduser(src)):
            return None
    return "install"


def _own_systemctl(args, env):
    """Stable's own unit stopped or restarted, and no other unit in the same call."""
    words = [a for a in args if not a.startswith("-")]
    verbs = [a for a in words if a in SYSTEMCTL_VERBS or a == "start"]
    units = [a for a in words if a not in verbs]
    ok = len(verbs) == 1 and verbs[0] in OWN_SYSTEMCTL and units and all(u in OWN_UNITS for u in units)
    return "service" if ok else None


def _own_launchctl(args, env):
    """macOS: Stable's own launchd label kickstarted, stopped or booted out, and no other label in the same call."""
    words = [a for a in args if not a.startswith("-")]
    verbs = [a for a in words if a in LAUNCHCTL_VERBS]
    named = [a for a in words if a not in verbs and any(n in a for n in LAUNCHCTL_NAMES)]
    ok = len(verbs) == 1 and verbs[0] in OWN_LAUNCHCTL and named and all(a.split("/")[-1] == OWN_LABEL for a in named)
    return "service" if ok else None


OWN = {"shepherdr": _own_install, "systemctl": _own_systemctl, "launchctl": _own_launchctl}


def own_kind(program, args, env):
    """11f: "install" or "service" when the call is one the switch lets the Assistant run, else None: the install or
    update of the live home (an install's --source only the recorded one), or Stable's own service stopped, started or
    restarted. Anything else in the same call (another unit, uninstall, a second label) keeps it out."""
    own = OWN.get(program)
    return own(args, env) if own else None


# One row per intent: the programs it reads, and the rule over the unwrapped words after the program's name.
RULES = (
    (("hc", "herdr-core"), _hc),
    (("systemctl",), _verb_on("systemctl", SYSTEMCTL_VERBS, lambda a: any(fnmatch.fnmatchcase(a, p) for p in SYSTEMCTL_UNITS))),
    (("launchctl",), _verb_on("launchctl", LAUNCHCTL_VERBS, lambda a: any(n in a for n in LAUNCHCTL_NAMES))),
    (("pkill", "killall"), _verb_on("pkill", None, lambda a: a == "hc" or any(fnmatch.fnmatchcase(a, p) for p in KILL_NAMES))),
    (("shepherdr",), _shepherdr),
    (("kill",), _kill),
    *(((me,), _copy(me)) for me in COPIES),
)


def _judge(words, env, caller, look, shown, depth=0, let=None):
    words, env = _unwrap(list(words), env)
    if words is None:
        return OK
    if isinstance(words, tuple):   # a shell's -c line
        return _line(words[1], env, caller, look, shown, depth + 1, let) if depth < 8 else OK
    program = os.path.basename(words[0])
    rule = next((r for programs, r in RULES if program in programs), None)
    hit = rule and rule(words[1:], env, look)
    if not hit:
        return OK
    # 11f: with the space's switch on, its Assistant's own install, undo and service restart run (and are recorded)
    kind = let is not None and hit[0] == REFUSE and hit[2] is None and not env.get("SHEPHERDR_GUARD_SESSION") \
        and own_kind(program, words[1:], env)
    if kind:
        let.append(kind)
        return OK
    return _verdict(hit, env, caller, shown)


def _verdict(hit, env, caller, shown):
    kind, why, need = hit
    if kind == HOLD or need is not None:
        return Verdict(kind, why, need)
    if why.startswith("Shepherdr refused:"):
        return Verdict(REFUSE, why)
    own = env.get("SHEPHERDR_GUARD_SESSION") or env.get("SHEPHERDR_GUARD_LIVE") or "shepherdr"
    if caller is Position.ASSISTANT and env.get("SHEPHERDR_GUARD_ASKED") == "1":
        # #349: the Assistant's own word that the developer asked is held for them, never taken as theirs
        return Verdict(HOLD, (f"Shepherdr held: {why}. Only the developer may do that, from their own terminal: "
                              "SHEPHERDR_GUARD_ASKED=1 is your word that they asked, not theirs. Tell them the exact "
                              f"command, `{shown}`, and they run it themselves."),
                       {"source": "prompt", "asks": "permission", "command": shown})
    return Verdict(REFUSE, _refusal(why, own, caller is Position.ASSISTANT, shown))


def _line(line, env, caller, look, shown, depth=0, let=None):
    for words in commands(line):
        if words[0] in ("export", "unset"):
            for w in words[1:]:
                a = _assign(w)
                env.update([a] if a else []) if words[0] == "export" else env.pop(w, None)
            continue
        v = _judge(words, dict(env), caller, look, shown, depth, let)
        if v.kind != RUN:
            return v
    return OK


def guard(command, caller, env=None, look=None, may_install=False):
    """The verdict on one command: an argv (what a PATH stand-in gets) or one shell line. caller: a Position. env: the
    environment it runs with (HC_SESSION, the guard's marks; os.environ by default). look(t) -> (herdr-core's record,
    screen text) for terminal t, either None when it can't be read; look None: no terminal is read. may_install: the
    caller's space has the switch Assistant may install and restart Shepherdr on (11f); only an Assistant's counts. A
    command it lets through runs with need {"source": "switch", "ran": [its kinds], "command"}, for the record."""
    if caller is Position.DEVELOPER:
        return OK
    env = dict(os.environ if env is None else env)
    let = [] if may_install and caller is Position.ASSISTANT else None
    shown = command if isinstance(command, str) else shlex.join(command or [])
    if isinstance(command, str):
        v = _line(command, env, caller, look, shown, let=let)
    else:
        v = _judge(command, env, caller, look, shown, let=let) if command else OK
    if v.kind == RUN and let:
        return Verdict(RUN, (f"Shepherdr let `{shown}` run: this space's switch \"{MAY_INSTALL_WORDS}\" is on. The run is "
                             "recorded where the developer sees it (Settings › Agents)."),
                       {"source": "switch", "ran": list(dict.fromkeys(let)), "command": shown})
    return v


# ---- the stand-in's adapter -------------------------------------------------------------------------------------

def live_look(t, session):
    """Terminal t's record (`hc get`) and screen (`hc read`) on `session`, each None when it can't be read. Only
    Shepherdr's own session is read, the one this process's hc reaches: another session's terminal of the same name is
    never taken for the one a send goes to (11b)."""
    from . import base
    from .helper_wait import read_screen
    if session != base.SESSION:
        return None, None
    try:
        record = base.hc_json("get", t)
        return (record, read_screen(t)) if isinstance(record, dict) else (None, None)
    except Exception:   # the guard falls back to its old rules, never on a read
        return None, None


# 11c: the most of a held command its row keeps (16k characters, far past any command typed by hand); a longer one is
# kept cut and says so (`cut`), so the page never offers part of a command to run. Turned down: no bound (a heredoc of
# megabytes in every snapshot), and 11b's 2,000 cut by the service, which pasted a part as if it were whole.
HELD_COMMAND_MAX = 16000


def ask_developer(v, env, storage=None, who=None, folder=None):
    """11b: a held command as the developer's durable need (layer 7's rows, source prompt: the Needs rule's row 1,
    which may_settle gives the developer alone), raised again under the same id while it is open. #600's relay: the
    row names the terminal that asks (the service names its agent), why, and a recommendation. It keeps whose it is
    (who: 5b's caller(); a task's agent its task, an Assistant its space), so its card stays when that terminal is
    gone. 11c: and where it was meant to run, the caller's session (none set: hc's `default`) and folder, so the
    developer's Copy command runs it there, never in whatever session their own terminal names. -> None when saved,
    else why not: the verdict never changes, the agent is told to relay it."""
    import hashlib
    from . import need_rows
    cmd, me = v.need["command"], env.get("HC_TERMINAL_ID") or "no-terminal"
    session = env.get("HC_SESSION") or "default"
    # 11c: the same command held in another session or folder is another question (each copy runs where it was held)
    key = "\0".join((cmd, session, folder or ""))
    if who is None:
        try:
            from .caller import caller
            who = caller()
        except Exception:
            who = ""
    kind, _, of = str(who or "").partition(":")
    try:
        need_rows.raise_need({
            "source": "prompt", "id": f"prompt:{me}:{hashlib.sha256(key.encode()).hexdigest()[:12]}",
            "why": f"Run `{cmd[:200]}` yourself?",
            "body": ("Only you may stop, restart, update or reconfigure the live Shepherdr. Recommended: run it only "
                     "if you asked for exactly this; otherwise leave it."),
            "terminal": None if me == "no-terminal" else me, "command": cmd[:HELD_COMMAND_MAX],
            **({"cut": True} if len(cmd) > HELD_COMMAND_MAX else {}),
            "session": session, **({"folder": folder} if folder else {}),
            **({"task": of} if kind in ("worker", "reviewer") and of else {}),
            **({"space": of, "role": "coordinator"} if kind == Position.ASSISTANT and of else {})}, storage)
    except Exception as e:
        return getattr(e, "strerror", None) or str(e) or type(e).__name__
    return None


def _here():
    try:
        return os.getcwd()
    except OSError:
        return None


LET = 78   # 11f: the exit code of a call the switch let through: the stand-in runs it as it is, past its sh rules
LET_KEPT = 20   # the runs guard-let.json keeps


def may_install_on(space):
    """11f: whether `space` has the switch Assistant may install and restart Shepherdr on (Settings › Agents, the
    space's own). Settings that can't be read count as off."""
    try:
        from . import effective_settings as E
        return E.effective(E.read(), E.Space(space), MAY_INSTALL).value is True
    except Exception:
        return False


def let_path():
    """11f: the record of the runs the switch let through, beside guard.py's guard-intent.json."""
    from .base import WHERE
    return os.path.join(WHERE.roots["state"], "guard-let.json")


def let_runs(path=None):
    """The kept runs, oldest first: [{"at", "command", "space", "ran", "folder"?}]."""
    import json
    try:
        with open(path or let_path()) as f:
            runs = json.load(f).get("runs")
        return [r for r in runs if isinstance(r, dict)] if isinstance(runs, list) else []
    except (OSError, ValueError, AttributeError):
        return []


def record_let(v, space, folder, path=None):
    """Keeps one run the switch let through (the last LET_KEPT): None when kept, else why not."""
    import time
    from . import durable
    path = path or let_path()
    row = {"at": int(time.time() * 1000), "command": v.need["command"][:HELD_COMMAND_MAX], "space": space,
           "ran": v.need["ran"], **({"folder": folder} if folder else {})}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        durable.write_json(path, {"runs": (let_runs(path) + [row])[-LET_KEPT:]})
    except OSError as e:
        return e.strerror or str(e)
    return None


def _space_of(who):
    if who is None:
        try:
            from .caller import caller
            who = caller()
        except Exception:
            who = ""
    kind, _, of = str(who or "").partition(":")
    return of if kind == Position.ASSISTANT and of else None


def cmd_guard(words, env=None, look=live_look, storage=None, caller=None, who=None, folder=None, switch=None,
              switch_only=False, let_file=None):
    """`shepherdr-task _guard [--switch-only] <program> <args…>`: exit 0 to run it, 77 refused or held (the words on
    stderr), 78 run on the space's switch (11f: recorded, and the stand-in runs it past its sh rules), 3 when it can't
    decide (the stand-in's own sh rules decide then). Judged with the caller's own HC_SESSION, which shepherdr-task
    replaced with its own at import (base.CALLER_SESSION). folder: where the agent ran it (the stand-in starts this in
    the agent's own folder). switch(space) -> bool: the switch (may_install_on by default). --switch-only, the stand-in's
    call with guard-intent off: only the switch is asked, and anything it doesn't let through is left to the sh rules
    (exit 0)."""
    from . import base
    words = list(words)
    if words[:1] == ["--switch-only"]:
        words, switch_only = words[1:], True
    if env is None:
        env = {k: v for k, v in os.environ.items() if k != "HC_SESSION"}
        env.update({"HC_SESSION": base.CALLER_SESSION} if base.CALLER_SESSION else {})
    try:
        c = caller or caller_of(env)
        space = _space_of(who) if c is Position.ASSISTANT and not env.get("SHEPHERDR_GUARD_SESSION") else None
        may = bool(space) and (switch or may_install_on)(space)
        if switch_only and not may:
            return 0
        v = guard(words, c, env=env, look=look, may_install=may)
    except Exception:
        return 3
    if v.kind == RUN and (v.need or {}).get("source") == "switch":
        failed = record_let(v, space, folder or _here(), let_file)
        sys.stderr.write(v.words + ("" if failed is None else f" Its record couldn't be kept ({failed}): tell the "
                                    "developer what you ran.") + "\n")
        return LET
    if v.kind == RUN or switch_only:
        return 0
    words = v.words.rstrip("\n")
    if v.kind == HOLD and (v.need or {}).get("command"):
        failed = ask_developer(v, env, storage, who, folder or _here())
        words += ("\nIt waits under Needs you for the developer." if failed is None else
                  f"\nShepherdr couldn't put it under Needs you ({failed}): tell the developer yourself, with the "
                  "command and why.")
    sys.stderr.write(words + "\n")
    return 77


def risky_sh():
    """RISKY as the stand-in's sh `risky` function: 0 when this call's words could match a rule."""
    cases = "".join(f"  {n}) " + ("return 0 ;;\n" if w is None else f'w=" {" ".join(w)} " ;;\n') for n, w in RISKY.items())
    copy = (f"  {'|'.join(COPIES)})\n    case \"$PWD\" in {COPY_PWD}) return 0 ;; esac\n"
            f'    for a in "$@"; do case "$a" in {COPY_WORDS}) return 0 ;; esac; done\n    return 1 ;;\n')
    return f'risky() {{\ncase "$me" in\n{cases}{copy}  *) return 1 ;;\nesac\nfor a in "$@"; do case "$w" in *" $a "*) return 0 ;; esac; done\nreturn 1\n}}'
