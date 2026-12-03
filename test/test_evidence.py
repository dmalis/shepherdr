"""Delivery's evidence rule (shepherdr_task/evidence.py and service/protocol/evidence.ts) through its interface,
judge(mark, now): every case in protocol/cases/evidence.json gives the verdict it names, in Python and in Bun alike.

The expected verdicts are the cases' own, written by hand in protocol/cases; nothing here derives them from the code.
Layer 9 (#833), part 9a: the rule only; the send gate that calls it is part 9c (docs/specs/layers/9-safe-delivery.md)."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import evidence, protocol  # noqa: E402
from shepherdr_task.protocol_gen import DATA, Evidence, Unconfirmed  # noqa: E402

CASES = os.path.join(ROOT, "protocol", "cases", "evidence.json")


def cases():
    with open(CASES, encoding="utf-8") as f:
        return json.load(f)


class Cases(unittest.TestCase):
    def test_the_cases_have_their_shape(self):
        self.assertEqual(protocol.schema_errors(DATA["schemas"], "evidence-cases.schema.json", cases()), [])

    def test_every_case_gives_its_verdict(self):
        for i, case in enumerate(cases()["cases"]):
            self.assertEqual(evidence.judge(case["mark"], case["now"]), case["expect"], f"case {i + 1}: {case['note']}")

    def test_every_evidence_and_every_reason_is_played(self):
        got = cases()["cases"]
        self.assertEqual(sorted({c["expect"]["by"] for c in got if c["expect"]["taken"]}), sorted(e.value for e in Evidence))
        self.assertEqual(sorted({c["expect"]["why"] for c in got if c["expect"]["why"]}), sorted(u.value for u in Unconfirmed))


class Rules(unittest.TestCase):
    """The rules a reader would break first, each said on its own."""

    LOG = {"session": "s1", "file": "d1:i9", "size": 100}

    def now(self, **kw):
        log = {"session": "s1", "file": "d1:i9", "size": 500, "from": 100, "whole": True, "holds": False}
        log.update(kw.pop("log", {}))
        return {"log": log, "rested": kw.get("rested", True), "cited": kw.get("cited", False)}

    def test_a_later_turn_or_working_never_turns_it_green(self):
        """An agent that rested and took turns after the try, with no evidence of this id: never taken."""
        v = evidence.judge({"bare": False, "tries": [{"log": self.LOG, "started": False}]}, self.now(rested=True))
        self.assertFalse(v["taken"])

    def test_a_bare_message_is_never_typed_again_on_its_own(self):
        """Edge case 1: resend evidence never authorizes a duplicate chat, however complete the log."""
        v = evidence.judge({"bare": True, "tries": [{"log": self.LOG, "started": False}]}, self.now())
        self.assertEqual((v["taken"], v["retype"], v["why"]), (False, False, Unconfirmed.BARE_TEXT))

    def test_taken_is_never_also_typed_again(self):
        for c in cases()["cases"]:
            v = evidence.judge(c["mark"], c["now"])
            self.assertFalse(v["taken"] and v["retype"], c["note"])
            self.assertEqual(v["why"] is None, v["taken"] or v["retype"], c["note"])


@unittest.skipUnless(shutil.which("bun"), "needs bun")
class BothLanguages(unittest.TestCase):
    def test_python_and_bun_agree_on_every_case(self):
        r = subprocess.run(["bun", os.path.join(ROOT, "service", "protocol", "evidence-play.ts"), CASES],
                           capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        bun = json.loads(r.stdout)
        mine = [evidence.judge(c["mark"], c["now"]) for c in cases()["cases"]]
        self.assertEqual(bun, mine)
        self.assertEqual(len(bun), len(cases()["cases"]))


if __name__ == "__main__":
    unittest.main()
