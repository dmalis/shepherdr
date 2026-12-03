"""tools/emoji/data.ts (layer 4b): the one way the emoji the picker offers are refreshed. emojibase-data is no
dependency of the repo, so what is committed is what this command wrote. Here, not in test/tools: it runs the command
with bun, which the fork check's job doesn't have."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REACTIONS = os.path.join(ROOT, "web", "plugins", "reactions")


def read(*p):
    with open(os.path.join(*p), encoding="utf-8") as f:
        return f.read()


class EmojiData(unittest.TestCase):
    def test_a_release_is_packed_by_group_with_its_search_words_and_its_license(self):
        src, out = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, src)
        self.addCleanup(shutil.rmtree, out)
        os.makedirs(os.path.join(src, "en", "shortcodes"))
        files = {
            "package.json": {"name": "emojibase-data", "version": "9.9.9", "license": "MIT"},
            "en/data.json": [
                {"hexcode": "1F436", "emoji": "🐶", "label": "dog face", "group": 3, "order": 1, "version": 1, "tags": ["pet", "face"]},
                {"hexcode": "1F600", "emoji": "😀", "label": "grinning face", "group": 0, "order": 2, "version": 1,
                 "tags": ["happy", "grinning"]},
                {"hexcode": "1FAE9", "emoji": "\U0001FAE9", "label": "too new", "group": 0, "order": 3, "version": 16},
            ],
            "en/shortcodes/iamcal.json": {"1F600": "grinning", "1F436": ["dog"]},
        }
        for name, value in files.items():
            with open(os.path.join(src, name), "w", encoding="utf-8") as f:
                json.dump(value, f)
        with open(os.path.join(src, "LICENSE"), "w") as f:
            f.write("The data's license.\n")
        r = subprocess.run(["bun", os.path.join(ROOT, "tools", "emoji", "data.ts"), "--from", src, "--out", out],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        head, _, body = read(out, "emoji-data.ts").partition("export default ")
        self.assertIn("from emojibase-data 9.9.9", head)
        groups = json.loads(body.split(" as [")[0])
        self.assertEqual(groups[0], ["Smileys & people", "😀", "😀|grinning face|grinning|happy"])
        self.assertEqual(groups[1], ["Animals & nature", "🐻", "🐶|dog face|dog|pet"])
        self.assertEqual(read(out, "emoji-data.license.txt"), "emojibase-data 9.9.9\nMIT\n\nThe data's license.\n")

    def test_the_package_is_no_dependency_and_the_committed_files_name_the_pinned_release(self):
        pkg = json.loads(read(ROOT, "package.json"))
        self.assertNotIn("emojibase-data", {**pkg["dependencies"], **pkg["devDependencies"]})
        pinned = re.search(r"const VERSION = '([\d.]+)'", read(ROOT, "tools", "emoji", "data.ts")).group(1)
        self.assertIn(f"from emojibase-data {pinned}. Do not edit.", read(REACTIONS, "emoji-data.ts").splitlines()[0])
        self.assertTrue(read(REACTIONS, "emoji-data.license.txt").startswith(f"emojibase-data {pinned}\nMIT\n\n"))


if __name__ == "__main__":
    unittest.main()
