"""tools/supply-chain (#827, layer 1c): the ignore file, `audit`, `osv`, the SBOM and the notices, each shown to fail on a
bad input. Fixtures are a scratch root with a small bun.lock, so nothing here reads the network; the real repo's own
inventory is checked against the real lockfile at the end."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)

import contextlib  # noqa: E402
import datetime  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import stat  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from importlib.machinery import SourceFileLoader  # noqa: E402
from unittest import mock  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "supply-chain")
sc = SourceFileLoader("supply_chain", TOOL).load_module()
TODAY = datetime.date(2026, 12, 2)

# bun.lock as Bun writes it: JSON with trailing commas. `app` needs lib (and lib needs a scoped helper, with its own
# nested copy of `shared`), tool is a dev dependency, bin-linux is an optional one with an OS.
LOCK = '''{
  "lockfileVersion": 2,
  "workspaces": {
    "": {
      "name": "app",
      "dependencies": {
        "lib": "1.0.0",
      },
      "devDependencies": {
        "tool": "2.0.0",
      },
    },
  },
  "packages": {
    "@scope/helper": ["@scope/helper@3.1.0", "", {}, "sha512-AAAA"],

    "bin-linux": ["bin-linux@1.0.0", "", { "os": "linux" }, "sha512-AQID"],

    "lib": ["lib@1.0.0", "", { "dependencies": { "@scope/helper": "^3.0.0", "shared": "^1.0.0" } }, "sha512-AQIDBA=="],

    "shared": ["shared@1.5.0", "", {}, "sha512-AQIDBAU="],

    "tool": ["tool@2.0.0", "", { "dependencies": { "shared": "^2.0.0" }, "optionalDependencies": { "bin-linux": "1.0.0" } }, "sha512-AQIDBAUG"],

    "tool/shared": ["shared@2.0.0", "", {}, "sha512-AQIDBAUGBw=="],
  }
}
'''
MIT = "MIT License\n\nCopyright (c) 2020 Someone\n\nPermission is hereby granted"


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def package(root, folder, name, version, lic="MIT", text=None, license_file="LICENSE"):
    base = os.path.join(root, "node_modules", folder)
    write(os.path.join(base, "package.json"), json.dumps({"name": name, "version": version, "license": lic}))
    if text is not None:
        write(os.path.join(base, license_file), text)


def fixture(ignores="", lock=LOCK, installed=True):
    root = tempfile.mkdtemp(prefix="supply-chain-")
    write(os.path.join(root, "bun.lock"), lock)
    write(os.path.join(root, "package.json"), json.dumps({"name": "app", "version": "9.9.9", "license": "MIT"}))
    write(os.path.join(root, "osv-scanner.toml"), ignores)
    if installed:
        package(root, "lib", "lib", "1.0.0", text=MIT + " (lib)\r\n")
        package(root, "@scope/helper", "@scope/helper", "3.1.0", text=MIT + " (lib)\n")   # the same words as lib's
        package(root, "shared", "shared", "1.5.0", lic="ISC")                            # no license file
        package(root, "tool", "tool", "2.0.0", text="tool's license")
    return root


def entry(id="GHSA-cfgh-2345-wxjm", accepted="2026-11-20", until="2027-02-01", why="not reachable here"):
    return f'[[IgnoredVulns]]\nid = "{id}"\nreason = "{accepted}: {why}"\neffectiveUntil = {until}\n'


def fake_tool(folder, name, exit_code=0):
    """an executable that records its argv in <folder>/<name>.argv and exits with exit_code"""
    path = os.path.join(folder, name)
    write(path, f'#!/bin/sh\necho "$@" > "{path}.argv"\nexit {exit_code}\n')
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


def run(root, *argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = sc.main(["--root", root, *argv])
    return code, out.getvalue(), err.getvalue()


class Fixtures(unittest.TestCase):
    def setUp(self):
        self.roots = []

    def tearDown(self):
        for r in self.roots:
            shutil.rmtree(r, ignore_errors=True)

    def root(self, **kw):
        r = fixture(**kw)
        self.roots.append(r)
        return r


class IgnoreFile(Fixtures):
    def test_no_entry_and_a_good_entry_pass(self):
        self.assertEqual(sc.ignores(self.root(), TODAY), [])
        self.assertEqual(sc.ignores(self.root(ignores=entry()), TODAY), ["GHSA-cfgh-2345-wxjm"])

    def test_each_fault_fails_and_says_what_to_write(self):
        for label, text, words in [
            ("an id that isn't a GHSA", entry(id="CVE-2024-1234"), "GHSA id"),
            ("a reason without its day", entry().replace('"2026-11-20: ', '"'), "YYYY-MM-DD: why"),
            ("a reason that is only a day", entry(why="").replace(": \"", ":\""), "YYYY-MM-DD: why"),
            ("no end date", entry().replace("effectiveUntil = 2027-02-01\n", ""), "effectiveUntil must be a date"),
            ("an end date that has passed", entry(until="2026-12-01"), "has passed"),
            ("an end date today", entry(until="2026-12-02"), "has passed"),
            ("an end date more than a year on", entry(until="2027-12-01"), "more than a year"),
            ("an acceptance still ahead", entry(accepted="2026-12-20"), "still ahead"),
        ]:
            with self.subTest(label), self.assertRaises(sc.Fail) as e:
                sc.ignores(self.root(ignores=text), TODAY)
            self.assertIn(words, str(e.exception))

    def test_a_missing_or_broken_file_fails(self):
        r = self.root()
        os.remove(os.path.join(r, "osv-scanner.toml"))
        with self.assertRaises(sc.Fail):
            sc.ignores(r, TODAY)
        write(os.path.join(r, "osv-scanner.toml"), "[[IgnoredVulns\n")
        with self.assertRaises(sc.Fail):
            sc.ignores(r, TODAY)

    def test_the_repos_own_file_holds(self):
        sc.ignores(ROOT)


class Scanners(Fixtures):
    def test_audit_passes_each_accepted_advisory_to_bun_and_returns_its_verdict(self):
        bin_dir = tempfile.mkdtemp(prefix="supply-chain-bin-")
        self.roots.append(bin_dir)
        bun = fake_tool(bin_dir, "bun")
        r = self.root(ignores=entry() + entry(id="GHSA-9999-8888-7777"))
        with mock.patch.object(sc.shutil, "which", lambda name: bun):
            code, _, _ = run(r, "audit")
        self.assertEqual(code, 0)
        with open(bun + ".argv") as f:
            self.assertEqual(f.read().split(), ["audit", "--ignore=GHSA-cfgh-2345-wxjm", "--ignore=GHSA-9999-8888-7777"])
        failing = fake_tool(bin_dir, "bun-fails", exit_code=1)
        with mock.patch.object(sc.shutil, "which", lambda name: failing):
            code, _, _ = run(self.root(), "audit")
        self.assertEqual(code, 1, "a known vulnerability (bun audit's exit 1) fails the check")

    def test_a_bad_ignore_file_stops_audit_before_bun_runs(self):
        bin_dir = tempfile.mkdtemp(prefix="supply-chain-bin-")
        self.roots.append(bin_dir)
        bun = fake_tool(bin_dir, "bun")
        with mock.patch.object(sc.shutil, "which", lambda name: bun):
            code, _, err = run(self.root(ignores=entry(until="2026-01-01")), "audit")
        self.assertEqual(code, 1)
        self.assertIn("has passed", err)
        self.assertFalse(os.path.exists(bun + ".argv"), "bun never ran")

    def test_osv_runs_the_scanner_on_the_lockfiles_with_the_ignore_file(self):
        bin_dir = tempfile.mkdtemp(prefix="supply-chain-bin-")
        self.roots.append(bin_dir)
        osv = fake_tool(bin_dir, "osv-scanner", exit_code=1)
        code, _, _ = run(self.root(), "osv", "--osv-scanner", osv)
        self.assertEqual(code, 1, "the scanner's own exit code is the check's")
        with open(osv + ".argv") as f:
            self.assertEqual(f.read().split(), ["scan", "source", "--lockfile=bun.lock",
                                                "--lockfile=requirements.txt:test/protocol-reference-requirements.txt",
                                                "--lockfile=requirements.txt:tools/dead-code-config/requirements.txt",
                                                "--config=osv-scanner.toml"])

    def test_osv_without_its_binary_could_not_run_and_a_bad_ignore_file_fails_first(self):
        code, _, err = run(self.root(), "osv", "--osv-scanner", "/nonexistent/osv-scanner")
        self.assertEqual(code, 2)
        self.assertIn("isn't installed", err)
        code, _, err = run(self.root(ignores=entry(id="nope")), "osv", "--osv-scanner", "/nonexistent/osv-scanner")
        self.assertEqual(code, 1)


class Lockfile(Fixtures):
    def test_trailing_commas_go_but_a_comma_in_a_string_stays(self):
        self.assertEqual(sc.json_of('{"a": ["x,]", 1,], "b": {"c": "d,}",},}'), {"a": ["x,]", 1], "b": {"c": "d,}"}})

    def test_a_nested_copy_is_resolved_for_its_parent_only(self):
        pkgs = sc.lock_of(self.root())["packages"]
        self.assertEqual(sc.resolve(pkgs, "tool", "shared"), "tool/shared")
        self.assertEqual(sc.resolve(pkgs, "lib", "shared"), "shared")
        self.assertEqual(sc.resolve(pkgs, "", "lib"), "lib")


class Sbom(Fixtures):
    def test_every_package_is_listed_with_its_checksum_and_its_ties(self):
        doc = sc.sbom_of(self.root(), "2026-12-02T00:00:00Z")
        by_name = {(p["name"], p["versionInfo"]): p for p in doc["packages"]}
        self.assertEqual(sorted(by_name), [("@scope/helper", "3.1.0"), ("app", "9.9.9"), ("bin-linux", "1.0.0"), ("lib", "1.0.0"),
                                           ("shared", "1.5.0"), ("shared", "2.0.0"), ("tool", "2.0.0")])
        helper = by_name[("@scope/helper", "3.1.0")]
        self.assertEqual(helper["externalRefs"][0]["referenceLocator"], "pkg:npm/%40scope/helper@3.1.0")
        self.assertEqual(helper["downloadLocation"], "https://registry.npmjs.org/@scope/helper/-/helper-3.1.0.tgz")
        self.assertEqual(by_name[("lib", "1.0.0")]["checksums"], [{"algorithm": "SHA512", "checksumValue": "01020304"}])
        ids = {p["name"] + p["versionInfo"]: p["SPDXID"] for p in doc["packages"]}
        rels = {(r["spdxElementId"], r["relationshipType"], r["relatedSpdxElement"]) for r in doc["relationships"]}
        self.assertIn((ids["app9.9.9"], "DEPENDS_ON", ids["lib1.0.0"]), rels)
        self.assertIn((ids["tool2.0.0"], "DEV_DEPENDENCY_OF", ids["app9.9.9"]), rels)
        self.assertIn((ids["bin-linux1.0.0"], "OPTIONAL_DEPENDENCY_OF", ids["tool2.0.0"]), rels)
        self.assertIn((ids["tool2.0.0"], "DEPENDS_ON", ids["shared2.0.0"]), rels, "tool gets its own nested shared")
        self.assertIn((ids["lib1.0.0"], "DEPENDS_ON", ids["shared1.5.0"]), rels)
        self.assertEqual(len({p["SPDXID"] for p in doc["packages"]}), len(doc["packages"]), "every id is its own")

    def test_check_holds_after_write_and_fails_on_a_changed_lockfile_or_a_hand_edit(self):
        r = self.root()
        code, _, err = run(r, "sbom", "--check")
        self.assertEqual(code, 1, "no file yet")
        self.assertIn("sbom --write", err)
        self.assertEqual(run(r, "sbom", "--write")[0], 0)
        self.assertEqual(run(r, "sbom", "--check")[0], 0)
        with open(os.path.join(r, "sbom.spdx.json"), "rb") as f:
            before = f.read()
        self.assertEqual(run(r, "sbom", "--write")[0], 0)
        with open(os.path.join(r, "sbom.spdx.json"), "rb") as f:
            self.assertEqual(f.read(), before, "a write that changes nothing leaves the file (and its date) alone")
        # a package added to the lockfile
        write(os.path.join(r, "bun.lock"), LOCK.replace('"shared": ["shared@1.5.0"', '"shared": ["shared@1.5.1"'))
        self.assertEqual(run(r, "sbom", "--check")[0], 1)
        self.assertEqual(run(r, "sbom", "--write")[0], 0)
        self.assertEqual(run(r, "sbom", "--check")[0], 0)
        # a hand edit
        path = os.path.join(r, "sbom.spdx.json")
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        doc["packages"][1]["name"] = "something-else"
        write(path, json.dumps(doc))
        self.assertEqual(run(r, "sbom", "--check")[0], 1)

    def test_a_document_without_its_creation_time_is_not_current(self):
        """The comparison leaves the time's value out, so a regenerated file differs from the committed one in it alone:
        its presence and shape (SPDX 2.3 requires it) are checked instead."""
        r = self.root()
        self.assertEqual(run(r, "sbom", "--write")[0], 0)
        path = os.path.join(r, "sbom.spdx.json")
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        for bad in (None, "", "yesterday", "2026-02-30T00:00:00Z", "2026-2-3T4:5:6Z"):
            broken = json.loads(json.dumps(doc))
            if bad is None:
                del broken["creationInfo"]["created"]
            else:
                broken["creationInfo"]["created"] = bad
            write(path, json.dumps(broken))
            self.assertEqual(run(r, "sbom", "--check")[0], 1, repr(bad))

    def test_the_document_is_spdx_2_3_shaped(self):
        doc = sc.sbom_of(self.root(), "2026-12-02T00:00:00Z")
        self.assertEqual((doc["spdxVersion"], doc["dataLicense"], doc["SPDXID"]), ("SPDX-2.3", "CC0-1.0", "SPDXRef-DOCUMENT"))
        self.assertRegex(doc["documentNamespace"], r"^https://.*-[0-9a-f]{64}$")
        self.assertRegex(doc["creationInfo"]["created"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


class Notices(Fixtures):
    def test_what_ships_gets_its_license_and_dev_tools_do_not(self):
        text = sc.notices_of(self.root())
        self.assertIn("## @scope/helper 3.1.0", text)
        self.assertIn("## lib 1.0.0", text)
        self.assertIn("## shared 1.5.0", text)
        self.assertNotIn("## tool", text, "a dev dependency is not shipped")
        self.assertNotIn("bin-linux", text)
        self.assertNotIn("\r", text)
        self.assertIn("The package carries no license file", text)
        self.assertEqual(text.count("Permission is hereby granted"), 1, "a text two packages share is written once")
        self.assertIn("The text is the one under @scope/helper", text.split("## lib 1.0.0")[1].split("## shared")[0])

    def test_check_fails_on_a_stale_file_and_a_changed_license_and_could_not_run_without_the_packages(self):
        r = self.root()
        self.assertEqual(run(r, "notices", "--check")[0], 1, "no file yet")
        self.assertEqual(run(r, "notices", "--write")[0], 0)
        self.assertEqual(run(r, "notices", "--check")[0], 0)
        package(r, "lib", "lib", "1.0.0", text="a different license text\n")
        code, _, err = run(r, "notices", "--check")
        self.assertEqual(code, 1)
        self.assertIn("notices --write", err)
        shutil.rmtree(os.path.join(r, "node_modules"))
        code, _, err = run(r, "notices", "--check")
        self.assertEqual(code, 2)
        self.assertIn("bun install --frozen-lockfile", err)

    def test_a_package_added_to_the_lockfile_makes_the_file_stale(self):
        r = self.root()
        self.assertEqual(run(r, "notices", "--write")[0], 0)
        write(os.path.join(r, "bun.lock"), LOCK.replace('"@scope/helper@3.1.0", "", {}', '"@scope/helper@3.1.0", "", { "dependencies": { "extra": "1.0.0" } }')
              .replace('    "lib":', '    "extra": ["extra@1.0.0", "", {}, "sha512-AQ=="],\n\n    "lib":'))
        package(r, "extra", "extra", "1.0.0", text="extra's license")
        self.assertEqual(run(r, "notices", "--check")[0], 1)


class DataInTheTree(Fixtures):
    def test_data_committed_into_the_tree_carries_its_license(self):
        """Layer 4b: emojibase-data is no dependency of the repo; the file its refresh command keeps beside the data
        says whose it is, and the notices carry it, in their order by name."""
        r = self.root()
        os.makedirs(os.path.join(r, "web", "plugins", "reactions"))
        write(os.path.join(r, "web", "plugins", "reactions", "emoji-data.license.txt"),
              "kept-data 2.0.0\nMIT\n\nThe data's own license.\n")
        text = sc.notices_of(r)
        self.assertIn("## kept-data 2.0.0\n\nLicense: MIT\n\n```text\nThe data's own license.\n```", text)
        self.assertLess(text.index("## @scope/helper"), text.index("## kept-data"))
        self.assertLess(text.index("## kept-data"), text.index("## lib "))


class TheRepoItself(unittest.TestCase):
    """What CI checks, against the real lockfile: the SBOM is current (it needs no install), and the notices too where
    the packages are installed (CI's inventory job installs them first)."""

    def test_the_sbom_is_current(self):
        code, out, err = run(ROOT, "sbom", "--check")
        self.assertEqual(code, 0, err)

    @unittest.skipUnless(os.path.isdir(os.path.join(ROOT, "node_modules", "react")), "bun install --frozen-lockfile first")
    def test_the_notices_are_current(self):
        code, out, err = run(ROOT, "notices", "--check")
        self.assertEqual(code, 0, err)


if __name__ == "__main__":
    unittest.main()
