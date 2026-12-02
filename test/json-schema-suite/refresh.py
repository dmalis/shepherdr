#!/usr/bin/env python3
"""Refresh draft7.json from a checkout of the official JSON Schema test suite
(github.com/json-schema-org/JSON-Schema-Test-Suite, MIT: LICENSE beside this file).

    git clone https://github.com/json-schema-org/JSON-Schema-Test-Suite <scratch>
    python3 test/json-schema-suite/refresh.py <scratch>

Keeps the draft-07 cases by the suite's own `compatibility` rule (its validation/README.md), and leaves out tagged
ones (the optional format assertions). test_protocol.OfficialSuite and service/protocol/suite.test.ts play them."""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def draft7(compatibility):
    """The suite's isCompatible (validation/README.md, "Compatibility matching"), for draft-07: each term a range,
    the terms read in order until one reaches 7 ("<=3,7" is up to draft-03, or draft-07 and later)."""
    valid = True
    for c in compatibility.split(","):
        op = "<=" if c.startswith("<=") else "=" if c.startswith("=") else ""
        version = int(c[len(op):])
        valid = 7 <= version if op == "<=" else 7 == version if op == "=" else 7 >= version
        if 7 <= version:
            break
    return valid


def main(checkout):
    tests = os.path.join(checkout, "validation", "tests")
    commit = subprocess.run(["git", "-C", checkout, "rev-parse", "HEAD"], capture_output=True, text=True,
                            check=True).stdout.strip()
    cases = []
    for name in sorted(os.listdir(tests)):
        if not name.endswith(".json"):
            continue
        with open(os.path.join(tests, name), encoding="utf-8") as f:
            for case in json.load(f)["tests"]:
                if case.get("tags") or not draft7(case.get("compatibility", "1")):
                    continue
                cases.append({"file": name, "description": case["description"], "schema": case["schema"],
                              **({"externalSchemas": case["externalSchemas"]} if "externalSchemas" in case else {}),
                              "tests": [{"description": t["description"], "data": t["data"], "valid": t["valid"]}
                                        for t in case["tests"]]})
    out = {"about": "The official JSON Schema test suite's draft-07 cases, untagged (refresh.py beside this file).",
           "commit": commit, "cases": cases}
    with open(os.path.join(HERE, "draft7.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"{len(cases)} cases, {sum(len(c['tests']) for c in cases)} tests, from {commit}")


if __name__ == "__main__":
    main(sys.argv[1])
