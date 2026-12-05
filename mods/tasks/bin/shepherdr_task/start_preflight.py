"""The Start gate's preflight (dmalis/shepherdr "Checks preflight before start"; VISION.md promise 1): before a task's
worker starts, what its brief and settings require is looked for here, and what is missing is said at once, with who
can provide it, instead of the worker finding out late.

The stall sweep of Dec 2-5 found required checks with no usable path: Assistants ran read-only checks by hand for
their tasks, a worker inside the execution boundary could not reach the Docker socket its tests needed, and a research
task (no commit of its own) asked twice how to review its work, then handed in without a round.

- **What it reads:** the brief's check commands (a backticked command on a line about checks, tests, lint or a build:
  its first word must be a program here), the setup command its settings run before the agent (Settings › Tasks ›
  Before the agent starts), services the brief names (Docker, Postgres) and socket paths, and whether the worker runs
  inside the execution boundary (launch.wall_policy: its own /run, /home hidden, DOCKER_HOST dropped), where a socket
  outside can't be reached.
- **Advice, not a hold** (decided with the Assistant): the brief is read by words, so a miss or a false alarm is
  possible, and a worker can do the rest of its work first. Nothing is held; each item is said in the start's answer,
  kept on the task (`preflight`) and put in the worker's brief.
- **A research task with Review on:** a brief that says to commit nothing is reviewed on its artifact, pinned by
  version (research_review.py, the no-product-commit review policy). Its brief says how, in a worktree too, and with
  Herdr starting reviewers too, where a no-commit round has no commit to start one on.

`find(s, t, argv)` is the one entry; `words(items)` the one way they are said.
"""

import os
import re
import shutil
import socket

PERSON, ASSISTANT = "the person", "your Assistant"
CHECK_LINE = re.compile(r"\b(check|checks|checked|test|tests|lint|build|typecheck|verify|run)\b", re.I)
SPAN = re.compile(r"`([^`\n]+)`")
PROGRAM = re.compile(r"^[A-Za-z][\w.+-]*$")
SOCK = re.compile(r"(?<![\w.~-])(/[\w./@-]+\.sock)\b")
SHELL_WORDS = {"cd", "export", "source", "set", "unset", "echo", "true", "false", "test", "exit", "env", "sudo", "time",
               "then", "if", "for", "do", "done", "fi", "while", "and", "or", "not", "the", "a", "an", "with", "only"}
# only words that say the whole task commits nothing ("never commit secrets" is no research task)
RESEARCH = re.compile(r"\bresearch[- ]only\b|\bcommit nothing\b|\bchange no files\b"
                      r"|\b(?:don't|do not|never) commit(?: anything)?\s*(?:[.,;:)]|$)", re.I | re.M)
SYSTEM_DOCKER = "/var/run/docker.sock"
HIDDEN = ("/run/", "/var/run/", "/tmp/", "/home/", "/Users/")   # what the boundary gives a fresh view of, or hides


def find(s, t, argv=None):
    """[{"what", "why", "who"}]: each thing the task's brief or settings require that isn't usable for its worker."""
    from .launch import wall_policy
    try:
        walled = bool(wall_policy()[2])
    except Exception:   # noqa: BLE001: no policy to read: as outside
        walled = False
    prompt = t.get("prompt") or ""
    folders = [f for f in (t.get("worktree"), s.loc.get("folder")) if f]
    out, seen = [], set()

    def add(what, why, who):
        if what not in seen:
            seen.add(what)
            out.append({"what": what, "why": why, "who": who})

    for name in tools(prompt, setup(s, t)):
        if not have(name, folders):
            add(name, f"a check its brief or settings run uses {name}, and it isn't installed here",
                f"{PERSON} installs it, or {ASSISTANT} runs that check where it is")
    text = prompt.lower()
    docker = docker_socket()
    if re.search(r"\bdocker\b", text):
        if not docker:
            add("Docker", "its brief names Docker, and Docker isn't running here (no socket)",
                f"{PERSON} starts Docker, or {ASSISTANT} runs that check where Docker runs")
        elif walled:
            add("Docker", "its brief names Docker, and its worker runs inside the execution boundary, which hides "
                "Docker's socket", f"{ASSISTANT} runs that check outside the boundary")
    if re.search(r"\b(postgres|postgresql|psql)\b", text) and not (postgres_here(folders) or (docker and not walled)):
        add("Postgres", "its brief names Postgres, and none runs here (nothing on 127.0.0.1:5432, no Postgres "
            "programs, no Docker to start one)", f"{PERSON} starts one, or {ASSISTANT} runs that check where one runs")
    for path in SOCK.findall(prompt):
        path = os.path.expanduser(path)
        if not os.path.exists(path):
            add(path, f"its brief names the socket {path}, and nothing listens there",
                f"{PERSON} starts the service behind it, or {ASSISTANT} runs that check where it runs")
        elif walled and path.startswith(HIDDEN):
            add(path, f"its brief names the socket {path}, and its worker runs inside the execution boundary, which "
                "hides it", f"{ASSISTANT} runs that check outside the boundary")
    return out


def research(t):
    """Its brief says it commits nothing (a research task): its work is an artifact."""
    return bool(RESEARCH.search(t.get("prompt") or ""))


def tools(prompt, setup_cmd=None):
    """The programs the brief's check commands and the settings' setup command start, in order."""
    names = []
    for line in prompt.splitlines():
        if not CHECK_LINE.search(line):
            continue
        for span in SPAN.findall(line):
            names.append(program(span, need_args=True))
    if setup_cmd:
        names.append(program(setup_cmd))
    return [n for i, n in enumerate(names) if n and n not in names[:i]]


def program(cmd, need_args=False):
    """The program a command starts, or None: NAME=value words skipped; a path, a placeholder, a lone word
    (need_args: likely a name in the code, not a command) or a shell word is none."""
    words = cmd.strip().split()
    while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
        words.pop(0)
    if not words or (need_args and len(words) < 2):
        return None
    w = words[0]
    if not PROGRAM.match(w) or w.lower() in SHELL_WORDS or w.endswith((".py", ".ts", ".js", ".md", ".json")):
        return None
    return w


def have(name, folders=()):
    """name runs here: on PATH, or in a folder's own .venv/bin or node_modules/.bin."""
    if shutil.which(name):
        return True
    return any(os.access(os.path.join(f, sub, name), os.X_OK) for f in folders for sub in (".venv/bin", "node_modules/.bin"))


def setup(s, t):
    """Settings › Tasks › Before the agent starts, for its space, or None."""
    try:
        from .settings import settings_for
        return str(settings_for(s, t.get("space"))["tasks"].get("setup") or "").strip() or None
    except Exception:   # noqa: BLE001: no settings to read: none
        return None


def docker_socket():
    """Docker's socket here, or None: DOCKER_HOST's, the system's or the rootless one."""
    host = os.environ.get("DOCKER_HOST") or ""
    if host.startswith("tcp://"):
        return host
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    for p in (host[len("unix://"):] if host.startswith("unix://") else "", SYSTEM_DOCKER,
              os.path.join(run, "docker.sock")):
        if p and os.path.exists(p):
            return p
    return None


def postgres_here(folders=()):
    """A Postgres answers on 127.0.0.1:5432, or its programs are here to start one."""
    if any(have(n, folders) for n in ("postgres", "pg_ctl", "initdb")):
        return True
    try:
        with socket.create_connection(("127.0.0.1", 5432), timeout=0.3):
            return True
    except OSError:
        return False


def words(items):
    """The items said in one paragraph: the start's answer and the brief. "" for none."""
    if not items:
        return ""
    return ("Missing before it starts (Shepherdr's preflight of its brief and settings; advice, the start went ahead): "
            + "; ".join(f"{i['what']}: {i['why']} ({i['who']})" for i in items) + ".")


def brief_words(s, t):
    """The brief's paragraph: what is missing, and what the worker does about it."""
    said = words(t.get("preflight"))
    if not said:
        return ""
    import shlex
    from .launch import own_path
    return (said + f" Do the rest of the work first; for a check that can't run here, ask your Assistant once with "
            f"`{own_path()} ask {s.ref(t)} --folder {shlex.quote(s.loc['folder'])}`, naming it, instead of working "
            "around it, and name it in your ready details if it never ran.")
