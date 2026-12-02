"""tools/dead-code (#905): what it reports and what it leaves alone, shown on a scratch tree with planted code and this
repo's own Knip config and allowlist. The expected lines are written here, never read from the tool's output.

Needs Knip (bun install) and vulture: the running Python's (CI pip-installs it from tools/dead-code-config/requirements.txt)
or the pinned one the tool makes in $SHEPHERDR_DEAD_CODE_CACHE (once, with uv or venv + pip)."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
dc = SourceFileLoader("dead_code", os.path.join(ROOT, "tools", "dead-code")).load_module()

# a registry-only plugin (web/plugins.json lists it, a gitignored file imports it: nothing visible imports client.tsx),
# one export it uses, and one nothing uses
WEB = {
    "web/plugins.json": '{"plugins": ["demo"]}\n',
    "web/plugins/demo/client.tsx": "import { used } from './helper.ts'\nexport default { name: 'demo', used }\n",
    "web/plugins/demo/helper.ts": "export const used = 1\n",
    "web/shared/planted.ts": "export const keep = 1\nexport const plantedUnused = 2\n",
    "web/src/main.tsx": "import { keep } from '../shared/planted.ts'\nconsole.log(keep)\n",
}
# a command reached by name (a table, getattr), an allowlisted one, and a function nothing calls
PY = {
    "mods/tasks/bin/shepherdr_task/cmds.py": (
        "def cmd_by_string(a):\n    return a\n\n\ndef planted_unused():\n    return 1\n\n\ndef used():\n    return 2\n"),
    "mods/tasks/bin/shepherdr_task/main.py": "from .cmds import used\n\nprint(used())\n",
    "tools/dead-code-config/allow.py": "cmd_by_string  # reached by getattr\n",
}


def tree(files):
    """A scratch git tree holding this repo's Knip config and `files`; -> its folder."""
    d = tempfile.mkdtemp(prefix="shep-dead-")
    subprocess.run(["git", "init", "-q", d], check=True)
    shutil.copy(os.path.join(ROOT, "knip.ts"), d)
    files = {"package.json": "{}\n", **files}
    for path, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(d, path)), exist_ok=True)
        with open(os.path.join(d, path), "w") as f:
            f.write(text)
    return d


def report(files, *flags):
    """-> (exit code, the report's lines) of tools/dead-code on a scratch tree of `files`."""
    d = tree(files)
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dc.main([*flags, "--root", d])
        return code, out.getvalue().splitlines()
    finally:
        shutil.rmtree(d, True)


class Finds(unittest.TestCase):
    def test_a_planted_unused_export_is_reported_with_its_line(self):
        code, lines = report(WEB, "--js")
        self.assertEqual(code, 1)
        self.assertIn("web/shared/planted.ts:2: unused export plantedUnused", lines)

    def test_a_registry_only_plugin_and_what_it_uses_are_not_reported(self):
        code, lines = report(WEB, "--js")
        self.assertEqual([x for x in lines if "plugins/demo" in x], [])
        self.assertNotIn("web/shared/planted.ts:1: unused export keep", lines)

    def test_a_client_the_plugin_list_does_not_name_is_reported(self):
        _, lines = report({**WEB, "web/plugins/orphan/client.tsx": "export default {}\n"}, "--js")
        self.assertIn("web/plugins/orphan/client.tsx:1: unused file web/plugins/orphan/client.tsx", lines)

    def test_a_name_taken_from_a_namespace_import_through_a_cast_is_used(self):
        # the repo's pattern: Knip follows `V.name`, not `const { name } = V as any`
        files = {**WEB, "core/voice.js": "export const inUse = 1\nexport const reallyUnused = 2\n",
                 "service/dictate.ts": "import * as V from '../core/voice.js'\nconst { inUse } = V as any\nconsole.log(inUse)\n",
                 "service/main.ts": "import './dictate.ts'\n"}
        _, lines = report(files, "--js")
        self.assertIn("core/voice.js:2: unused export reallyUnused", lines)
        self.assertEqual([x for x in lines if "inUse" in x], [])
        # a word in a comment is no use, in any shape; code beside a comment still is
        said = ["// reallyUnused has no callers\n", "const x = 1 // reallyUnused has no callers\n",
                "/* reallyUnused */ const y = 1\n", "/**\n * reallyUnused\n */\n"]
        for comment in said:
            _, lines = report({**files, "service/dictate.ts": files["service/dictate.ts"] + comment}, "--js")
            self.assertIn("core/voice.js:2: unused export reallyUnused", lines, comment)
        beside = "/* the dictation call */ const { reallyUnused: again } = V as any\n"
        _, lines = report({**files, "service/dictate.ts": files["service/dictate.ts"] + beside}, "--js")
        self.assertEqual([x for x in lines if "reallyUnused" in x], [], "code after a comment still uses it")

    def test_only_a_real_comment_is_taken_out(self):
        """what a text filter got wrong: a `/*` inside a `//` comment (service/sync.ts), a `//` right after code, a `//`
        or `/*` inside a string, template or regex. The expected text is written here."""
        cases = {
            "// see /* the rest\nconst { inUse } = V as any\n": "const { inUse } = V as any",
            "const a = 1// reallyUnused\nconst { inUse } = V as any\n": "const { inUse } = V as any",
            "const u = 'http://x/*y'; const { inUse } = V as any\n": "const { inUse } = V as any",
            "const t = `a // b /* c ${1} d`; const { inUse } = V as any\n": "const { inUse } = V as any",
            "const r = /\\/\\/ and /; const { inUse } = V as any\n": "const { inUse } = V as any",
            "const j = <p>// not a comment {inUse}</p>\n": "// not a comment {inUse}",
            "/* a */ const { inUse } = V as any /* reallyUnused */\n": "const { inUse } = V as any",
        }
        d = tempfile.mkdtemp(prefix="shep-strip-")
        try:
            names = []
            for i, text in enumerate(cases):
                names.append(f"f{i}.tsx")
                with open(os.path.join(d, names[-1]), "w") as f:
                    f.write(text)
            got = dc.without_comments(d, names)
        finally:
            shutil.rmtree(d, True)
        for name, (text, kept) in zip(names, cases.items()):
            self.assertIn(kept, got[name], text)
            self.assertNotIn("reallyUnused", got[name], text)
            self.assertNotIn("see", got[name], text)

    def test_a_comment_keeps_its_line_breaks_of_every_kind(self):
        d = tempfile.mkdtemp(prefix="shep-strip-")
        try:
            with open(os.path.join(d, "a.ts"), "w", newline="", encoding="utf-8") as f:
                f.write("/* a\r b\u2028 c\u2029 d\n e */const x = 1\n")
            got = dc.without_comments(d, ["a.ts"])["a.ts"]
        finally:
            shutil.rmtree(d, True)
        self.assertEqual(got, "    \r  \u2028  \u2029  \n     const x = 1\n")

    def test_a_file_a_program_names_as_a_string_is_used_with_what_it_imports_and_one_nothing_names_is_not(self):
        # machines.py copies core/markup.js by name and the installer starts core/entry.js: no import of them for Knip to follow
        files = {**WEB, "core/markup.js": "export const m = 1\n", "core/orphan.js": "export const o = 1\n",
                 "core/entry.js": "import { h } from './helper.js'\nconsole.log(h)\n", "core/helper.js": "export const h = 42\n",
                 "web/shared/entry.js": "export const e = 1\n", "core/comment-only.js": "export const c = 1\n",
                 "core/trailing.js": "export const t = 1\n", "core/tight.js": "export const g = 1\n",
                 "core/launched.js": "import { l } from './launched-helper.js'\nconsole.log(l)\n",
                 "core/launched-helper.js": "export const l = 1\n",
                 "mods/tasks/bin/shepherdr_task/machines.py": 'for extra in ("ARTIFACTS.md", "markup.js"):\n    pass\n',
                 # install.sh starts a program as "$here/<path>" (the real one: exec python3 "$here/bin/shepherdr")
                 "install.sh": 'here=$(pwd)\nexec node "$here/core/launched.js" "$@"\n',
                 "bin/shepherdr": '#!/usr/bin/env python3\n# starts "core/comment-only.js"\nrun("core/entry.js")  # not "core/trailing.js"\n'
                                  'print("ok")#"core/tight.js"\n'}
        _, lines = report(files, "--js")
        for used in ("core/markup.js", "core/entry.js", "core/helper.js", "core/launched.js", "core/launched-helper.js"):
            self.assertEqual([x for x in lines if used in x], [], used)
        # the folder in a name counts, and a name in a comment names nothing
        for unused in ("core/orphan.js", "web/shared/entry.js", "core/comment-only.js", "core/trailing.js", "core/tight.js"):
            self.assertIn(f"{unused}:1: unused file {unused}", lines)
        without = {k: v for k, v in files.items() if not k.endswith("machines.py")}
        _, lines = report(without, "--js")
        self.assertIn("core/markup.js:1: unused file core/markup.js", lines)

    def test_core_markup_is_never_reported_in_this_repo(self):
        """core/markup.js is copied beside shepherdr-artifact on other machines (machines.py): another task nearly deleted it"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dc.main(["--js"])
        self.assertIn(code, (0, 1), "the scan ran")
        self.assertTrue(out.getvalue().splitlines()[-1].startswith("dead-code:"))
        self.assertEqual([x for x in out.getvalue().splitlines() if "core/markup.js" in x], [])

    def test_a_broken_import_is_not_counted_as_unused_code(self):
        _, lines = report({**WEB, "web/src/main.tsx": "import './missing.ts'\n"}, "--js")
        self.assertEqual([x for x in lines if "missing" in x], [])

    def test_a_planted_unused_python_function_is_reported_with_its_confidence(self):
        code, lines = report(PY, "--py")
        self.assertEqual(code, 1)
        self.assertIn("mods/tasks/bin/shepherdr_task/cmds.py:5: unused function 'planted_unused' (60% confidence)", lines)

    def test_a_command_reached_only_by_a_string_is_silent_once_the_allowlist_says_so(self):
        _, lines = report(PY, "--py")
        self.assertEqual([x for x in lines if "cmd_by_string" in x], [])
        without = {k: v for k, v in PY.items() if not k.endswith("allow.py")}
        _, lines = report(without, "--py")
        self.assertIn("mods/tasks/bin/shepherdr_task/cmds.py:1: unused function 'cmd_by_string' (60% confidence)", lines)

    def test_code_used_only_by_a_test_counts_as_used(self):
        files = {**PY, "test/test_cmds.py": "from mods.tasks.bin.shepherdr_task.cmds import planted_unused\n\nplanted_unused()\n"}
        _, lines = report(files, "--py")
        self.assertEqual([x for x in lines if "planted_unused" in x], [])

    def test_a_generated_file_is_not_reported(self):
        files = {**PY, "mods/tasks/bin/shepherdr_task/gen.py": '"""Generated by bin/protocol-gen"""\ndef gen_unused():\n    return 1\n'}
        _, lines = report(files, "--py")
        self.assertEqual([x for x in lines if "gen_unused" in x], [])


class Vulture(unittest.TestCase):
    def test_a_vulture_of_another_version_is_not_used(self):
        """the running Python's vulture is 0.1, not the pin: the pinned file is installed into an environment of its own"""
        cache, steps = tempfile.mkdtemp(prefix="shep-dead-cache-"), []
        pin = os.path.join(ROOT, "tools", "dead-code-config", "requirements.txt")
        try:
            with mock.patch.dict(os.environ, {"SHEPHERDR_DEAD_CODE_CACHE": cache}), \
                    mock.patch.object(dc, "version_of", lambda cmd: "0.1"), \
                    mock.patch.object(dc, "run", lambda argv, cwd, what: steps.append(argv) or subprocess.CompletedProcess(argv, 0, "", "")):
                cmd = dc.vulture_cmd()
        finally:
            shutil.rmtree(cache, True)
        self.assertNotEqual(cmd[0], sys.executable)
        self.assertTrue(any(pin in s and "--require-hashes" in s for s in steps), steps)

    def test_the_pin_file_names_the_version_the_docs_say(self):
        with open(os.path.join(ROOT, "docs", "develop.md")) as f:
            said = re.search(r"\*\*vulture (\S+)\*\*", f.read())[1]
        with open(os.path.join(ROOT, "tools", "dead-code-config", "requirements.txt")) as f:
            self.assertRegex(f.read(), rf"(?m)^vulture=={re.escape(said)} \\$")

    def test_a_cache_whose_install_was_cut_short_is_made_again(self):
        cache = tempfile.mkdtemp(prefix="shep-dead-cache-")
        steps = []
        try:
            with open(os.path.join(ROOT, "tools", "dead-code-config", "requirements.txt"), "rb") as f:
                stale = os.path.join(cache, "vulture-" + dc.hashlib.sha256(f.read()).hexdigest()[:12])
            os.makedirs(os.path.join(stale, "bin"))
            open(os.path.join(stale, "bin", "python"), "w").close()      # a venv with no vulture in it

            def ran(argv, cwd, what):
                steps.append(argv)
                self.assertFalse(os.path.exists(stale), "the cut-short one is gone before the new one is made")
                return subprocess.CompletedProcess(argv, 0, "", "")
            with mock.patch.dict(os.environ, {"SHEPHERDR_DEAD_CODE_CACHE": cache}), \
                    mock.patch.object(dc, "version_of", lambda cmd: None), mock.patch.object(dc, "run", ran):
                dc.vulture_cmd()
            self.assertTrue(steps and any(stale in " ".join(s) for s in steps), "a new environment is made at the same place")
        finally:
            shutil.rmtree(cache, True)


class Exits(unittest.TestCase):
    def test_a_clean_tree_exits_0_and_says_so(self):
        code, lines = report({"web/src/main.tsx": "console.log(1)\n", "mods/tasks/bin/shepherdr_task/ok.py": "print(1)\n"})
        self.assertEqual((code, lines), (0, ["dead-code: nothing unused"]))

    def test_findings_exit_1_and_are_counted(self):
        code, lines = report({**WEB, **PY})
        self.assertEqual(code, 1)
        self.assertEqual(lines[-1], f"dead-code: {len(lines) - 1} unused")


if __name__ == "__main__":
    unittest.main()
