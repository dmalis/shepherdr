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

The PATH stand-in (guard.py's SCRIPT) asks this through `shepherdr-task _guard <program> <args…>` only while the switch
`guard-intent` is on and only for a call with one of RISKY's words; its own sh rules still run after a RUN until the
layer's contract part deletes them. caller_of() is the current caller check, until 5b's caller() replaces it."""

import fnmatch
import os
import shlex
import sys
from collections import namedtuple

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
SYSTEMCTL_VERBS = ("stop", "restart", "try-restart", "reload-or-restart", "try-reload-or-restart", "kill", "disable",
                   "mask", "isolate", "reload", "edit", "revert", "link", "set-property")
SYSTEMCTL_UNITS = ("hc-serve*", "hc-hold*", "hc-shutdown*", "herdr-core*", "shepherdr*")
LAUNCHCTL_VERBS = ("stop", "kill", "kickstart", "bootout", "unload", "remove", "disable")
LAUNCHCTL_NAMES = ("shepherdr", "herdr")   # in a launchd label: dev.shepherdr.service and herdr-core's
KILL_NAMES = ("*herdr-core*", "*shepherdr*", "*hc-serve*", "*hc-hold*", "*service/main.ts*")
SHEPHERDR_VERBS = ("install", "update", "uninstall", "migrate", "web", "secrets")
RISKY = {"hc": HC_VERBS, "herdr-core": HC_VERBS, "systemctl": SYSTEMCTL_VERBS, "launchctl": LAUNCHCTL_VERBS,
         "pkill": None, "killall": None, "shepherdr": SHEPHERDR_VERBS}   # None: every call

OPS = {";", "&&", "||", "|", "|&", "&", "(", ")", ";;"}
# wrappers: their options that take a value, then the command
WRAP_VALUED = {"sudo": {"-u", "-g", "-p", "-C", "-D", "-h", "-r", "-t", "-U", "-T", "--user", "--group", "--prompt",
                        "--chdir", "--host", "--role", "--type", "--other-user", "--command-timeout"},
               "nice": {"-n", "--adjustment"}, "nohup": set(), "setsid": set(), "command": set(), "time": set(),
               "exec": {"-a"}, "stdbuf": {"-i", "-o", "-e", "--input", "--output", "--error"},
               "timeout": {"-s", "-k", "--signal", "--kill-after"},
               "xargs": {"-I", "-n", "-P", "-L", "-s", "-d", "-E", "-a", "-i", "-l", "--max-args", "--max-procs",
                         "--max-lines", "--max-chars", "--delimiter", "--eof", "--arg-file", "--replace"}}


def caller_of(env=None, procs=None):
    """Who runs the command, by the current check: the guard's own marks, set at launch (guard.py), then whether an
    agent's terminal is above it (caller.agent_caller). A task's worker, reviewer or helper is staff; an agent no mark
    names is staff too (it is not the developer). 5b's caller() replaces this."""
    env = os.environ if env is None else env
    if env.get("SHEPHERDR_GUARD_SESSION"):
        return Position.STAFF
    if env.get("SHEPHERDR_GUARD_LIVE"):
        return Position.ASSISTANT
    from .caller import agent_caller
    return Position.STAFF if agent_caller(env, procs=procs, live=True) else Position.DEVELOPER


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
            continue
        if t in OPS or (t and set(t) <= set("();|&")):
            if cur:
                out.append(cur)
            cur = []
        elif t and set(t) <= set("<>&") and ("<" in t or ">" in t):
            skip = True
        else:
            cur.append(t)
    if cur:
        out.append(cur)
    return out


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
            while i < len(rest):
                w = rest[i]
                if w == "--":
                    i += 1
                    break
                if w in ("-i", "--ignore-environment", "-"):
                    env.clear()
                elif w in ("-u", "--unset") and i + 1 < len(rest):
                    env.pop(rest[i + 1], None)
                    i += 1
                elif w.startswith("--unset="):
                    env.pop(w.split("=", 1)[1], None)
                elif w in ("-C", "--chdir"):
                    i += 1
                elif w in ("-S", "--split-string") and i + 1 < len(rest):
                    return ("line", " ".join([rest[i + 1], *map(shlex.quote, rest[i + 2:])])), env
                elif _assign(w):
                    k, v = _assign(w)
                    env[k] = v
                elif not w.startswith("-"):
                    break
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
    lines = [f"Shepherdr refused: {why}.",
             f"An agent's terminal can't stop, restart, update or reconfigure the live session it runs in ({own}), nor",
             "Shepherdr's own services. Tests use a throwaway session named on the same command, every time:",
             "  HC_SESSION=<throwaway> hc server stop     (an export from an earlier shell call is gone)"]
    if assistant:
        lines.append(f"If the developer asked for exactly this, tell them so: they run `{command}` from their own terminal.")
    else:
        lines.append("If the developer wants the live one changed, they do it from their own terminal.")
    return "\n".join(lines)


def _hc(args, env, look):
    """hc and herdr-core: (REFUSE or HOLD, words, need) or None."""
    target = env.get("HC_SESSION") or "default"
    own = env.get("SHEPHERDR_GUARD_SESSION") or env.get("SHEPHERDR_GUARD_LIVE") or "shepherdr"
    live = target == own or target in LIVE_SESSIONS
    cmd = sub = None
    on = helping = False
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            break
        if a in ("-h", "--help"):
            helping = True
        elif a == "--on" or a.startswith("--on="):
            on = True
            i += a == "--on"
        elif not a.startswith("-"):
            if cmd is None:
                cmd, at = a, i
            elif sub is None:
                sub = a
        i += 1
    if cmd in ("send", "keys"):
        held = None if on or not live else _typed_into(cmd, args[at + 1:], look)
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
    """The terminal(s) `hc send|keys` types into: the first word that is neither an option nor an option's value (send:
    --if and --timeout take one), after `--` every word; past an option hc doesn't know, the next word too
    (dmalis/shepherdr#495)."""
    out, odd, end, i = [], False, False, 0
    while i < len(rest):
        a = rest[i]
        if not end:
            if a == "--":
                end = True
                i += 1
                continue
            if a in ("--if", "--timeout"):
                i += 2
                continue
            if a.startswith("-"):
                odd = odd or (a.split("=")[0] not in ("--if", "--timeout", "--force", "--json", "--wait", "-h", "--help")
                              and not out)
                i += 1
                continue
        out.append(a)
        if not odd or len(out) == 2:
            return out
        i += 1
    return out


def _typed_into(cmd, rest, look):
    if look is None:
        return None
    from .agent_word import agent_state
    for t in _talked_to(rest):
        record, screen = look(t)
        if not record:
            continue
        word = agent_state(record, screen)
        asks = str(word.asks) if word.asks is not None else None
        if word.state is AgentState.ASKING and asks in PROMPTS:
            what = "an agent's own menu" if asks == PromptKind.MENU.value else f"a {asks} prompt"
            return HOLD, (f"Shepherdr held: `hc {cmd} {t}` would answer {what} on that agent's screen. A trust, permission or "
                          "sign-in prompt, or an agent's own menu, is one only the developer answers, in that agent's own "
                          "terminal (it shows under Needs you); no agent answers it for them. Leave it until they have."), \
                {"source": "prompt", "asks": asks, "terminal": t}
        labels = record.get("labels") or {}
        role = labels.get("shepherdr.role") or labels.get("herdr.role")   # old name on purpose (rename.py relabels)
        if cmd == "keys" and role in ("reviewer", "helper"):
            return REFUSE, (f"Shepherdr refused: `hc keys {t}` would press keys in your reviewer's or helper's own screen. "
                            "Its trust, sign-in and start screens are the developer's to answer: tell them \"Your reviewer "
                            "is waiting on a startup screen; answer it in its terminal\", then leave it to them."), None
    return None


def _systemctl(args, env, look):
    verb = next((a for a in args if a in SYSTEMCTL_VERBS), None)
    unit = next((a for a in args if not a.startswith("-") and any(fnmatch.fnmatchcase(a, p) for p in SYSTEMCTL_UNITS)), None)
    if verb and unit:
        return REFUSE, f"`systemctl {verb} {unit}` would touch the live herdr-core or Shepherdr", None
    return None


def _launchctl(args, env, look):
    verb = next((a for a in args if a in LAUNCHCTL_VERBS), None)
    hit = next((a for a in args if not a.startswith("-") and any(n in a for n in LAUNCHCTL_NAMES)), None)
    if verb and hit:
        return REFUSE, f"`launchctl {verb} {hit}` would touch the live herdr-core or Shepherdr", None
    return None


def _pkill(args, env, look):
    for a in args:
        if a == "hc" or any(fnmatch.fnmatchcase(a, p) for p in KILL_NAMES):
            return REFUSE, f"`pkill {a}` would end the live herdr-core or Shepherdr", None
    return None


def _shepherdr(args, env, look):
    cmd = root = None
    dry = False
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-h", "--help"):
            return None
        if a == "--root" and i + 1 < len(args):
            root = args[i + 1]
            i += 1
        elif a.startswith("--root="):
            root = a.split("=", 1)[1]
        elif a == "--dry-run":
            dry = True
        elif not a.startswith("-") and cmd is None:
            cmd = a
        i += 1
    home = env.get("HOME") or os.environ.get("HOME") or ""
    if root and home and os.path.realpath(os.path.expanduser(root)) == os.path.realpath(home):
        root = None   # a --root that is the real home is the live install all the same
    if cmd in ("install", "update", "uninstall", "migrate") and not (root or dry):
        return REFUSE, f"`shepherdr {cmd}` would change the live install (use --root <scratch> for a try)", None
    if cmd in ("web", "secrets") and not ({"status", "where"} & set(args)):
        return REFUSE, f"`shepherdr {cmd}` would reconfigure the live Shepherdr", None
    return None


# One row per intent: the programs it reads, and the rule over the unwrapped words after the program's name.
RULES = (
    (("hc", "herdr-core"), _hc),
    (("systemctl",), _systemctl),
    (("launchctl",), _launchctl),
    (("pkill", "killall"), _pkill),
    (("shepherdr",), _shepherdr),
)


def _judge(words, env, caller, look, shown, depth=0):
    words, env = _unwrap(list(words), env)
    if words is None:
        return OK
    if isinstance(words, tuple):   # a shell's -c line
        return _line(words[1], env, caller, look, shown, depth + 1) if depth < 8 else OK
    name = os.path.basename(words[0])
    for programs, rule in RULES:
        if name in programs:
            hit = rule(words[1:], env, look)
            if hit:
                return _verdict(hit, env, caller, shown)
    return OK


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


def _line(line, env, caller, look, shown, depth=0):
    for words in commands(line):
        if words[0] == "export":
            for w in words[1:]:
                a = _assign(w)
                if a:
                    env[a[0]] = a[1]
            continue
        if words[0] == "unset":
            for w in words[1:]:
                env.pop(w, None)
            continue
        v = _judge(words, dict(env), caller, look, shown, depth)
        if v.kind != RUN:
            return v
    return OK


def guard(command, caller, env=None, look=None):
    """The verdict on one command: an argv (what a PATH stand-in gets) or one shell line. caller: a Position. env: the
    environment it runs with (HC_SESSION, the guard's marks; os.environ by default). look(t) -> (herdr-core's record,
    screen text) for terminal t, either None when it can't be read; look None: no terminal is read."""
    if caller is Position.DEVELOPER:
        return OK
    env = dict(os.environ if env is None else env)
    if isinstance(command, str):
        return _line(command, env, caller, look, command)
    return _judge(command, env, caller, look, shlex.join(command)) if command else OK


# ---- the stand-in's adapter -------------------------------------------------------------------------------------

def live_look(t):
    """Terminal t's record (`hc get`) and screen (`hc read`), each None when it can't be read."""
    from .base import hc_json
    from .helper_wait import read_screen
    try:
        record = hc_json("get", t)
    except Exception:   # the guard fails to its old rules, never on a read
        record = None
    return (record if isinstance(record, dict) else None), (read_screen(t) if record else None)


def cmd_guard(words):
    """`shepherdr-task _guard <program> <args…>`: exit 0 to run it, 77 refused or held (the words on stderr), 3 when
    it can't decide (the stand-in's own sh rules decide then)."""
    try:
        v = guard(list(words), caller_of(), look=live_look)
    except Exception:
        return 3
    if v.kind == RUN:
        return 0
    sys.stderr.write(v.words.rstrip("\n") + "\n")
    return 77


def risky_sh():
    """RISKY as the stand-in's sh `risky` function: 0 when this call's words could match a rule."""
    lines = ["risky() {", '  case "$me" in']
    for name, words in RISKY.items():
        lines.append(f"    {name}) " + ("return 0 ;;" if words is None else f'w=" {" ".join(words)} " ;;'))
    lines += ["    *) return 1 ;;", "  esac", '  for a in "$@"; do case "$w" in *" $a "*) return 0 ;; esac; done',
              "  return 1", "}"]
    return "\n".join(lines)
