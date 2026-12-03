"""The owner (layer 5b, docs/specs/layers/5b-the-owner.md): the one long-running process per machine that answers
the task store's calls over a local API, JSON over HTTP on a Unix socket in the store's folder. It is the scheduler
(shepherdr-automations), behind the switch `task-owner` (off). Part 1 serves the reads, tasks and find, from memory;
the store's writer (store.Store) moves in with part 2, and caller() with part 3.

- serve() / keep(): the API on its socket, mode 0600; each connection's peer is read from the kernel, and another
  Unix user, or a peer the kernel can't name, is refused.
- Memory: the storage port's adapter the owner reads from (task_store's JsonFiles and MemoryLists are the others):
  each list parsed once, again only when its file changed.
- call(): the client. Down when nobody answers (task_store then reads the files, read-only); Refused, or Fail with
  the owner's words, for an answer that refuses.
- fence() / unfence() / admitted(): the rollback's mark, and the one lock that admits a start of the owner
  (scheduler.ensure_scheduler) one at a time with it."""

import asyncio
import contextlib
import http.client
import json
import os
import socket
import struct
import sys
import threading
import urllib.parse

from . import durable, store
from .base import Fail

SWITCH = "task-owner"
API = 1
SOCKET = ".owner.sock"
FENCE = "rollback"              # in the state folder (state_path), outside every store a rollback swaps
START_LOCK = "owner-start.lock"
SOCKET_MAX = 100        # bytes: a Unix socket's path (104 on macOS, 108 on Linux, with room to spare)
CONNECT_S = 2           # a client's wait for the owner to take its call
ANSWER_S = 30           # ... and for its answer (a big list's)
START_WAIT_S = 30       # ensure_scheduler's wait for a start already under way

SERVING = None          # in the owner: its Memory, which this process's reads use (task_store)
_woken = False          # a client asked for the owner once already (wake)


class Down(Exception):
    """The owner didn't answer: no socket, nobody listening, an answer cut off, or a route it doesn't know (an older
    owner). A read then comes from the files."""


class StartBusy(Fail):
    """Another look-and-start of the owner held its lock past START_WAIT_S."""


class Refused(Fail):
    """The owner refused this caller (another Unix user, or one the kernel can't name)."""


def on():
    from .base import plugin_opted_in
    return plugin_opted_in(SWITCH)


def _beside(name):
    return os.path.join(store.STORE, name)


def socket_path():
    return _beside(SOCKET)


def state_path(name):
    """The rollback's mark and the start lock: in the channel's state folder, never inside a store the rollback
    swaps for its staged copy (a mark there would go with the swapped folder, and a start get through). Beside a
    test's own store, outside it too."""
    from .base import WHERE
    if os.path.realpath(store.STORE) != os.path.realpath(WHERE.path("tasks")):
        return os.path.join(os.path.dirname(store.STORE.rstrip(os.sep)), name)
    return os.path.join(WHERE.roots["state"], name)


# ---- memory ---------------------------------------------------------------------------------

def _stamp(path):
    st = os.stat(path)
    return st.st_ino, st.st_size, st.st_mtime_ns


class Memory:
    """The task lists from memory: each parsed once, and again only when its file's stamp (inode, size, modification
    time) changed. A save is a rename over the list (durable), so every save changes it; a list's archive changes its
    archive_len, so the list's stamp covers the archive too. Writes go to the files (JsonFiles: store.Store) until
    part 2 moves the writer in."""

    def __init__(self):
        self._lists = {}        # path -> [stamp, the list or None (not a task list), its set-aside tasks or None]
        self._lock = threading.Lock()
        self.parsed = 0

    def _entry(self, path):
        try:
            stamp = _stamp(path)
        except OSError:
            return None
        with self._lock:
            hit = self._lists.get(path)
        if hit is None or hit[0] != stamp:
            d = store.read_list(path)
            hit = [stamp, d if store.is_task_list(d) else None, None]
            with self._lock:
                self.parsed += 1
                self._lists[path] = hit
        return hit

    def lists(self, archived=False):
        """Every task list (no lock), as JsonFiles.lists. What it returns is memory's own: task_store copies each
        task it hands out."""
        names = sorted(f for f in os.listdir(store.STORE) if f.endswith(".json")) if os.path.isdir(store.STORE) else []
        paths = [os.path.join(store.STORE, f) for f in names]
        with self._lock:
            for gone in set(self._lists) - set(paths):
                del self._lists[gone]
        out = []
        for p in paths:
            hit = self._entry(p)
            if not hit or hit[1] is None:
                continue
            d = hit[1]
            if archived and d.get("archive"):
                if hit[2] is None:
                    hit[2] = store.set_aside_tasks(p, d)
                d = dict(d, tasks=d["tasks"] + hit[2])
            out.append(d)
        return out

    def edit(self, prefix, fn, wait=None, bring=None):
        from .task_store import CHANGE_WAIT, JsonFiles
        return JsonFiles().edit(prefix, fn, wait=CHANGE_WAIT if wait is None else wait, bring=bring)


# ---- the server -----------------------------------------------------------------------------

def peer(sock):
    """(pid, uid) of the process at the other end of a Unix socket, from the kernel; None when it can't say."""
    try:
        if hasattr(socket, "SO_PEERCRED"):          # Linux: struct ucred
            pid, uid, _gid = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            return pid, uid
        if sys.platform == "darwin":                # SOL_LOCAL 0: LOCAL_PEERCRED 1 (struct xucred), LOCAL_PEERPID 2
            _version, uid = struct.unpack_from("Ii", sock.getsockopt(0, 1, 76))
            return struct.unpack("i", sock.getsockopt(0, 2, 4))[0], uid
    except (OSError, struct.error):
        return None
    return None


REASONS = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 500: "Internal Server Error"}


def answer(memory, method, target):
    """(status, body) for one request: the API's routes, read from memory."""
    from . import task_store
    from .scheduler import script_hash
    url = urllib.parse.urlsplit(target)
    q = dict(urllib.parse.parse_qsl(url.query))
    if method != "GET":
        return 404, {"error": f"No route {method} {url.path}."}
    try:
        if url.path == "/v1/health":
            return 200, {"api": API, "pid": os.getpid(), "hash": script_hash()}
        if url.path == "/v1/tasks":
            return 200, {"tasks": task_store.tasks(q.get("scope") or None, storage=memory,
                                                   archived=q.get("archived") == "1")}
        if url.path == "/v1/find":
            return 200, {"task": task_store.find(q.get("id") or "", storage=memory)}
    except Fail as e:
        return 400, {"error": str(e)}
    return 404, {"error": f"No route {url.path}."}


class Server:
    """The API on its socket, served by a thread of its own (the scheduler's round goes on beside it)."""

    def __init__(self, path, memory, peer):
        self.path, self.memory, self.peer = path, memory, peer
        self.served = 0
        self.loop = self._server = None
        self._ready = threading.Event()
        self._error = None

    def start(self):
        sock = _bind(self.path)
        self._thread = threading.Thread(target=self._run, args=(sock,), name="owner", daemon=True)
        self._thread.start()
        self._ready.wait(10)
        if self._error:
            raise Fail(f"The owner can't serve {self.path}: {self._error}")
        return self

    def _run(self, sock):
        self.loop = asyncio.new_event_loop()
        try:
            self._server = self.loop.run_until_complete(asyncio.start_unix_server(self._handle, sock=sock))
        except Exception as e:  # never stops the scheduler: start() says so
            self._error = e
            self._ready.set()
            return
        self._ready.set()
        self.loop.run_forever()
        self.loop.close()

    async def _handle(self, reader, writer):
        try:
            who = self.peer(writer.get_extra_info("socket"))
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
            method, target = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ")[:2]
            if who is None:
                status, body = 403, {"error": "Refused: the owner can't tell who is calling."}
            elif who[1] != os.getuid():
                status, body = 403, {"error": f"Refused: process {who[0]} runs as another user."}
            else:
                try:
                    status, body = await self.loop.run_in_executor(None, answer, self.memory, method, target)
                except Exception as e:  # the owner goes on
                    status, body = 500, {"error": f"{type(e).__name__}: {e}"}
            self.served += 1
            data = json.dumps(body).encode()
            writer.write(f"HTTP/1.1 {status} {REASONS[status]}\r\nContent-Type: application/json\r\n"
                         f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode() + data)
            await writer.drain()
        except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            writer.close()

    def close(self):
        """Stops answering and removes its socket (only its own: a later owner's is left)."""
        if self.loop and not self.loop.is_closed():
            def stop():
                self._server.close()
                self.loop.stop()
            with contextlib.suppress(RuntimeError):
                self.loop.call_soon_threadsafe(stop)
            self._thread.join(5)
        with contextlib.suppress(OSError):
            if self._inode is not None and os.stat(self.path).st_ino == self._inode:
                os.remove(self.path)

    _inode = None


def _bind(path):
    """A listening socket at path, its user's only from the first connection: bound under a temp name beside it,
    made 0600, then renamed over path (a socket an earlier owner left there included)."""
    if len(os.fsencode(path)) > SOCKET_MAX:
        raise Fail(f"The owner's socket path is too long for a Unix socket ({path}).")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}"
    with contextlib.suppress(OSError):
        os.remove(tmp)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.bind(tmp)
        os.chmod(tmp, 0o600)
        sock.listen(64)
        durable.move(tmp, path)
    except OSError as e:
        sock.close()
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise Fail(f"The owner can't serve {path}: {e}")
    return sock


def serve(path=None, memory=None, peer=peer):
    """The API served at path (the store's socket) from memory -> its Server, already answering."""
    srv = Server(path or socket_path(), memory or Memory(), peer)
    srv.start()
    srv._inode = os.stat(srv.path).st_ino
    return srv


def keep(srv, say=print):
    """The scheduler's own: serves while the switch is on (srv: what it serves now, or None) -> what it serves now. A
    socket it can't serve is said, and the scheduler goes on."""
    global SERVING
    if not on():
        if srv:
            srv.close()
        SERVING = None
        return None
    if srv:
        return srv
    try:
        srv = serve()
    except Fail as e:
        say(f"owner: {e}")
        return None
    SERVING = srv.memory
    say(f"owner: serving {srv.path}")
    return srv


# ---- the client -----------------------------------------------------------------------------

class _Conn(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("owner", timeout=CONNECT_S)
        self._path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(CONNECT_S)
        self.sock.connect(self._path)
        self.sock.settimeout(ANSWER_S)


def call(route, params=None):
    """The owner's answer to GET route?params -> its JSON. Down when it doesn't answer; Refused when it refuses this
    caller; Fail with its words for a call it refuses."""
    q = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
    conn = _Conn(socket_path())
    try:
        conn.request("GET", route + (f"?{q}" if q else ""))
        r = conn.getresponse()
        status, raw = r.status, r.read()
    except (OSError, http.client.HTTPException) as e:
        raise Down(str(e))
    finally:
        conn.close()
    try:
        body = json.loads(raw)
    except ValueError:
        raise Down(f"the owner's answer isn't JSON ({status})")
    if status == 200:
        return body
    if status == 403:
        raise Refused(body.get("error") or "Refused by the owner.")
    if status == 400:
        raise Fail(body.get("error") or "Refused by the owner.")
    raise Down(body.get("error") or str(status))


def wake():
    """A client found the owner down: start it (once per process, quietly); this call reads the files."""
    global _woken
    if _woken:
        return
    _woken = True
    try:
        from .scheduler import ensure_scheduler
        ensure_scheduler(quiet=True)
    except Exception:  # a read never fails for it
        pass


def ask(route, params=None):
    """For task_store's reads: the owner's answer when the switch is on and this process isn't the owner; None when
    the read is this process's own (off, in the owner, or the owner down: then it is woken)."""
    if SERVING is not None or not on():
        return None
    try:
        return call(route, params)
    except Down:
        wake()
        return None


# ---- the rollback's fence, and starts ---------------------------------------------------------

def fenced():
    """Why the rollback's fence is up, or None."""
    try:
        with open(state_path(FENCE)) as f:
            return (json.load(f) or {}).get("why") or "a rollback"
    except FileNotFoundError:
        return None
    except (OSError, ValueError, AttributeError):
        return "a rollback (its mark can't be read)"


@contextlib.contextmanager
def admitted(wait=START_WAIT_S):
    """ensure_scheduler's look-and-start, one at a time with the fence -> why the fence is up, or None. A store folder
    that can't hold the lock (a read-only sandbox) still sees the mark."""
    try:
        lock = durable.Lock(state_path(START_LOCK), wait=wait, read_only=True)
    except OSError:
        lock = None
    try:
        if lock is not None and lock.f is not None and not lock.held:
            raise StartBusy("Another start of the scheduler is under way.")
        yield fenced()
    finally:
        if lock is not None:
            lock.close()


def fence(why):
    """The rollback's mark: no start of the owner from here on (ensure_scheduler, a client's or the timer's). Waits
    for a start already admitted to finish, then saves the mark and confirms it on disk: a folder sync that fails
    raises (OSError), and the rollback doesn't go on."""
    path = state_path(FENCE)
    with durable.Lock(state_path(START_LOCK)):
        durable.write_json(path, {"why": why}, sync=True)
        durable.confirm_dir(os.path.dirname(path))


def unfence():
    """The mark lifted: the owner may start again."""
    with durable.Lock(state_path(START_LOCK)):
        with contextlib.suppress(FileNotFoundError):
            os.remove(state_path(FENCE))
