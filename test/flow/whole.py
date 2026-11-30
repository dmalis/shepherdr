"""A flow run's JSON files, only ever read whole (test/test_flow.py, dmalis/shepherdr#585). The fake core and GitHub
(test/flow/hc, test/flow/gh), shepherdr-task and the test read and write the same files at once from different processes:
a file written in place can be read half done, and a fake that took that for an empty file answered wrong (no
terminals, one passing check) or the test's setup failed on it. write() puts a whole file in place at once, from a
temporary file of the writer's own; read() reads it again until it is whole, and never takes half a file for none."""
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
