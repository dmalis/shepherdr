"""The one log of shepherdr-task's processes (layer 4b, docs/specs/layers/4-install-health.md): every process writes
through info, warn and error. One JSON line each, the same format as the service's (service/logs.ts;
test/fixtures/log-line.json): at, level, proc, pid, task, cause, msg, then the caller's own fields.

- task: the task the line is about, or null. cause: why it happened (an error, a schedule's reason, who stopped it).
- Secrets are redacted: a field named like one, and a text shaped like one.
- The file is tasks.jsonl in the state folder's logs/ (beside a test's own SHEPHERDR_TASK_STORE). It is bounded: at
  MAX_BYTES it moves to .1 (and .1 to .2, KEEP older files in all). Several processes write at once, so each line is
  opened, rotated if needed and appended under the file's lock.
- setup(proc, echo=True): a long-running process also says each line on its own output (herdr-core's terminal).
- Logging never raises and never stops the work it records.

Not here: records Shepherdr reads back (the task lists, the stall history) and another program's captured output (an
after-merge command's, a setup's, an install's)."""
import functools
import json
import logging
import os
import re
import sys
import time
import traceback

from . import durable

NAME = "tasks.jsonl"
MAX_BYTES = 2 * 1024 * 1024
KEEP = 2
TEXT = 8000          # a longer text is cut, so one line can't be the whole bound
LOCK_S = 2           # a writer that can't take the lock still appends; it only doesn't rotate
DEPTH = 6            # a field nested deeper is left out (a value that holds itself ends here)

# the same rules as service/logs.ts's; test/fixtures/log-line.json's cases hold both to them
SECRET_NAME = re.compile(r"(token|secret|password|passwd|authorization|cookie|api[-_]?key|private[-_]?key)$", re.I)
SECRET_FLAG = re.compile(r"^--[\w-]{0,64}(?:token|password|passwd|secret|key)$", re.I)   # in an argv list, the next item is it
_VALUE = r"""(?:"[^"]*"|'[^']*'|[^\s"']+)"""
_SCHEME = r"(?:bearer|basic|token|digest|bot|apikey|oauth)"
SECRET_TEXT = tuple((re.compile(shape, re.I), to) for shape, to in (
    (r"\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}", r"\1 [redacted]"),
    # an Authorization header, its scheme kept
    (r"""(authorization["']?\s*[:=]\s*["']?(?:""" + _SCHEME + r"""\s+)?)(?!""" + _SCHEME + r"""\s|\[redacted\])[^\s"',\[]+""", r"\1[redacted]"),
    # a URL's query parameter ends at the next &
    (r"""([?&][\w.-]{0,64}(?:token|secret|password|passwd|key)=)(?!\[redacted\])[^&\s"']+""", r"\1[redacted]"),
    # --token VALUE, --token=VALUE, and '--token', 'VALUE' in a printed argv
    (r"""(--[\w-]{0,64}(?:token|password|passwd|secret|key)(?:=|["']?\s*,\s*|\s+))(?!\[redacted\])""" + _VALUE, r"\1[redacted]"),
    # TOKEN=VALUE, AWS_SECRET_ACCESS_KEY=VALUE
    (r"((?:token|secret|password|passwd|key)=)(?!\[redacted\])" + _VALUE, r"\1[redacted]"),
    # "password": "VALUE" in a printed body
    (r"""(["'][\w.-]{0,64}(?:token|secret|password|passwd|api[-_]?key|private[-_]?key)["']\s*:\s*)(["'])(?!\[redacted\])[^"']*["']""",
     r"\1\2[redacted]\2"),
    (r"\b(?:sk-[A-Za-z0-9_-]{16,}|sk_[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[abprs]-[A-Za-z0-9-]{10,})",
     "[redacted]"),
    (r"(://)[^/\s:@]+:[^/\s@]+@", r"\1[redacted]@"),
))

_LEVELS = {logging.INFO: "info", logging.WARNING: "warn", logging.ERROR: "error"}
_proc, _echo = "shepherdr-task", False


def setup(proc, echo=False):
    """Names this process on its lines; echo: also write each line to its own output."""
    global _proc, _echo
    _proc, _echo = proc, echo


def crashes(main):
    """The command line's entry (cli.main): names the process by its command, and a crash leaves a line with its cause
    and traceback (a detached run's is seen by no one else)."""
    @functools.wraps(main)
    def run(*a, **k):
        argv = sys.argv[1:]
        setup(next((x for i, x in enumerate(argv) if not x.startswith("-") and (i == 0 or argv[i - 1] != "--on")),
                   "shepherdr-task"))
        try:
            return main(*a, **k)
        except BrokenPipeError:   # its reader went away (… | head): not a crash
            raise
        except Exception as e:
            error("crashed", cause=e, trace=traceback.format_exc())
            raise
    return run


def folder():
    """Where the logs are on this machine now."""
    store = os.environ.get("SHEPHERDR_TASK_STORE")
    if store:
        return os.path.join(store, ".logs")
    from . import base   # here, not at the top: base writes through this module
    return os.path.join(base.WHERE.roots["state"], "logs")


def path():
    return os.path.join(folder(), NAME)


def info(msg, task=None, cause=None, folder=None, **fields):
    _write(logging.INFO, msg, task, cause, folder, fields)


def warn(msg, task=None, cause=None, folder=None, **fields):
    _write(logging.WARNING, msg, task, cause, folder, fields)


def error(msg, task=None, cause=None, folder=None, **fields):
    _write(logging.ERROR, msg, task, cause, folder, fields)


def redact(text):
    """The text with its credential-shaped parts replaced. A caller that cuts a text redacts it first: a cut secret has
    lost its shape."""
    for shape, to in SECRET_TEXT:
        text = shape.sub(to, text)
    return text


def _clean(v, depth=0):
    """A value as it may be logged: secrets redacted, a long text cut."""
    if isinstance(v, str):
        v = redact(v)
        return v[:TEXT] + "…" if len(v) > TEXT else v
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if depth >= DEPTH:
        return "…"
    if isinstance(v, dict):
        return {str(k): "[redacted]" if SECRET_NAME.search(str(k)) else _clean(x, depth + 1) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        items = list(v)
        return ["[redacted]" if i and isinstance(items[i - 1], str) and SECRET_FLAG.match(items[i - 1])
                else _clean(x, depth + 1) for i, x in enumerate(items)]
    return _clean(str(v), depth + 1)


class _Json(logging.Formatter):
    def format(self, record):
        task, cause, fields = record.line
        if isinstance(cause, BaseException):
            cause = f"{type(cause).__name__}: {cause}"
        t = record.created
        out = {"at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".%03dZ" % (int(t * 1000) % 1000),
               "level": _LEVELS[record.levelno], "proc": _proc, "pid": record.process, "task": _clean(task),
               "cause": _clean(cause), "msg": _clean(record.getMessage())}
        for k, v in _clean(fields).items():
            out.setdefault(k, v)
        return json.dumps(out, ensure_ascii=False)


class _File(logging.Handler):
    def emit(self, record):
        try:
            text = self.format(record) + "\n"
            if _echo:
                try:
                    sys.stdout.write(text)
                    sys.stdout.flush()
                except (OSError, ValueError):
                    pass
            where = record.folder or folder()
            file = os.path.join(where, NAME)
            os.makedirs(where, exist_ok=True)
            with durable.Lock(file + ".lock", wait=LOCK_S) as lock:
                if lock.held:
                    _rotate(file, len(text.encode("utf-8", "replace")))
                with open(file, "a", encoding="utf-8", errors="replace", opener=_owner_only) as f:
                    f.write(text)
        except Exception:  # noqa: BLE001 - a log line never stops the work it records
            pass


def _owner_only(path, flags):
    """The log file is its owner's alone, one an older run left wider included."""
    fd = os.open(path, flags, 0o600)
    if os.fstat(fd).st_mode & 0o077:
        os.fchmod(fd, 0o600)
    return fd


def _rotate(file, more):
    """Moves the file along when `more` bytes would take it past the bound. Called under its lock."""
    try:
        if os.path.getsize(file) + more <= MAX_BYTES:
            return
    except OSError:
        return
    for n in range(KEEP, 0, -1):
        older = f"{file}.{n - 1}" if n > 1 else file
        if os.path.exists(older):
            durable.move(older, f"{file}.{n}")


_handler = _File()
_handler.setFormatter(_Json())
_logger = logging.getLogger("shepherdr")
_logger.setLevel(logging.INFO)
_logger.propagate = False
_logger.handlers = [_handler]


def _write(level, msg, task, cause, where, fields):
    try:
        _logger.log(level, "%s", msg, extra={"line": (task, cause, fields), "folder": where})
    except Exception:  # noqa: BLE001
        pass
