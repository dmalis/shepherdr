"""A tap on the service's link to herdr-core, for the timing harness (test/timing.py wire): the service starts
`$SHEPHERDR_HC connect` and speaks to it over a pipe (service/hc/client.ts); this program stands in for hc there, runs
the real `hc connect`, passes every byte both ways and counts the service's task-list reads as they really go.

    timing_tap.py connect ...      (the service's own call: hc is named by SHEPHERDR_HC)
    any other arguments            run the real hc, as it is (the service calls hc for labels and machine lists too)

Environment: TIMING_REAL_HC (the real hc), TIMING_TAP_LOG (a file: without it this is the real hc and nothing else).

The link starts as lines of JSON (the `hello`) and after its reply is framed (service/hc/protocol.ts: channel u32, kind u8,
length u32, payload). A `machine.exec` request whose argv holds the list reader's script (core/tasklists.js: it
imports hashlib) is one poll. Its bytes are the whole frames, headers too: the request going up, the response coming
down. One line per poll in the log: {"at": ms, "id", "on": the machine ("local" for here), "request": bytes, "response": bytes,
"up_total": every byte up so far, "down_total": every byte down so far}. A poll with no response yet is not logged."""
import json
import os
import signal
import struct
import subprocess
import sys
import threading
import time

HEADER = struct.Struct("<IBI")      # channel, kind, length: 9 bytes
DATA = 0


class Tap:
    """Counts the polls in the bytes that pass. feed(direction, bytes): "up" is the service's, "down" the core's."""

    def __init__(self, log):
        self.log = log
        self.framed = False
        self.buf = {"up": b"", "down": b""}
        self.pending = {}          # request id -> (the machine, its bytes)
        self.total = {"up": 0, "down": 0}
        self.lock = threading.Lock()

    def feed(self, direction, data):
        with self.lock:
            self.total[direction] += len(data)
            self.buf[direction] += data
            if not self.framed:
                self._lines(direction)
            if self.framed:
                self._frames(direction)

    def _lines(self, direction):
        buf = self.buf[direction]
        while b"\n" in buf and not self.framed:
            line, buf = buf.split(b"\n", 1)
            if direction == "down" and b'"framed":true' in line.replace(b" ", b""):
                self.framed = True           # everything after this reply is frames, both ways
        self.buf[direction] = buf
        if self.framed:
            self.buf["up"] = self.buf["up"] if direction == "down" else buf

    def _frames(self, direction):
        buf = self.buf[direction]
        while len(buf) >= HEADER.size:
            channel, kind, length = HEADER.unpack_from(buf)
            if len(buf) < HEADER.size + length:
                break
            payload, buf = buf[HEADER.size:HEADER.size + length], buf[HEADER.size + length:]
            if channel == 0 and kind == DATA:
                self._message(direction, payload, HEADER.size + length)
        self.buf[direction] = buf

    def _message(self, direction, payload, size):
        try:
            msg = json.loads(payload)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        if direction == "up" and msg.get("method") == "machine.exec":
            params = msg.get("params") or {}
            if any("import hashlib" in str(a) for a in params.get("argv") or []):
                self.pending[msg.get("id")] = (params.get("on") or "local", size)
        elif direction == "down" and msg.get("id") in self.pending and ("result" in msg or "error" in msg):
            on, request = self.pending.pop(msg["id"])
            line = {"at": time.time() * 1000, "id": msg["id"], "on": on, "request": request, "response": size,
                    "up_total": self.total["up"], "down_total": self.total["down"]}
            with open(self.log, "a") as f:
                f.write(json.dumps(line) + "\n")


def main():
    real, log = os.environ["TIMING_REAL_HC"], os.environ.get("TIMING_TAP_LOG")
    if sys.argv[1:2] != ["connect"] or not log:
        os.execv(real, [real, *sys.argv[1:]])
    child = subprocess.Popen([real, *sys.argv[1:]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    tap = Tap(log)
    signal.signal(signal.SIGTERM, lambda *_: (child.kill(), os._exit(0)))

    def up():
        try:
            while True:
                data = os.read(0, 1 << 16)
                if not data:
                    break
                tap.feed("up", data)
                child.stdin.write(data)
                child.stdin.flush()
        except (OSError, ValueError):
            pass
        finally:
            try:
                child.stdin.close()
            except OSError:
                pass

    threading.Thread(target=up, daemon=True).start()
    while True:
        data = os.read(child.stdout.fileno(), 1 << 16)
        if not data:
            break
        tap.feed("down", data)
        os.write(1, data)
    return child.wait()


if __name__ == "__main__":
    sys.exit(main())
