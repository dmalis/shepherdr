"""The contract (shepherdr_task/protocol.py and service/protocol/contract.ts) through its interface: every fixture in
protocol/fixtures played step by step with the answers the fixture names, in Python and in Bun, with the same answer
from both; the registry's own checks; role profiles; the generated modules fresh from protocol/.

The expected answers are the fixtures' own, written by hand in protocol/; nothing here derives them from the code."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import protocol  # noqa: E402
from shepherdr_task.protocol_gen import DATA  # noqa: E402

FIXTURES = os.path.join(ROOT, "protocol", "fixtures")
# G7's table (docs/specs/communication.md), written out by hand: minutes, None an explicit none
G7 = {
    "agent_state": {"starting": 3, "working": 20, "asking": None, "resting": None, "gone": None},
    "mark": {"pending": None, "held": None, "typed": 2, "unknown": 2, "taken": None, "failed": None, "withdrawn": None},
    "held_cause": {"working": 30, "prompt-open": None, "developer-typing": 10, "starting": 10, "unreachable": 10,
                   "not-fetched": 10, "no-agent": 10, "not-safe": None, "too-old": 10},
}
# What a sender sees of each mark (communication.md, The marks), written out by hand
SEEN = {"pending": "not-yet-confirmed", "held": "not-yet-confirmed", "typed": "not-yet-confirmed", "taken": "delivered",
        "failed": "not-delivered", "unknown": "not-yet-confirmed", "withdrawn": "withdrawn"}


def fixtures():
    out = {}
    for f in sorted(os.listdir(FIXTURES)):
        if f.endswith(".json"):
            with open(os.path.join(FIXTURES, f), encoding="utf-8") as fh:
                out[f] = json.load(fh)
    return out


def play(contract, fixture):
    """Every step's answer, as plain JSON, plus each role's verdict and the states after each step. A step without a
    caller is vouched for by the fixture: its from is the caller check's answer."""
    roles = [r["profile"] for r in fixture.get("roles", []) if not contract.role_problems(r["profile"])]
    book = contract.conversations(roles=roles)
    steps = []
    for step in fixture["steps"]:
        answer = book.take(copy.deepcopy(step["message"]), step.get("caller", step["message"].get("from"))).as_dict()
        answer["after"] = {k: book.state(k) for k in step.get("state", {})}
        steps.append(answer)
    verdicts = ["valid" if not contract.role_problems(r["profile"]) else "invalid" for r in fixture.get("roles", [])]
    return {"roles": verdicts, "steps": json.loads(protocol.canonical(steps))}


class Fixtures(unittest.TestCase):
    """Each fixture's steps give the answers it names."""

    def setUp(self):
        self.c = protocol.Contract.load()

    def test_every_step_gives_its_named_answer(self):
        for name, fx in fixtures().items():
            got = play(self.c, fx)
            self.assertEqual(got["roles"], [r["expect"] for r in fx.get("roles", [])], f"{name}: roles")
            for i, (step, ans) in enumerate(zip(fx["steps"], got["steps"])):
                where = f"{name} step {i + 1} ({step['message'].get('id')}): {step.get('note', '')}"
                self.assertEqual(ans["expect"], step["expect"], where)
                self.assertEqual(ans["after"], step.get("state", {}), where + " (states)")
                if "reaches" in step:
                    self.assertEqual(ans["reaches"], step["reaches"], where + " (reaches)")
                self.assertEqual(ans.get("limit"), step.get("limit"), where + " (limit)")

    def test_every_kind_is_played_accepted(self):
        """Unplayed kinds included: each kind in kinds.json is accepted in at least one fixture step."""
        played = {s["message"].get("kind") for fx in fixtures().values() for s in fx["steps"] if s["expect"] == "accepted"}
        self.assertEqual(sorted(set(self.c.kinds) - played), [])

    def test_every_refusal_is_played(self):
        refused = {s["expect"]["refused"] for fx in fixtures().values() for s in fx["steps"] if isinstance(s["expect"], dict)}
        self.assertEqual(sorted(set(self.c.registry["refusals"]) - refused - {"invalid"}), [])

    def test_fixtures_and_their_messages_have_their_shape(self):
        for name, fx in fixtures().items():
            self.assertEqual(protocol.schema_errors(DATA["schemas"], "fixture.schema.json", fx), [], name)
            for i, step in enumerate(fx["steps"]):
                if step["expect"] != "invalid" and step["message"].get("v") == 1 and step["message"].get("kind") in self.c.kinds:
                    self.assertEqual(protocol.schema_errors(DATA["schemas"], "envelope.schema.json", step["message"]), [], f"{name} {i + 1}")
                if isinstance(step["expect"], dict):
                    self.assertIn(step["expect"]["refused"], self.c.registry["refusals"], f"{name} {i + 1}")


class Registry(unittest.TestCase):
    def setUp(self):
        self.c = protocol.Contract.load()

    def test_the_registry_and_profiles_have_their_shape(self):
        self.assertEqual(protocol.schema_errors(DATA["schemas"], "kinds.schema.json", self.c.registry), [])
        for role in self.c.builtin.values():
            self.assertEqual(self.c.role_problems(role), [], role["role"])

    def test_the_set_stays_small(self):
        self.assertEqual(self.c.lint(), [])

    def test_a_kind_nobody_reads_an_opener_nobody_closes_and_staff_to_the_developer_fail(self):
        data = copy.deepcopy(DATA)
        k = data["kinds"]["kinds"]
        k["shout"] = {"act": "inform", "from": ["staff"], "to": ["developer"], "delivery": "screen", "earns": "x"}
        k["wish"] = {"act": "ask", "from": ["staff"], "to": ["assistant"], "delivery": "wake", "earns": "x",
                     "resolved_with": ["answer"], "outcomes": ["granted"], "resolve_by": [], "withdraw_by": [],
                     "wakes": {"party": "sender", "on": []}}
        k["murmur"] = {"act": "inform", "from": ["assistant"], "to": ["staff"], "delivery": "next-turn", "earns": "x"}
        problems = protocol.Contract(data).lint()
        self.assertIn("kind shout: staff writes to the developer", problems)
        self.assertIn("opener wish has no closer", problems)
        self.assertIn("opener wish: outcome granted is not one answer can carry", problems)
        self.assertIn("kind murmur has no reader", problems)

    def test_an_opener_with_no_resolve_kind_fails(self):
        data = copy.deepcopy(DATA)
        data["kinds"]["kinds"]["question"]["resolved_with"] = []
        self.assertIn("opener question has no resolve kind", protocol.Contract(data).lint())

    def test_the_readers_take_every_move_from_the_table(self):
        """Change the table and the answers change: no move is written into a reader."""
        q = fixtures()["question.json"]["steps"][0]["message"]
        data = copy.deepcopy(DATA)
        data["kinds"]["acts"]["request"]["moves"]["to"] = "accepted"
        book = protocol.Contract(data).conversations()
        book.take(q, q["from"])
        self.assertEqual(book.state(q["id"]), "accepted")
        data["kinds"]["acts"]["request"]["moves"]["supersedes"]["from"] = []
        book = protocol.Contract(data).conversations()
        book.take(q, q["from"])
        again = dict(q, id="task:SHOP-7:2", supersedes=q["id"])
        self.assertEqual(book.take(again, q["from"]).refused, "closed")
        del data["kinds"]["acts"]["request"]["moves"]["supersedes"]
        self.assertIn("act request: opens and its moves disagree", protocol.Contract(data).lint())
        data = copy.deepcopy(DATA)
        data["kinds"]["acts"]["accept"]["moves"]["from"] = []
        self.assertIn("act accept: opens and its moves disagree", protocol.Contract(data).lint())

    def test_a_stall_limit_takes_only_its_own_set(self):
        with self.assertRaises(ValueError):
            self.c.stall_limit("mark", "working")

    def test_every_state_mark_and_held_cause_has_its_stall_limit(self):
        """Slice 1: G7's table, as the registry gives it; a value with no entry fails the lint."""
        for table, limits in G7.items():
            self.assertEqual({v: self.c.stall_limit(table, v) for v in limits}, limits, table)
        data = copy.deepcopy(DATA)
        del data["kinds"]["stall_limits"]["held_cause"]["too-old"]
        self.assertIn("stall_limits.held_cause has no limit or explicit none for too-old", protocol.Contract(data).lint())

    def test_each_mark_shows_its_sender_one_delivery_state(self):
        """#833, from layer 2: the three delivery states a sender sees (VISION's promise 2), from the seven marks.
        Delivered only from taken, which only evidence moves a mark to (test_evidence); a try is not a delivery."""
        self.assertEqual({m: self.c.seen(m) for m in SEEN}, SEEN)
        with self.assertRaises(ValueError):
            self.c.seen("working")

    def test_a_mark_with_no_delivery_state_or_another_word_fails(self):
        data = copy.deepcopy(DATA)
        del data["kinds"]["seen"]["unknown"]
        data["kinds"]["seen"]["typed"] = "sent"
        lint = protocol.Contract(data).lint()
        self.assertIn("seen has no delivery state for unknown", lint)
        self.assertIn("seen.typed is sent, not one of the set", lint)

    def test_a_limit_the_schema_disagrees_with_fails(self):
        data = copy.deepcopy(DATA)
        data["kinds"]["limits"]["title_chars"] = 120
        self.assertIn("limits.title_chars is 120, the schema says 300", protocol.Contract(data).lint())

    def test_a_staff_profile_cant_send_what_only_the_assistant_or_shepherdr_sends(self):
        """From the registry alone: the role schema holds no list of kinds."""
        tester = {"role": "tester", "position": "staff", "scope": "task", "writes": "none", "about": "Tests.",
                  "sends": ["result", "hand-up", "setting"], "receives": ["consult"]}
        self.assertEqual(self.c.role_problems(tester), ["sends hand-up: only assistant, shepherdr send it",
                                                        "sends setting: only shepherdr send it"])
        data = copy.deepcopy(DATA)
        data["kinds"]["kinds"]["hand-up"]["from"].append("staff")
        data["kinds"]["kinds"]["setting"]["from"].append("staff")
        self.assertEqual(protocol.Contract(data).role_problems(tester), [])

    def test_a_second_writer_is_refused(self):
        coder = {"role": "coder", "position": "staff", "scope": "task", "writes": "code", "about": "Writes too.",
                 "sends": ["note"], "receives": ["task"]}
        self.assertEqual(self.c.role_problems(coder), ["a task has one writer already"])


class AsyncApi(unittest.TestCase):
    def test_it_names_every_refusal(self):
        with open(os.path.join(ROOT, "protocol", "asyncapi.yaml"), encoding="utf-8") as f:
            text = f.read()
        for reason in DATA["kinds"]["refusals"]:
            self.assertRegex(text, r"[ (,]" + reason + r"[,).]", reason)


class Schemas(unittest.TestCase):
    """Each language's one schema call (docs/specs/layers/2-the-contract.md): Ajv behind schemaErrors, the own checker
    behind schema_errors, and the draft-07 the protocol keeps to, so both engines read every schema alike."""

    def test_each_engine_is_built_in_one_place(self):
        def where(pattern, *trees):
            out = subprocess.run(["git", "grep", "-l", "-E", pattern, "--", *trees, ":!*.test.ts"], cwd=ROOT,
                                 capture_output=True, text=True).stdout.split()
            return sorted(out)
        self.assertEqual(where(r"\bSchemas\(", "mods", "bin"), ["mods/tasks/bin/shepherdr_task/protocol.py"])
        self.assertEqual(where(r"new Ajv\b|from \"ajv\"", "service", "web", "core", "bin"),
                         ["service/protocol/schema.ts"])

    def test_a_keyword_outside_the_subset_is_refused(self):
        s = protocol.Schemas({"x": {"$id": "x.json", "type": "object", "patternProperties": {"^a": {"type": "string"}}}})
        with self.assertRaisesRegex(ValueError, "patternProperties"):
            s.errors("x.json", {"a": 1})

    def test_a_form_it_would_misread_is_refused(self):
        """The official suite's cases the own checker once got wrong: each is refused now, never misread."""
        for schema, value in (({"items": [{"type": "integer"}]}, [1]),
                              ({"properties": {"a": {"$id": "inner.json", "type": "string"}}}, {"a": "x"}),
                              ({"definitions": {"a~b": {"type": "string"}}, "$ref": "#/definitions/a~0b"}, "x"),
                              ({"definitions": {"a b": {"type": "string"}}, "$ref": "#/definitions/a%20b"}, "x"),
                              ({"definitions": {"": {"type": "string"}}, "$ref": "#/definitions//"}, "x"),
                              ({"$ref": "#foo"}, "x"),
                              ({"$ref": "http://localhost:1234/integer.json"}, 1),
                              ({"$ref": "/absref/foobar.json"}, 1)):
            with self.subTest(schema=schema), self.assertRaisesRegex(ValueError, "not supported"):
                protocol.Schemas({"x": {"$id": "x.json", **schema}}).errors("x.json", value)

    def test_every_protocol_schema_is_within_the_subset(self):
        s = protocol.Schemas(DATA["schemas"])
        for sid in s.by_id:
            s.errors(sid, {})  # raises on a keyword outside the subset

    def test_the_protocol_keeps_to_the_draft_07_both_engines_read_alike(self):
        """No keyword beside a $ref but annotations (draft-07 ignores them, Ajv 8 checks them); patterns use ASCII
        classes only (Python's \\d takes other digits, JavaScript's . stops at more line ends)."""
        notes = {"$ref", "description", "title", "$comment"}
        bad = []

        def walk(node, where):
            if isinstance(node, dict):
                if "$ref" in node and set(node) - notes:
                    bad.append(f"{where}: beside $ref: {sorted(set(node) - notes)}")
                for k, v in node.items():
                    if k == "pattern" and isinstance(v, str):
                        outside = re.sub(r"\[(\\.|[^\]])*\]", "", v)
                        if re.search(r"(?<!\\)\.", outside) or re.search(r"\\[dDwWsSbB]", v):
                            bad.append(f"{where}/pattern: {v}")
                    walk(v, f"{where}/{k}")
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    walk(v, f"{where}/{i}")
        for sid, schema in DATA["schemas"].items():
            walk(schema, sid + "#")
        self.assertEqual(bad, [])

    def test_a_date_time_is_ascii_digits_only(self):
        s = protocol.Schemas({"x": {"$id": "x.json", "type": "string", "format": "date-time"}})
        self.assertTrue(s.valid("x.json", "2026-12-01T09:00:00Z"))
        self.assertFalse(s.valid("x.json", "２０２６-12-01T09:00:00Z"))

    def test_a_line_end_never_sneaks_past_a_pattern(self):
        s = protocol.Schemas({"x": {"$id": "x.json", "type": "string", "pattern": "^[a-z]+$"}})
        self.assertTrue(s.valid("x.json", "abc"))
        self.assertFalse(s.valid("x.json", "abc\n"))

    def test_every_field_over_its_limit_is_named_wherever_it_sits(self):
        with open(os.path.join(ROOT, "test", "protocol-length-cases.json"), encoding="utf-8") as f:
            cases = json.load(f)["cases"]
        for case in cases:
            errs = protocol.schema_errors({"x": case["schema"]}, "x.json", case["value"])
            over = sorted((p, limit, got) for p, k, limit, got in errs if k == "maxLength")  # each named once
            self.assertTrue(errs, case["about"])
            self.assertEqual(over, sorted(tuple(o) for o in case["over"]), case["about"])

    def test_every_bounded_field_has_its_step(self):
        """G8: each maxLength in the schemas is put over its limit by a fixture step that names it (bounds)."""
        bounded = set()

        def walk(node, where):
            if isinstance(node, dict):
                if "maxLength" in node:
                    bounded.add(where)
                for k, v in node.items():
                    walk(v, f"{where}/{k}")
        for sid, schema in DATA["schemas"].items():
            if sid != "fixture.schema.json":
                walk(schema, sid + "#")
        named = {s["bounds"] for fx in fixtures().values() for s in fx["steps"] if "bounds" in s}
        self.assertEqual(sorted(bounded), sorted(named))
        self.assertGreaterEqual(len(bounded), 12)


class TheCaller(unittest.TestCase):
    """The sender is the caller check's answer, never the message's own from (#750)."""

    def setUp(self):
        """screen.json's proposal to the developer, and the developer's approval of it."""
        steps = fixtures()["screen.json"]["steps"]
        self.book = protocol.Contract.load().conversations()
        proposal = steps[0]["message"]
        self.assertEqual(self.book.take(proposal, proposal["from"]).expect, "accepted")
        self.yes = next(s["message"] for s in steps if s["message"]["id"] == "answer:proposal:shop:2")
        self.pid = proposal["id"]

    def test_there_is_no_take_without_a_caller(self):
        with self.assertRaises(TypeError):
            self.book.take(self.yes)

    def test_no_verified_caller_is_invalid_whatever_from_says(self):
        self.assertEqual(self.book.take(self.yes, None).expect, "invalid")
        self.assertEqual(self.book.state(self.pid), "open")

    def test_a_worker_writing_developer_is_the_worker(self):
        self.assertEqual(self.book.take(self.yes, "worker:SHOP-30").refused, "wrong-sender")
        self.assertEqual(self.book.state(self.pid), "open")
        self.assertEqual(self.book.take(self.yes, "developer").expect, "accepted")
        self.assertEqual(self.book.state(self.pid), "closed")


class Prints(unittest.TestCase):
    """A message's print is one text in both languages: numbers as JavaScript writes them."""

    def test_numbers_print_as_javascript_writes_them(self):
        cases = {3800.0: "3800", 3800: "3800", -2.0: "-2", 0.0: "0", 0.1: "0.1", 1.5e-7: "1.5e-7", 1e21: "1e+21",
                 1e20: "100000000000000000000", 123456.789: "123456.789", 0.000001: "0.000001", -1.25e30: "-1.25e+30"}
        for value, text in cases.items():
            self.assertEqual(protocol.canonical(value), text, repr(value))
        self.assertEqual(protocol.canonical({"b": [1.0, True, None], "a": "é"}), '{"a":"é","b":[1,true,null]}')

    def test_one_numeric_domain_the_double(self):
        self.assertEqual(protocol.canonical(10**21), "1e+21")
        self.assertEqual(protocol.canonical(2**53 + 1), protocol.canonical(2**53))
        self.assertEqual(protocol.as_doubles({"a": [10**21, True]}), {"a": [1e21, True]})
        for n in (10**400, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                protocol.as_doubles({"n": n})


class Words(unittest.TestCase):
    """G8: words are taken whole; a real limit names itself."""

    def test_a_long_body_is_never_refused(self):
        book = protocol.Contract.load().conversations()
        note = {"v": 1, "id": "note:shop:1", "act": "inform", "kind": "note", "from": "assistant:shop",
                "to": ["assistant:data"], "made": "2026-12-01T09:00:00Z", "body": "word " * 40000}
        self.assertEqual(book.take(note, note["from"]).expect, "accepted")

    def test_a_choice_is_a_chip_of_at_most_forty_characters(self):
        def choice(n):
            return {"v": 1, "id": f"question:shop:{n}", "act": "ask", "kind": "question", "from": "assistant:shop",
                    "to": ["assistant:data"], "made": "2026-12-01T09:00:00Z",
                    "payload": {"title": "Which?", "need": "decision",
                                "options": [{"id": "a", "label": "x" * n, "changes": "y"},
                                            {"id": "b", "label": "B", "changes": "z"}]}}
        book = protocol.Contract.load().conversations()
        q = choice(41)
        got = book.take(q, q["from"])
        self.assertEqual((got.expect, got.limit), ("invalid", [{"field": "payload.options[0].label", "limit": 40, "got": 41}]))
        self.assertEqual(protocol.schema_errors(protocol.Contract.load().schemas, "envelope.schema.json",
                                                {**choice(40), "from": "assistant:shop"}), [])


    def test_every_words_field_takes_ten_thousand_characters(self):
        """Each field of words in an accepted fixture message, at 10 000 characters, still passes the schema."""
        seen = set()
        for name, fx in fixtures().items():
            for step in fx["steps"]:
                if step["expect"] != "accepted":
                    continue
                for path in _words_paths(step["message"]):
                    m = copy.deepcopy(step["message"])
                    node = m
                    for k in path[:-1]:
                        node = node[k]
                    node[path[-1]] = "word " * 2000
                    self.assertEqual(protocol.schema_errors(DATA["schemas"], "envelope.schema.json", m), [],
                                     f"{name} {m['id']} {path}")
                    seen.add(path[-1])
        self.assertEqual(seen, WORDS)


# G8's fields of words: never limited, taken whole (the body, an answer's words, a finding's claim, every reason)
WORDS = {"body", "words", "claim", "reason", "waits_on"}


def _words_paths(node, path=()):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in WORDS and isinstance(v, str):
                yield path + (k,)
            else:
                yield from _words_paths(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _words_paths(v, path + (i,))


SUITE = os.path.join(ROOT, "test", "json-schema-suite")


def _suite():
    with open(os.path.join(SUITE, "draft7.json"), encoding="utf-8") as f:
        return json.load(f)


def _reference():
    """The official jsonschema, Python's reference (test/protocol-reference-requirements.txt): None where the pinned
    version isn't installed, which CI's SHEPHERDR_PROTOCOL_REFERENCE=1 turns into a failure."""
    import importlib.metadata
    with open(os.path.join(ROOT, "test", "protocol-reference-requirements.txt"), encoding="utf-8") as f:
        pinned = re.search(r"^jsonschema==(\S+)", f.read(), re.M).group(1)
    try:
        have = importlib.metadata.version("jsonschema")
    except importlib.metadata.PackageNotFoundError:
        have = None
    if have != pinned:  # an older one is wrong on suite cases (4.19 on enum [false] and [0]): only the pin is the reference
        if os.environ.get("SHEPHERDR_PROTOCOL_REFERENCE") == "1":
            raise AssertionError(f"the reference is jsonschema {pinned}, installed: {have}")
        return None
    import jsonschema
    import referencing
    import referencing.jsonschema
    return jsonschema, referencing


class OfficialSuite(unittest.TestCase):
    """The official JSON Schema test suite's draft-07 cases (test/json-schema-suite): the own checker is right on
    every case it accepts and refuses the rest; the reference is right on all. Ajv's run: service/protocol/suite.test.ts."""

    def test_the_own_checker_is_right_or_refuses(self):
        right, refused, wrong = 0, 0, []
        for case in _suite()["cases"]:
            schema = case["schema"]
            if not isinstance(schema, dict) or "externalSchemas" in case:
                refused += len(case["tests"])
                continue
            s = protocol.Schemas({"x": {**schema, "$id": schema.get("$id", "case.json")}})
            for t in case["tests"]:
                try:
                    got = s.valid(s.by_id and next(iter(s.by_id)), t["data"])
                except ValueError:
                    refused += 1
                    continue
                if got == t["valid"]:
                    right += 1
                else:
                    wrong.append(f"{case['file']}: {case['description']}: {t['description']}")
        self.assertEqual(wrong, [])
        self.assertGreaterEqual(right, 719)  # what it reads today: a refusal that grows is a loss, seen here

    def test_the_reference_is_right_on_every_case(self):
        ref = _reference()
        if ref is None:
            self.skipTest("not the pinned jsonschema (CI installs test/protocol-reference-requirements.txt)")
        jsonschema, referencing = ref
        wrong = []
        for case in _suite()["cases"]:
            reg = referencing.Registry().with_resources(
                (uri, referencing.Resource.from_contents(s, default_specification=referencing.jsonschema.DRAFT7))
                for uri, s in case.get("externalSchemas", {}).items())
            v = jsonschema.Draft7Validator(case["schema"], registry=reg)
            wrong += [f"{case['file']}: {case['description']}: {t['description']}" for t in case["tests"]
                      if v.is_valid(t["data"]) != t["valid"]]
        self.assertEqual(wrong, [])


class Reference(unittest.TestCase):
    """The official jsonschema gives each fixture message the verdict the own checker gives, with protocol.py's one
    date-time rule as its format check."""

    def test_the_reference_agrees_on_every_fixture_message(self):
        ref = _reference()
        if ref is None:
            self.skipTest("not the pinned jsonschema (CI installs test/protocol-reference-requirements.txt)")
        jsonschema, referencing = ref
        base = "https://shepherdr.invalid/protocol/"
        reg = referencing.Registry().with_resources(
            (base + sid, referencing.Resource.from_contents(s, default_specification=referencing.jsonschema.DRAFT7))
            for sid, s in DATA["schemas"].items())
        formats = jsonschema.FormatChecker(formats=())
        formats.checks("date-time")(lambda v: not isinstance(v, str) or bool(protocol._DATE_TIME.match(v)))
        v = jsonschema.Draft7Validator({"$ref": base + "envelope.schema.json"}, registry=reg, format_checker=formats)
        n = 0
        for name, fx in fixtures().items():
            for step in fx["steps"]:
                m = dict(step["message"], **({"from": step["caller"]} if "caller" in step else {}))
                try:
                    m = protocol.as_doubles(m)
                except ValueError:
                    continue
                own = not protocol.schema_errors(DATA["schemas"], "envelope.schema.json", m)
                self.assertEqual(v.is_valid(m), own, f"{name} {m.get('id')}")
                n += 1
        self.assertGreater(n, 100)

class Generated(unittest.TestCase):
    def test_the_generated_modules_match_protocol(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "protocol-gen"), "--check"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_drift_is_caught(self):
        """--check fails when a generated module differs from a fresh generation."""
        scratch = tempfile.mkdtemp(prefix="shep-protocol-")
        for part in ("bin/protocol-gen", "protocol", "mods/tasks/bin/shepherdr_task/protocol_gen.py",
                     "web/shared/protocol-gen.ts"):
            src, dst = os.path.join(ROOT, part), os.path.join(scratch, part)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            (shutil.copytree if os.path.isdir(src) else shutil.copy)(src, dst)
        gen = os.path.join(scratch, "bin", "protocol-gen")
        self.assertEqual(subprocess.run([sys.executable, gen, "--check"], capture_output=True).returncode, 0)
        kinds = os.path.join(scratch, "protocol", "schemas", "common.schema.json")
        with open(kinds, encoding="utf-8") as f:
            text = f.read()
        with open(kinds, "w", encoding="utf-8") as f:
            f.write(text.replace('"send-again", "undo"', '"send-again", "undo", "snooze"'))
        r = subprocess.run([sys.executable, gen, "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("protocol_gen.py", r.stderr)
        self.assertIn("protocol-gen.ts", r.stderr)
        shutil.rmtree(scratch, ignore_errors=True)


@unittest.skipUnless(shutil.which("bun"), "needs bun")
class BothLanguages(unittest.TestCase):
    """The proof of row 2: Python and Bun give the same answer on every fixture step."""

    def test_python_and_bun_agree_on_every_step(self):
        r = subprocess.run(["bun", os.path.join(ROOT, "service", "protocol", "play.ts"), FIXTURES],
                           capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["lint"], [])
        self.assertEqual(out["stalls"], G7)
        self.assertEqual(out["seen"], SEEN)
        bun = out["fixtures"]
        c = protocol.Contract.load()
        mine = {name: play(c, fx) for name, fx in fixtures().items()}
        self.assertEqual(sorted(bun), sorted(mine))
        steps = 0
        for name in mine:
            self.assertEqual(bun[name]["roles"], mine[name]["roles"], name)
            for i, (a, b) in enumerate(zip(bun[name]["steps"], mine[name]["steps"])):
                self.assertEqual(a, b, f"{name} step {i + 1}")
                steps += 1
            self.assertEqual(len(bun[name]["steps"]), len(mine[name]["steps"]), name)
        self.assertGreater(steps, 80)


if __name__ == "__main__":
    unittest.main()
