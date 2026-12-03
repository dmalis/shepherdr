"""Who may settle a need now: Needs' may_settle(need, caller, authority) (shepherdr_task/needs_rule.py), through its
interface. Every case in web/shared/may-settle.cases.json gives the answer it names; web/shared/may-settle.test.ts
plays the same file through may-settle.ts's maySettle, so the two readers agree.

The expected answers are the cases' own, written by hand; nothing here derives them from the code. Layer 10 (#834),
part 10a: the rule only; settle asks it in part 10c (docs/specs/layers/10-authority-fan-out-and-wakeups.md)."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import needs_rule  # noqa: E402

CASES = os.path.join(ROOT, "web", "shared", "may-settle.cases.json")
RULE = os.path.join(ROOT, "web", "shared", "needs-rule.json")


def cases():
    with open(CASES, encoding="utf-8") as f:
        return json.load(f)["cases"]


class Cases(unittest.TestCase):
    def test_every_case_gives_its_answer(self):
        for i, case in enumerate(cases()):
            self.assertEqual(needs_rule.may_settle(case["need"], case["caller"], case["authority"]), case["expect"],
                             f"case {i + 1}: {case['note']}")

    def test_every_refusal_is_played(self):
        self.assertEqual(sorted({c["expect"]["because"] for c in cases() if c["expect"]["because"]}),
                         ["developer-only", "other-space", "shepherdr", "staff", "who-decides"])

    def test_a_refusal_says_who_may_settle_it(self):
        no = needs_rule.may_settle({"source": "hold", "hold": "merge-accept", "space": "sp1"},
                                   {"position": "assistant", "space": "sp1"}, {"tasks.decides": "assistant"})
        self.assertEqual(needs_rule.refusal_words(no), "Only the developer may settle this: it is theirs alone.")
        no = needs_rule.may_settle({"source": "wait", "decision": True, "space": "sp1"},
                                   {"position": "assistant", "space": "sp3"}, {"tasks.decides": "assistant"})
        self.assertEqual(needs_rule.refusal_words(no),
                         "Only the developer or this space's own Assistant may settle this, never another space's.")
        self.assertIsNone(needs_rule.refusal_words(needs_rule.may_settle(
            {"source": "ask", "space": "sp1"}, {"position": "developer"}, {})))


class TheRule(unittest.TestCase):
    """The first column, now read in Python too: the same answers needs.ts's rule gives (web/shared/needs.test.ts)."""

    def test_the_rows(self):
        r = needs_rule.rule
        self.assertEqual(r({"source": "prompt"}), {"row": 1, "level": 2, "owner": "person"})
        self.assertEqual(r({"source": "wait", "up": "asked"}), {"row": 2, "level": 2, "owner": "person"})
        self.assertEqual(r({"source": "wait", "decision": True, "decides": "person"}), {"row": 3, "level": 2, "owner": "person"})
        # Approvals is Auto by default (#603): a decision with no Approvals set is its Assistant's
        self.assertEqual(r({"source": "wait", "decision": True}), {"row": 4, "level": 1, "owner": "assistant"})
        self.assertEqual(r({"source": "wait", "decision": True, "decides": "assistant"}), {"row": 4, "level": 1, "owner": "assistant"})
        self.assertEqual(r({"source": "hold", "hold": "base-moved"}), {"row": 4, "level": 1, "owner": "assistant"})
        self.assertIsNone(r({"source": "hold", "hold": "ban-risk", "banRisk": "off"}))
        self.assertEqual(r({"source": "hold", "hold": "review-not-green", "reviewNotGreen": "ask"})["row"], 1)

    def test_the_authority_keys_are_declared_settings(self):
        from shepherdr_task.settings_schema_gen import DATA
        declared = {row["key"] for row in DATA["settings"]}
        self.assertEqual(sorted(needs_rule.AUTHORITY), ["tasks.ask_first_for", "tasks.ban_risk", "tasks.decides", "tasks.merge",
                                                         "tasks.review_not_green", "tasks.vision_changes"])
        self.assertLessEqual(set(needs_rule.AUTHORITY), declared)


class TheCopy(unittest.TestCase):
    def test_python_reads_the_same_table(self):
        """The zipapp's copy is the file itself (bin/settings-gen --check holds it in CI)."""
        from shepherdr_task.needs_rule_gen import DATA
        with open(RULE, encoding="utf-8") as f:
            self.assertEqual(DATA, json.load(f))
        r = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "settings-gen"), "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
