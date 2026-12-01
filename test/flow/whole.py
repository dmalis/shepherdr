"""A flow run's JSON files, only ever read whole (test/test_flow.py, dmalis/shepherdr#585). The fake core and GitHub
(test/flow/hc, test/flow/gh), shepherdr-task and the test read and write the same files at once from different processes:
a file written in place can be read half done, and a fake that took that for an empty file answered wrong (no
terminals, one passing check) or the test's setup failed on it. write() puts a whole file in place at once, from a
temporary file of the writer's own; read() reads it again until it is whole, and never takes half a file for none.

The logs (calls.jsonl, sends.jsonl, gh-calls.jsonl) grow a line at a time instead: append() writes each line in one
call, and lines()/rows() take only the lines that end in a newline. A line still being written isn't whole yet: it is
read on the next pass, never parsed half done (a JSONDecodeError failed a pull request's check). A whole line that
doesn't parse still fails."""
import fcntl
import json
import os
import threading
import time

_NONE = object()
WAIT_S = 2  # a file still not whole after this long is broken, not being written: the read fails


def write(path, data, **dump):
    """The file replaced whole by data (json.dump's options in dump)."""
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, **dump)
    os.replace(tmp, path)


def read(path, default=_NONE):
    """The file's data once whole; default when there is no file (else FileNotFoundError)."""
    until = time.monotonic() + WAIT_S
    while True:
        try:
            with open(path) as f:
                return json.load(f)
        except FileNotFoundError:
            if default is _NONE:
                raise
            return default
        except ValueError:
            if time.monotonic() >= until:
                raise
            time.sleep(0.02)


def append(path, entry, **dump):
    """entry as one line at the log's end (json.dumps's options in dump), in one write under the file's lock."""
    data = (json.dumps(entry, **dump) + "\n").encode()
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        os.write(fd, data)
    finally:
        os.close(fd)  # closing drops the lock


def lines(path):
    """The log's whole lines, as text with their newline; a last line without one is still being written and left
    out. FileNotFoundError when there is no log."""
    with open(path) as f:
        return [x for x in f if x.endswith("\n")]


def rows(path):
    """Each whole, non-blank line of the log, parsed."""
    return [json.loads(x) for x in lines(path) if x.strip()]
