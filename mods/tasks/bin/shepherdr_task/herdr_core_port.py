"""The herdr-core port (layer 3b, docs/specs/layers/3b-split-and-ports.md, 6.1): what the engine asks of herdr-core, as one small
interface with two adapters: HcCore, the real one (hc), and MemoryCore (test/memory_ports.py). A module rebuilt from
layer 5 on takes `core` as an argument; the program's edge passes it HcCore(). Every call goes through the engine's own
doors (base.run's guard, base.hc_json, carry_over.rpc), so a task's terminal is still refused the live session."""

import base64
import json
import subprocess

from .base import Fail, guard, hc_json, run, SESSION
from .carry_over import rpc


class HcCore:
    """herdr-core as it is, through hc and its API (`hc connect`). `session`: the one the API calls go to."""

    def __init__(self, session=None):
        self.session = session or SESSION

    def terminals(self, all=False):
        """The terminals' records; with `all`, the finished ones too."""
        d = hc_json("ls", *(["--all"] if all else []))
        return (d.get("terminals") or []) if isinstance(d, dict) else []

    def terminal(self, ref):
        """One terminal's record, or None."""
        d = hc_json("get", ref)
        return d if isinstance(d, dict) else None

    def status(self, ref):
        """What the terminal reports (its status), or None where it is unknown or gone."""
        return (self.terminal(ref) or {}).get("status")

    def label(self, ref, labels):
        """Sets labels ({key: value}, a None value removes the key): True when herdr-core took them."""
        return run(["hc", "label", ref, *[f"{k}={'' if v is None else v}" for k, v in labels.items()]]).returncode == 0

    def send(self, ref, text):
        """Pastes text into the terminal and presses Enter: True when it went (never forced into a blocked program)."""
        return run(["hc", "send", ref, text]).returncode == 0

    def kill(self, ref):
        return run(["hc", "kill", ref]).returncode == 0

    def events(self, terminal=None):
        """What changes, as `hc events --json` prints it: one record per change, in order, until herdr-core's stream ends
        or the caller closes this. A caller holds no snapshot here: after the stream ends, or a record of type `missed`
        (changes it didn't send), it reads terminals() again (service/hub.ts, which replaces its own list on `missed`, is
        TypeScript and stays where it is)."""
        guard(["hc"])
        p = subprocess.Popen(["hc", "events", "--json", *(["--terminal", terminal] if terminal else [])],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True)
        try:
            for line in p.stdout:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue
        finally:
            p.kill()
            p.wait()

    def _call(self, method, params, timeout=60):
        """One API call's result, or None where herdr-core didn't answer (`hc connect` failed or said nothing). The guard's
        refusal (a terminal reaching another session's core) is not a missing answer: it raises, with its reason."""
        guard(["hc"])
        try:
            return rpc(self.session, [(method, params)], timeout=timeout)[0]
        except Fail:
            return None

    def doc_get(self, name, on=None):
        """A document: {value, version}, or None where there is none (or herdr-core didn't answer)."""
        d = self._call("doc.get", {"name": name, **({"on": on} if on else {})})
        return None if not isinstance(d, dict) or "error" in d else d

    def doc_set(self, name, value, version, on=None):
        """Writes a document at the version read: {version: the new one}, or {error: …} when it changed since or herdr-core
        didn't answer (kind "unreachable": the write may or may not have gone, so read again)."""
        d = self._call("doc.set", {"name": name, "value": value, "version": version, **({"on": on} if on else {})})
        return d if d is not None else {"error": {"kind": "unreachable", "message": "herdr-core didn't answer"}}

    def machines(self):
        """The machines added here, each with its state."""
        d = self._call("machine.list", {})
        return [] if not isinstance(d, dict) or "error" in d else d.get("machines") or []

    def exec(self, argv, on=None, timeout=60):
        """Runs a program with no terminal, here or on a machine `on`: {code, stdout, stderr, truncated} with the output as
        text. herdr-core cuts it at 8 MiB and says `truncated`; a caller that needs all of it must refuse a cut one. None
        when herdr-core didn't answer."""
        d = self._call("machine.exec", {"argv": list(argv), "timeout": timeout, **({"on": on} if on else {})}, timeout + 5)
        if not isinstance(d, dict) or "error" in d:
            return None
        text = lambda b: base64.b64decode(b or "").decode(errors="replace")
        return {"code": d.get("code"), "stdout": text(d.get("stdout")), "stderr": text(d.get("stderr")), "truncated": bool(d.get("truncated"))}
