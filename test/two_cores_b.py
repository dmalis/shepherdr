"""The far side of test_two_cores.py: run on machine "b" (a throwaway core) over the link from "a", with b's store and
settings file in its environment (SHEPHERDR_TASK_STORE, SHEPHERDR_TASK_SETTINGS, SHEPHERDR_SESSION). One step per call,
its answer as one JSON line on stdout:

- copy: the authority copy b's store holds ({revision, settings} or null).
- ask: task SHOP-7's wait w1 recorded as its question to space sp1's Assistant.
- settle: sp1's Assistant answers it through settle (settlement.answer) -> {ok, by} or {ok: false, error}.
- fanout <value> <seq>: one `setting` news for sp1 through the fan-out send, typed into each owed Assistant's
  terminal on b (hc send), its mark moved to typed -> {owes, refused, typed}.
- note <terminal>: the Assistant in that terminal told its settings, as its session's start tells it (session_note).
- pass: the Assistants' settings pass itself (assistant_settings.settings_pass, its due check reset) -> {report,
  marks: {record id: {recipient: state}}} of every `setting` record in b's store."""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mods", "tasks", "bin"))
from shepherdr_task import assistant_settings, authority, fan_send, outbox, settlement  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402

SP1 = {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}


class Lists:
    loc = {"folder": os.environ.get("TWO_CORES_FOLDER", "/")}

    @staticmethod
    def ref(t):
        return t["ref"]


def task():
    return {"ref": "SHOP-7", "space": "sp1", "state": "running",
            "wait": {"id": "w1", "kind": "reply", "why": "Rename the flag?", "first": 1000, "typed": True},
            "ask": {"id": "w1", "q": "Rename the flag?", "at": 1000, "review": True}}   # a review decision Herdr asked: Who decides reads it


def hc(*args):
    return subprocess.run(["hc", *args], capture_output=True, text=True, timeout=30)


def main(op, *rest):
    if op == "copy":
        return authority.copy()
    if op == "ask":
        return {"id": settlement.record_wait("SHOP-7", task(), "w1", "sp1")}
    if op == "settle":
        try:
            c = settlement.answer(Lists, task(), "w1", "answered", "Keep it", SP1)
            return {"ok": True, "by": c["closed"]["by"]}
        except Fail as e:
            return {"ok": False, "error": str(e)}
    if op == "fanout":
        terms = []
        for k in json.loads(hc("ls", "--json").stdout).get("terminals", []):
            r = hc("get", k["address"], "--json")
            terms.append(dict(json.loads(r.stdout) if r.returncode == 0 else k, address=k["address"]))
        agents = fan_send.agents_of(terms)
        got = fan_send.send({"kind": "setting", "from": "shepherdr", "scope": {"space": "sp1"}, "concerns": ["assistant"],
                             "payload": {"key": "review", "value": rest[0], "seq": int(rest[1]), "changed_by": "developer"}},
                            agents, id=f"setting:sp1:review:{rest[1]}")
        typed = []
        for to, term in fan_send.terminals(got, agents).items():
            if hc("send", term, f"setting review is now {rest[0]} (seq {rest[1]})").returncode == 0:
                fan_send.typed(got["record"]["id"], to)
                typed.append(to)
        return {"owes": got["owes"], "refused": got["refused"], "typed": typed, "agents": [a["address"] for a in agents]}
    if op == "note":
        return {"note": bool(assistant_settings.session_note(rest[0]))}
    if op == "pass":
        try:
            os.remove(assistant_settings.STATE)   # due now, whatever the clock
        except OSError:
            pass
        report = {}
        assistant_settings.settings_pass(report, {})
        return {"report": report, "marks": {mid: marks for mid, _, marks in outbox.of_kind("setting")}}
    raise SystemExit(f"unknown step {op}")


if __name__ == "__main__":
    print(json.dumps(main(*sys.argv[1:])))
