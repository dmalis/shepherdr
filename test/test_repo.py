"""The repo as the installer and CI see it: nothing personal is shipped, no leftovers, no hover tooltips in the web
app, the shared core is plain JavaScript, every web plugin has its page, the one Herdr mod parses, the version is the
same everywhere it's stated, and every shell script parses."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import contextlib
import datetime
import io
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
J = lambda *p: os.path.join(ROOT, *p)
# What ships (bin/shepherdr share_items) and what it's built from
SHIPPED = ("mods", "bin", "hooks", "herdr", "templates", "service", "core", "web/src", "web/plugins", "web/shared")
# dmalis/shepherdr#889: main's commits dated after 2026-12-05T16:45:10Z must name a no-reply author. The Shepherdr doing
# the merges names one by then; what is older stays, as history isn't rewritten.
AUTHORS_CUTOFF = "2026-12-05T16:45:10+00:00"


def authors_exposed(repo, ref="origin/main"):
    """main's commits dated (committed) after AUTHORS_CUTOFF whose author isn't a GitHub no-reply address. -> their
    shas, newest first, never an address (CI's log is public), or None where this checkout has no `ref`."""
    r = subprocess.run(["git", "-C", repo, "log", "--first-parent", "--format=%H %ct %ae", ref, "--"],
                       capture_output=True, text=True)
    if r.returncode:
        return None
    cutoff = datetime.datetime.fromisoformat(AUTHORS_CUTOFF).timestamp()
    rows = (line.split(" ", 2) for line in r.stdout.splitlines())
    return [sha for sha, at, email in rows
            if int(at) > cutoff and not re.fullmatch(r"[^@\s]+@users\.noreply\.github\.com", email, re.I)]


def accept_check_misses(sources):
    """#923, the Accept's one check (landing.unbound) on every merge path: sources {file name: its Python}. -> what
    misses it. Each function is read on its own (#923's must-keep 4, layer 8): its calls and its moves are the ones in
    its own body, never a nested function's or a lambda's (one never called guards nothing), and a nested function is
    named by its path (outer.inner)."""
    import ast
    calls, merges = {}, set()   # (file, function): the names it calls (review round 3: a call, never a comment's
    # words); the functions that move a branch here themselves

    def own(fn):   # the nodes of fn's own body: a nested def or lambda is its own function
        todo = list(ast.iter_child_nodes(fn))
        while todo:
            node = todo.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            yield node
            todo.extend(ast.iter_child_nodes(node))

    def moves(fn):   # review round 2: a git call's own words (a list, a tuple or the call's arguments), in order
        for node in own(fn):
            words = node.args if isinstance(node, ast.Call) else node.elts if isinstance(node, (ast.List, ast.Tuple)) \
                else []
            words = [w.value for w in words if isinstance(w, ast.Constant) and isinstance(w.value, str)]
            if "--ff-only" in words or any(a == "fetch" and b == "." for a, b in zip(words, words[1:])) or \
                    isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "ff_merge":
                return True
        return False

    def visit(f, node, path):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{path}.{child.name}" if path else child.name
                calls[(f, name)] = {getattr(c.func, "id", getattr(c.func, "attr", None))
                                    for c in own(child) if isinstance(c, ast.Call)}
                merges.add((f, name)) if moves(child) else None
                visit(f, child, name)
            elif not isinstance(child, ast.Lambda):
                visit(f, child, path if not isinstance(child, ast.ClassDef) else f"{path}.{child.name}".lstrip("."))
    for f, src in sources.items():
        visit(f, ast.parse(src), "")
    bad = []
    # review round 1: each merge entry point, by name, asks the check itself: GitHub's merge and its retry, the one
    # merge call (merge_guard.pr_merge through the Merge gate's checks hold), ready's hand-in; and every function that
    # moves a base to a task's branch here asks unbound_here
    for (f, name), check in (("merge_gate.py", "_merge_now"), "unbound_hold"), (("landing.py", "accept_hold"), "unbound_hold"), \
            (("merge_guard.py", "pr_merge"), "decide"), (("merge_gate.py", "_checks"), "accept_hold"), \
            (("hand_in.py", "finalize"), "unbound"):   # layer 8: pr_merge's holds are merge_gate.HOLDS (decide)
        if f in sources and check not in calls.get((f, name), ()):
            bad.append(f"{f}: {name} asks landing.{check} (#923)")
    # ff_merge: its callers ask; update_main: its base catching up with the remote's, no task's branch
    for f, name in sorted(merges - {("merge_gate.py", "ff_merge"), ("github.py", "update_main")}):
        if "unbound_here" not in calls[(f, name)]:
            bad.append(f"{f}: {name} merges a task here without landing.unbound_here (#923)")
    return bad


def text_files():
    for top in SHIPPED:
        for d, dirs, files in os.walk(J(top)):
            dirs[:] = [x for x in dirs if x not in ("__pycache__", "node_modules")]
            for f in files:
                if not f.endswith((".svg", ".png", ".pyc", ".woff2", ".ico")):
                    yield os.path.join(d, f)


class Repo(unittest.TestCase):
    def test_the_window_is_gone(self):
        """3.2 is one web app: no layout, no window mods, no keys of Shepherdr's own, no shared-module copies, no
        add-on or feature manifest, no herdr.dev listing. Of mods/, only the helpers that keep their 3.1 paths stay
        (shepherdr-task, shepherdr-artifact), and of lib/ only the marker 3.1's `shepherdr update` looks for."""
        for gone in ("layouts", "keys.json", "guard", "RECIPE.md", "preview.png", "scripts/parity.py", "lib/COPIES",
                     "lib/features.json", "lib/ui.js", "web/viewer"):
            self.assertFalse(os.path.exists(J(gone)), gone)
        self.assertEqual(sorted(os.listdir(J("mods"))), ["artifacts", "tasks"])
        self.assertTrue(os.path.isfile(J("mods", "tasks", "bin", "shepherdr-task")))
        self.assertTrue(os.path.isfile(J("mods", "artifacts", "bin", "shepherdr-artifact")))
        self.assertTrue(os.path.isfile(J("mods", "artifacts", "ARTIFACTS.md")))
        # layer 3c: lib/ also holds the settings declaration (docs/specs/layers/3c-effective-settings.md)
        self.assertEqual(sorted(os.listdir(J("lib"))), ["addons.json"])
        for f in ("ask-hook.sh", "ask-end.py", "session-note.sh"):
            self.assertTrue(os.path.isfile(J("hooks", f)), f)

    def test_the_one_herdr_mod(self):
        """herdr/open-shepherdr is all Shepherdr puts in the Herdr app: a popup opened by a key (place none, an
        overlay), one button that opens the web app's link, nothing imported from outside its folder, and it parses."""
        self.assertEqual(sorted(os.listdir(J("herdr"))), ["open-shepherdr", "window-notice"])
        self.assertEqual(sorted(os.listdir(J("herdr", "open-shepherdr"))), ["main.js", "mod.json"])
        mod = json.load(open(J("herdr", "open-shepherdr", "mod.json")))
        self.assertEqual(mod["place"], "none")
        self.assertEqual(mod["title"], "Shepherdr")
        self.assertEqual(mod["overlay"]["kind"], "popup")
        src = open(J("herdr", "open-shepherdr", "main.js"), encoding="utf-8").read()
        specs = re.findall(r"""from\s+["']([^"']+)["']""", src)
        self.assertTrue(specs)
        for spec in specs:
            self.assertIn(spec, ("herdr", "gpui-kit", "gpui-base"), f"herdr/open-shepherdr/main.js imports {spec}")
        self.assertEqual(src.count(".on_click("), 1, "one button")
        self.assertEqual(src.count('"Open Shepherdr"'), 1)
        self.assertIn("cx.open_url(this.link)", src)
        self.assertIn("web.json", src)
        self.assertNotIn(".tooltip(", src)
        # the key the installer merges opens this mod, by the name it installs it under
        text = open(J("bin", "shepherdr")).read()
        self.assertIn('BUTTON = "open-shepherdr"', text)
        self.assertIn('KEY = ("global", "ctrl-shift-o", f"mod.open:{BUTTON}")', text)
        if shutil.which("node"):
            with open(J("herdr", "open-shepherdr", "main.js"), "rb") as f:
                p = subprocess.run(["node", "--input-type=module", "--check"], stdin=f, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)

    def test_the_window_notice(self):
        """herdr/window-notice (SHEP-355) goes in the place of each of 3.1's window views: self-contained, place none, one
        button that opens the web app's link (at the space an Assistant tab names), never a tooltip, and it parses."""
        top = J("herdr", "window-notice")
        self.assertEqual(sorted(os.listdir(top)), ["blank.js", "full.js", "mod.json", "notice.js"])
        self.assertEqual(json.load(open(os.path.join(top, "mod.json"))), {"place": "none", "title": "Shepherdr"})
        for f in ("blank.js", "full.js", "notice.js"):
            src = open(os.path.join(top, f), encoding="utf-8").read()
            for spec in re.findall(r"""from\s+["']([^"']+)["']""", src):
                self.assertIn(spec, ("herdr", "gpui-kit", "gpui-base", "./notice.js"), f"{f} imports {spec}")
            self.assertNotIn(".tooltip(", src)
            if shutil.which("node"):
                p = subprocess.run(["node", "--input-type=module", "--check"], input=src, capture_output=True, text=True)
                self.assertEqual(p.returncode, 0, f + p.stderr)
        src = open(os.path.join(top, "notice.js"), encoding="utf-8").read()
        self.assertIn("Shepherdr 3.1's window views, retired", src[:200], "bin/shepherdr's is_notice() knows a notice by it")
        self.assertIn("Shepherdr 3.1's window views, retired", open(J("bin", "shepherdr")).read())
        self.assertEqual(src.count(".on_click("), 1, "one button")
        self.assertIn("web.json", src)
        if not shutil.which("node"):
            return
        # its link logic, with Herdr's modules stood in for
        body = re.sub(r"^import .*$", "", src, flags=re.M)
        stub = ("const div = () => 0, v_flex = () => 0, h_flex = () => 0, exec = async () => ({}), theme = () => ({}), "
                "props = () => ({}), shared = () => null; class View {}\n")
        test = """
const out = {
  link: linkOf('{"link":"https://box.example.ts.net/shepherdr/"}'), none: linkOf("not json"), plain: linkOf('{"link":"file:///x"}'),
  at: linkAt("https://box.example.ts.net/shepherdr/", { space: "spa1b2" }),
  remote: linkAt("https://box.example.ts.net/shepherdr/?x=1", { space: "vm/sp1" }),
  bad: linkAt("https://box.example.ts.net/shepherdr/", { space: "a b<script>" }),
  nolink: linkAt(null, { space: "sp1" }), words: WORDS.title };
console.log(JSON.stringify(out));"""
        p = subprocess.run(["node", "--input-type=module", "-e", stub + body + test], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), {
            "link": "https://box.example.ts.net/shepherdr/", "none": None, "plain": None,
            "at": "https://box.example.ts.net/shepherdr/?place=spa1b2",
            "remote": "https://box.example.ts.net/shepherdr/?x=1&place=vm%2Fsp1",
            "bad": "https://box.example.ts.net/shepherdr/", "nolink": None, "words": "Shepherdr now lives in the web app"})

    def test_every_plugin_has_its_page(self):
        """web/plugins.json lists the web app's plugins; each is a folder with its client.tsx."""
        plugins = json.load(open(J("web", "plugins.json")))["plugins"]
        self.assertTrue(plugins)
        self.assertEqual(len(plugins), len(set(plugins)), "a plugin is listed twice in web/plugins.json")
        for name in plugins:
            self.assertTrue(os.path.isfile(J("web", "plugins", name, "client.tsx")), f"web/plugins/{name}/client.tsx")

    def test_the_build_is_the_one_web_app(self):
        """package.json builds the web app only (3.1's recipe viewer is gone), plus shepherdr-mcp's one file beside it (MCP
        Apps on other machines: shepherdr-task machines sync ships web/dist/shepherdr-mcp.mjs), and what the web app no longer
        uses isn't installed."""
        pkg = json.load(open(J("package.json")))
        self.assertEqual(pkg["scripts"]["build"], "vite build --config web/vite.config.ts"
                         " && bun build service/mcp/cli.ts --target=node --outfile web/dist/shepherdr-mcp.mjs")
        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        for gone in ("tailwindcss", "@tailwindcss/vite", "@heroicons/react", "clsx"):
            self.assertNotIn(gone, deps)
        for kept in ("@novnc/novnc", "@xterm/xterm", "marked", "dompurify", "inter-ui", "react"):
            self.assertIn(kept, deps)

    def test_nothing_personal(self):
        # The upstream repo's public name is fine (feedback's default repo, SHEP-78); the account elsewhere isn't.
        names = r"eliasstravik(?!/shepherdr\b)|prospecterra|thekiln|vm-stravik|skills-me"
        bad = re.compile(r"/home/\w|/Users/\w|\.ts\.net|" + names)
        in_tests = re.compile(names)   # a test may name a made-up home folder or tailnet host (never shipped), but nobody real
        for p in text_files():
            pat = in_tests if re.search(r"\.test\.(ts|tsx|js)$", p) else bad
            with open(p, encoding="utf-8", errors="replace") as f:
                for n, line in enumerate(f, 1):
                    self.assertIsNone(pat.search(line), f"{os.path.relpath(p, ROOT)}:{n}: {line.strip()[:120]}")

    # A `title` on a page element is a hover popup; on a component it is a prop (a heading's words), and whatever
    # element the component puts it on is checked where it's written. An iframe's is its name for screen readers.
    TITLE_OK = {"iframe"}

    def test_no_hover_tooltips(self):
        """Nothing pops up on hover (SHEP-25): no `title=` tooltip in the web app. An icon-only control says its words
        with `aria-label` instead."""
        found = []
        for top in ("web/src", "web/plugins"):
            for d, _, files in os.walk(J(top)):
                for f in files:
                    if not f.endswith((".tsx", ".ts", ".html")):
                        continue
                    p = os.path.join(d, f)
                    with open(p, encoding="utf-8") as fh:
                        src = fh.read()
                    rel = os.path.relpath(p, ROOT)
                    for m in re.finditer(r"(?<![\w.-])title=", src):
                        # the tag it sits on: the last one still open (a <TaskDot /> in an earlier prop is closed)
                        tags = []
                        for t in re.finditer(r"<([A-Za-z][\w.]*)|/>|</[\w.]*>", src[:m.start()]):
                            if t.group(1):
                                tags.append(t.group(1))
                            elif tags:
                                tags.pop()
                        tag = tags[-1] if tags else "?"
                        if tag[:1].islower() and tag not in self.TITLE_OK:
                            found.append(f"{rel}:{src.count(chr(10), 0, m.start()) + 1}: title= on <{tag}>")
                    for m in re.finditer(r"setAttribute\(\s*['\"]title['\"]|\.title\s*=(?!=)", src):
                        if not src[max(0, m.start() - 8):m.start()].endswith("document"):
                            found.append(f"{rel}:{src.count(chr(10), 0, m.start()) + 1}: sets a title")
        self.assertFalse(found, "hover tooltips (use aria-label, or show the words):\n" + "\n".join(found))

    def test_text_boxes_show_focus_quietly(self):
        """No square outline around a text box on focus (SHEP-300: a phone drew one inside the rounded composer).
        Text fields drop the global outline; their box shows focus instead."""
        with open(J("web/src/ds.css"), encoding="utf-8") as fh:
            css = fh.read()
        for tag in ("input", "textarea"):
            self.assertRegex(css, r"(?m)^[^{\n]*(?<![\w.-])" + tag + r":focus-visible[^{\n]*\{outline:0\}",
                             f"{tag} still gets the global focus outline")
        self.assertIn(".cbox:focus-within{", css)
        self.assertIn(".inp:focus{", css)

    def test_task_ring_colours(self):
        """A working task's ring is the app's own yellow, not blue (SHEP-351); Needs you moved to red so the two never
        share a colour, and a status word coloured c-red has a rule behind it."""
        with open(J("web/src/ds.css"), encoding="utf-8") as fh:
            css = fh.read()
        self.assertRegex(css, r"\.tring\{[^}]*color:var\(--amber\)")
        self.assertIn(".tring.t-ask{color:var(--red)}", css)
        self.assertIn(".c-working{color:var(--amber)}", css)
        self.assertIn(".c-red{color:var(--red)}", css)
        self.assertNotRegex(css, r"\.tring[^{]*\{[^}]*var\(--blue\)")

    def test_no_tap_flash(self):
        """No browser box on a press (SHEP-303: Android Chrome flashed blue over every button). The page root turns
        the tap highlight off for everything under it, keyboard focus rings stay, and nothing turns it back on."""
        with open(J("web/src/ds.css"), encoding="utf-8") as fh:
            css = fh.read()
        self.assertRegex(css, r"(?<![\w.-])html\{[^}]*-webkit-tap-highlight-color:transparent")
        self.assertIn(":focus-visible{outline:2px solid var(--fg)", css)
        found = []
        for root, _, files in os.walk(J("web")):
            if "node_modules" in root or os.sep + "dist" in root:
                continue
            for f in files:
                if f.endswith((".css", ".tsx", ".ts", ".html")):
                    with open(os.path.join(root, f), encoding="utf-8") as fh:
                        src = fh.read()
                    for m in re.finditer(r"tap-?highlight-?color[\"']?\s*:\s*([^;}\n]+)", src, re.I):
                        if "transparent" not in m.group(1) and "rgba(0,0,0,0)" not in m.group(1).replace(" ", ""):
                            found.append(f"{os.path.relpath(os.path.join(root, f), J('.'))}: {m.group(0)}")
        self.assertFalse(found, "a tap highlight turned back on:\n" + "\n".join(found))

    def test_the_canvas_from_the_first_paint(self):
        """SHEP-311: the page's root, the browser's bar and the installed app's window are the canvas in each theme from
        the first paint: a phone shows them where the page hasn't drawn yet (the keyboard sliding up, under the gesture
        bar), so white in dark was a flash and a white strip."""
        css = open(J("web/src/ds.css")).read()
        light = re.search(r":root\{color-scheme:light;--canvas:(#[0-9a-f]+);", css)
        dark = re.search(r':root\[data-theme="dark"\]\{color-scheme:dark;--canvas:(#[0-9a-f]+);', css)
        night = re.search(r':root\[data-theme="night"\]\{color-scheme:dark;--canvas:(#[0-9a-f]+);', css)
        self.assertTrue(light and dark and night, "ds.css sets color-scheme with --canvas for light, dark and night")
        self.assertIn('@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){color-scheme:dark;--canvas:' + dark[1] + ";", css)
        self.assertIn("html{background:var(--canvas);", css)
        full = lambda c: "#" + "".join(ch * 2 for ch in c[1:]) if len(c) == 4 else c
        L, D, N = full(light[1]), full(dark[1]), full(night[1])
        # Night (#1505) is true black for OLED: the page, the bars and the installed app's window alike
        self.assertEqual(N, "#000000")
        html = open(J("web/index.html")).read()
        head = html[: html.index("</head>")]
        style = head[head.index("<style>") : head.index("</style>")]
        self.assertLess(head.index("<style>"), head.index("<script"), "the canvas comes before any script")
        self.assertIn("html{color-scheme:light;background:%s}" % L, style)
        self.assertIn('html:not([data-theme="light"]){color-scheme:dark;background:%s}' % D, style)
        self.assertIn('html[data-theme="night"]{color-scheme:dark;background:%s}' % N, style)
        self.assertIn('html[data-theme="dark"]{color-scheme:dark;background:%s}' % D, style)
        self.assertIn('<meta name="color-scheme" content="light dark" />', head)
        # SHEP-341: the browser's bar is right with no script, by media, and the script sets every one of them
        self.assertIn('<meta name="theme-color" media="(prefers-color-scheme: light)" content="%s" />' % L, head)
        self.assertIn('<meta name="theme-color" media="(prefers-color-scheme: dark)" content="%s" />' % D, head)
        self.assertEqual(head.count('name="theme-color"'), 2)
        self.assertIn("querySelectorAll('meta[name=theme-color]')", head)
        self.assertIn("night ? '%s' : dark ? '%s' : '%s'" % (N, D, L), head)
        self.assertIn("interactive-widget=resizes-content", head)
        self.assertIn("viewport-fit=cover", head)
        prefs = open(J("web/src/prefs.ts")).read()
        self.assertIn("const BAR = { light: '%s', dark: '%s', night: '%s' }" % (L, D, N), prefs)
        self.assertIn("bar.content = BAR[look()]", prefs)
        self.assertIn("querySelectorAll<HTMLMetaElement>('meta[name=theme-color]')", prefs)
        # SHEP-341: the manifest linked with no script is dark, the app's own: an installed Android app keeps the one
        # it was installed with and paints the window under the gesture bar in its background_color (the white strip
        # of 3.2.2, whose default manifest was white). Light swaps in manifest-light. The same URL stays dark, so an
        # app installed from it sees the new colours at its next manifest check and Chrome updates it.
        self.assertIn('<link rel="manifest" href="manifest.webmanifest"', head)
        self.assertIn("const MANIFEST = { light: 'manifest-light.webmanifest', dark: 'manifest.webmanifest', night: 'manifest-night.webmanifest' }", prefs)
        self.assertIn("if (!dark || night) document.querySelector('link[rel=manifest]').setAttribute('href', night ? 'manifest-night.webmanifest' : 'manifest-light.webmanifest')", head)
        md = json.load(open(J("web/public/manifest.webmanifest")))
        ml = json.load(open(J("web/public/manifest-light.webmanifest")))
        mn = json.load(open(J("web/public/manifest-night.webmanifest")))
        self.assertEqual((mn["background_color"], mn["theme_color"]), (N, N))
        # 3.2.2's dark one, still linked by a page loaded before this: the same as the default
        self.assertEqual(json.load(open(J("web/public/manifest-dark.webmanifest"))), md)
        self.assertEqual((ml["background_color"], ml["theme_color"]), (L, L))
        self.assertEqual((md["background_color"], md["theme_color"]), (D, D))
        # the same app in either (the same id: a new id would install a second app): only the colours differ
        self.assertEqual(md["id"], "./")
        for k in ("background_color", "theme_color"):
            ml.pop(k), md.pop(k), mn.pop(k)
        self.assertEqual(ml, md)
        self.assertEqual(mn, md)
        # the bottom under the gesture bar: the phone's bottom bar runs under it, and without that bar (a tablet, an
        # unfolded phone) the layout keeps the inset clear, painted by the page's canvas
        self.assertIn(".bar{padding-bottom:calc(12px + env(safe-area-inset-bottom))}", css)
        styles = open(J("web/src/styles.css")).read()
        self.assertIn(".app:not(.phone) .device{padding-bottom:env(safe-area-inset-bottom)}", styles)

    def test_no_component_made_inside_a_dialog(self):
        """A dialog with fields is opened with openForm (SHEP-308): a component made inside openDialog's render is a
        new one at each redraw of the app, so its fields are swapped for new ones and the one being typed in loses
        its focus (on a phone the keyboard opening redraws the app, so it closed at once)."""
        found = []
        for top in ("web/src", "web/plugins"):
            for d, _, files in os.walk(J(top)):
                for f in files:
                    if not f.endswith(".tsx"):
                        continue
                    p = os.path.join(d, f)
                    with open(p, encoding="utf-8") as fh:
                        src = fh.read()
                    for m in re.finditer(r"openDialog\(\s*\(\w*\)\s*=>\s*\{(?:(?!\n  \S).)*?\b(?:const|function) [A-Z]\w*\s*(?:=|\()", src, re.S):
                        found.append(f"{os.path.relpath(p, ROOT)}:{src.count(chr(10), 0, m.start()) + 1}")
        self.assertFalse(found, "a component made inside openDialog's render (use openForm):\n" + "\n".join(found))

    def test_no_old_herdr_names_of_ours(self):
        """3.2.27: Shepherdr's own tools, tags, labels, variables and folders say shepherdr-, never herdr- (Herdr's name:
        herdr-core, the Herdr app and herdr.dev keep theirs). The old names stay only where old things are read or moved:
        the rename itself (rename.py), the reader of old session logs (core/legacy-names.js), the changelog, an old
        installer kept as a test fixture, the tests of those, and a line that says "old name on purpose"."""
        import sys
        sys.path.insert(0, J("mods", "tasks", "bin"))
        from shepherdr_task.rename import old_in
        allowed = {"mods/tasks/bin/shepherdr_task/rename.py", "core/legacy-names.js", "CHANGELOG.md", "test/test_rename.py",
                   "test/home_guard.py", "core/legacy-names.test.js", "test/test_repo.py", "docs/upgrading.md",
                   "docs/agents-and-terms.md"}
        files = subprocess.run(["git", "ls-files"], cwd=ROOT, stdout=subprocess.PIPE, universal_newlines=True).stdout.split()
        bad = []
        for rel in files:
            if rel in allowed or rel.startswith("test/fixtures/") or not os.path.isfile(J(rel)):
                continue
            try:
                with open(J(rel), encoding="utf-8") as f:
                    lines = f.read().split("\n")
            except UnicodeDecodeError:
                continue
            # a "\\n" or "\\t" written in a string hides the word's start from \\b: read it as a space
            bad += [f"{rel}:{i + 1}: {line.strip()[:120]}" for i, line in enumerate(lines) if old_in(re.sub(r"\\[nt]", " ", line), code=True)
                    and "old name on purpose" not in line]
        self.assertEqual(bad, [], "old herdr- names of ours: rename them to shepherdr- (rename.py moves machines over)")

    def test_no_leftovers(self):
        for p in text_files():
            name = os.path.basename(p)
            self.assertNotRegex(name, r"\.bak|\.orig$|\.new$|^zz-", os.path.relpath(p, ROOT))

    def test_core_is_plain(self):
        """core/ runs in the service and the browser: no Herdr, GPUI, Node or Bun imports."""
        for f in os.listdir(J("core")):
            if f.endswith(".js") and not f.endswith(".test.js"):
                src = open(J("core", f), encoding="utf-8").read()
                for spec in re.findall(r'''from\s+["']([^"']+)["']''', src):
                    self.assertTrue(spec.startswith("./"), f"core/{f} imports {spec}")

    def test_every_task_merge_goes_through_the_one_merge_guard(self):
        """dmalis/shepherdr#411: a hold one kind of task needed was once added to four merge paths, and three were
        missed. shepherdr-task asks GitHub to merge a task's pull request only in merge_guard.pr_merge(), which asks the GitHub port's
        GhCli.merge (the one file that holds the gh call: github_port.py), and Triage's
        merge-call hold (triage_fix.queue_hold) is asked only there (the fork's sync merges its own way: tools/sync)."""
        bad = []
        folder = J("mods", "tasks", "bin", "shepherdr_task")
        for f in sorted(os.listdir(folder)):
            if not f.endswith(".py"):
                continue
            with open(os.path.join(folder, f), encoding="utf-8") as fh:
                src = fh.read()
            # a call's first arguments ("pr", "merge", ...), not a list naming the command (ghbudget.held(["pr", "merge"]))
            if f != "github_port.py" and re.search(r"""\(\s*["']pr["']\s*,\s*["']merge["']""", src):
                bad.append(f"{f}: gh pr merge (use merge_guard.pr_merge)")
            # layer 3b: the call itself is the GitHub port's (GhCli.merge), asked only by merge_guard.pr_merge
            if f not in ("merge_guard.py", "github_port.py") and re.search(r"\.merge\(", src) and re.search(r"\bGhCli\b|\bgithub_port\b", src):
                bad.append(f"{f}: GhCli.merge (merge_guard.pr_merge asks it)")
            # layer 8: and in the Merge gate's one list of holds (merge_gate.HOLDS), which pr_merge asks
            if f not in ("merge_guard.py", "merge_gate.py", "triage_fix.py") and re.search(r"\bqueue_hold\s*\(", src):
                bad.append(f"{f}: queue_hold (merge_guard.hold asks it)")
        self.assertEqual(bad, [])

    def test_the_line_to_land_has_one_owner(self):
        """The landing queue that circled (2026-12-05): each task once worked out its place itself, and a head cleared
        to land rejoined at the end, so a repo's tasks each waited "after" the next for hours. The line's record (the
        task's land_line) is read and written only in land_line.py, whose line() is the one order of a base."""
        folder = J("mods", "tasks", "bin", "shepherdr_task")
        bad = []
        for f in sorted(os.listdir(folder)):
            if f.endswith(".py") and f != "land_line.py":
                with open(os.path.join(folder, f), encoding="utf-8") as fh:
                    src = fh.read()
                if re.search(r"""["']land_line["']|land_line\.KEY|\bimport\b[^\n]*\bKEY\b[^\n]*land_line|from \.land_line import[^\n]*\bKEY\b""", src):
                    bad.append(f"{f}: reads or writes the line's record (ask land_line: hold, line, landed)")
        self.assertEqual(bad, [])

    def test_every_merge_path_checks_the_accept_in_one_place(self):
        """dmalis/shepherdr#923: the person's Accept binds one head and one destination, and six merge paths once each
        compared them their own way, or not at all. Only landing.py reads what the Accept was for (landing_accepted's
        head and base); each merge path asks its one check (landing.unbound, through unbound_hold or unbound_here)."""
        folder = J("mods", "tasks", "bin", "shepherdr_task")
        read = re.compile(r"""landing_accepted["']\]?\)?\s*(?:\.get\(\s*|\[\s*)["'](?:head|base)|:=\s*t\.get\(["']landing_accepted""")
        bad = []
        for f in sorted(os.listdir(folder)):
            if f.endswith(".py") and f != "landing.py":
                with open(os.path.join(folder, f), encoding="utf-8") as fh:
                    if read.search(fh.read()):
                        bad.append(f"{f}: reads the Accept's head or base (landing.unbound compares them)")
        sources = {}
        for f in sorted(os.listdir(folder)):
            if f.endswith(".py"):
                with open(os.path.join(folder, f), encoding="utf-8") as fh:
                    sources[f] = fh.read()
        bad += accept_check_misses(sources)
        self.assertEqual(bad, [])

    def test_the_accept_guard_reads_each_function_on_its_own(self):
        """#923's must-keep 4 (layer 8): a check inside a nested function that is never called guards nothing. Each
        function's calls and moves are its own, never a nested function's, so a merge here beside an uncalled nested
        check, and a nested function that merges without the check, both fail the guard; a function that asks the
        check itself before it merges passes."""
        ok = "def ff(s, t):\n    if unbound_here(s, t):\n        return\n    git(f, 'merge', '--ff-only', t['branch'])\n"
        outer = ("def ff(s, t):\n    def never():\n        return unbound_here(s, t)\n"
                 "    git(f, 'merge', '--ff-only', t['branch'])\n")
        inner = ("def ff(s, t):\n    unbound_here(s, t)\n    def later():\n"
                 "        git(f, 'merge', '--ff-only', t['branch'])\n    return later\n")
        self.assertEqual([m for m in accept_check_misses({"x.py": ok}) if m.startswith("x.py")], [])
        self.assertIn("x.py: ff merges a task here without landing.unbound_here (#923)", accept_check_misses({"x.py": outer}))
        self.assertIn("x.py: ff.later merges a task here without landing.unbound_here (#923)",
                      accept_check_misses({"x.py": inner}))

    def test_every_install_health_check_goes_through_the_one_runner(self):
        """Layer 4a (#846): the install step's health is one ordered list of named checks run by tools/sync/health.py,
        the one place that waits (a not-yet is asked again until its deadline, a real failure fails at once). The four
        callers (health, rollback, stand_down, recover) ask install.health_result and read its Result; none builds the
        lists, runs a check or loops and sleeps on its own. A new check is one more Check in a list."""
        sync = J("tools", "sync")
        src = {f: open(os.path.join(sync, f), encoding="utf-8").read() for f in os.listdir(sync) if f.endswith(".py")}
        bad = []
        for f, text in src.items():
            code = re.sub(r"\s*#[^\n]*|\"\"\"[^\"]*\"\"\"", "", text)
            if f != "health.py" and re.search(r"\bhealth_lines\b|\bNotUp\b|\bdef until\b|\bweb_served\b", code):
                bad.append(f"{f}: an older health helper (health.py's Check and Pending replace it)")
            if f not in ("install.py", "health.py") and re.search(r"\brun_checks\s*\(|\bhealth\.health\s*\(", code):
                bad.append(f"{f}: runs checks itself (install.health_result runs them)")
        install = src["install.py"]
        for name in ("health", "rollback", "stand_down", "recover"):
            body = re.search(rf"^def {name}\(.*?(?=^def )", install, re.S | re.M)
            if not body or "health_result(" not in body.group(0):
                bad.append(f"install.{name} doesn't ask health_result")
            elif re.search(r"\bchecks\(|run_checks\(|Check\(", body.group(0)):
                bad.append(f"install.{name} builds or runs checks itself")
            code = re.sub(r"\s*#[^\n]*|\"\"\"[^\"]*\"\"\"", "", body.group(0)) if body else ""
            if re.search(r"\bwhile\b|\bfor\b[^\n]*\brange\(|\bclock\(\)|\bsleep\(", re.sub(r"\bsleep=|sleep\)|\bsleep,", "", code)):
                bad.append(f"install.{name} loops, sleeps or reads the clock on its own (health.settle waits)")
        # one place waits: sleeping and the clock's loops in the health code are health.settle's alone
        if re.search(r"\bsleep\(", re.sub(r"\bsleep=|sleep\)|\bsleep,", "", src["channel.py"])):
            bad.append("channel.py sleeps on its own")
        self.assertEqual(bad, [])

    def test_service_spawns_in_its_session(self):
        """Every program the service starts lands in Shepherdr's own herdr-core session (SHEP-294): Bun.spawn and
        Bun.spawnSync only in service/spawn.ts (its helpers give each child an explicit env with HC_SESSION), and node's
        child_process only with an env of its own."""
        bad = []
        for d, dirs, files in os.walk(J("service")):
            dirs[:] = [x for x in dirs if x != "node_modules"]
            for f in files:
                path = os.path.join(d, f)
                rel = os.path.relpath(path, ROOT)
                if not f.endswith((".ts", ".js")) or re.search(r"\.test\.[tj]s$", f) or rel == "service/spawn.ts":
                    continue
                with open(path, encoding="utf-8") as fh:
                    # its code, not its comments
                    src = re.sub(r"/\*.*?\*/|(?<![:\"'`])//[^\n]*", "", fh.read(), flags=re.S)
                if re.search(r"\bBun\s*\.\s*(spawn|spawnSync\b|\$)", src):
                    bad.append(f"{rel}: Bun.spawn (use ./spawn.ts)")
                if re.search(r"""["'](node:)?child_process["']""", src):
                    for call in re.finditer(r"\b(spawn|spawnSync|exec|execSync|execFile|execFileSync|fork)\s*\(", src):
                        # the call's own line(s), up to its closing: an env of its own
                        tail = src[call.end():call.end() + 400].split("\n\n")[0]
                        if "env" not in tail.split(")\n")[0]:
                            bad.append(f"{rel}: {call.group(1)}( without env")
        self.assertEqual(bad, [])

    def test_every_chrome_skips_the_keychain(self):
        """Every Chrome Shepherdr (or its tests, or a note telling an agent how) starts itself gets --use-mock-keychain
        and --password-store=basic: without them a Mac asks for 'Chromium Safe Storage' in the keychain, again on every
        Deny. A launch line is one naming --user-data-dir, --headless=new or --remote-debugging-port; the flags (or
        shepherdr-browser's $NO_KEYCHAIN) must be in it or the lines around it (one argument list)."""
        launch = re.compile(r"--user-data-dir|--headless=new|--remote-debugging-port")
        files = list(text_files()) + [J("AGENTS.md")]
        for top in ("test", "docs", "web/demo"):
            for d, dirs, fs in os.walk(J(top)):
                dirs[:] = [x for x in dirs if x not in ("__pycache__", "node_modules")]
                files += [os.path.join(d, f) for f in fs if f.endswith((".py", ".ts", ".md", ".sh"))]
        found = 0
        for f in files:
            if os.path.abspath(f) == os.path.abspath(__file__):
                continue
            try:
                lines = open(f, encoding="utf-8").read().split("\n")
            except (UnicodeDecodeError, OSError):
                continue
            for i, line in enumerate(lines):
                if not launch.search(line):
                    continue
                found += 1
                near = "\n".join(lines[max(0, i - 3):i + 4])
                ok = "$NO_KEYCHAIN" in near or ("--use-mock-keychain" in near and "--password-store=basic" in near)
                self.assertTrue(ok, f"{os.path.relpath(f, ROOT)}:{i + 1} starts Chrome without the keychain flags")
        self.assertGreaterEqual(found, 5, "the launch lines were found")
        browser = open(J("bin", "shepherdr-browser"), encoding="utf-8").read()
        self.assertIn('NO_KEYCHAIN="--use-mock-keychain --password-store=basic"', browser)

    def test_version_everywhere(self):
        v = re.search(r'^VERSION = "([^"]+)"', open(J("bin", "shepherdr")).read(), re.M).group(1)
        self.assertEqual(v, "3.2.31")
        self.assertEqual(json.load(open(J("package.json")))["version"], v)
        self.assertRegex(open(J("CHANGELOG.md")).read(), rf"(?m)^## {re.escape(v)}\b", "CHANGELOG's newest entry")
        self.assertEqual(re.search(r"(?m)^## (\d+\.\d+\.\d+)", open(J("CHANGELOG.md")).read()).group(1), v, "CHANGELOG's top heading")
        self.assertIn(v, open(J("README.md")).read())


if __name__ == "__main__":
    unittest.main()


def shell_scripts():
    """Every shipped shell script: install.sh and any file under the shipped folders whose first line runs sh or bash."""
    yield J("install.sh")
    for f in text_files():
        try:
            with open(f, encoding="utf-8") as fh:
                first = fh.readline()
        except (UnicodeDecodeError, OSError):
            continue
        if re.match(r"#!\s*(/usr/bin/env\s+)?(/bin/)?(ba)?sh\b", first):
            yield f


class LsofNeverByNameAlone(unittest.TestCase):
    """GitHub #948: on a Mac herdr-core's PATH can lack /usr/sbin, where lsof is, so a bare lsof finds nothing and says
    nothing. Shipped code gets it from shepherdr_task.base.lsof_path (Python), else the line that names the program also
    names /usr/sbin/lsof (shell: "$(command -v lsof || echo /usr/sbin/lsof)")."""

    NAMED = re.compile(r"""(["'`])lsof\1""")                       # ["lsof", …], which("lsof")
    RUN = re.compile(r"(?<![\w$/.-])lsof\s+-|(?:\$\(|[|;&]|^)\s*lsof\s+[\"'$]")   # lsof -p …, $(lsof "$f")

    @classmethod
    def bare(cls, line):
        if line.lstrip().startswith(("#", "//", "/*", "*")) or "/usr/sbin/lsof" in line:
            return False
        return bool(cls.NAMED.search(line) or cls.RUN.search(line))

    def test_no_bare_lsof(self):
        bad = []
        for p in text_files():
            if p.endswith(".md") or re.search(r"\.test\.[tj]sx?$", p):
                continue
            with open(p, encoding="utf-8", errors="replace") as f:
                bad += [f"{os.path.relpath(p, ROOT)}:{n}: {line.strip()[:120]}" for n, line in enumerate(f, 1) if self.bare(line)]
        self.assertEqual(bad, [], "a bare lsof: on a Mac it may not be on PATH")

    def test_the_rule_sees_each_way_of_running_it_bare(self):
        for line in ('      f=$(lsof -p "$p" -Fn 2>/dev/null)', '    lsof -n -p "$pids" -Fpn', '    if not shutil.which("lsof"):',
                     '    run(["lsof", "-p", p, "-Fn"])', "exec(`lsof -iTCP`)", 'x=$(lsof "$file")'):
            self.assertTrue(self.bare(line), line)
        for line in ('      f=$("$(command -v lsof || echo /usr/sbin/lsof)" -p "$p" -Fn)', '    lsof = lsof_path()',
                     'return shutil.which("lsof") or shutil.which("/usr/sbin/lsof")', "// lsof -F's sockets",
                     'say("lsof didn\'t see the connection either")'):
            self.assertFalse(self.bare(line), line)


class AssistantLeavesThePersonsOwn(unittest.TestCase):
    """Layer 11 (Feedback 296b6a2db0, be3eb38d8f; VISION's promise 5): an Assistant offered the person to press Trust
    in a reviewer's screen, and after a refusal to do a task's work itself outside Shepherdr. Its instructions say
    neither is its own to do, in the places it reads at those moments."""

    def test_a_prompt_on_an_agents_screen_and_a_refusal(self):
        with open(os.path.join(ROOT, "templates", "assistant.md")) as f:
            a = f.read()
        self.assertIn("is already theirs: never alert for it, and never answer it, press its keys or offer to (in words "
                      "or as a card's choice): say which agent's terminal it waits in.", a)
        self.assertIn("If a command refuses (checks failing, conflicts, a guard), say why and what fixes it, and the task "
                      "waits; don't work around it, and never offer to do its work yourself or outside Shepherdr instead.", a)
        self.assertIn("Never write or edit code yourself.", a)

    def test_an_added_task_is_never_called_started(self):
        """Layer 3 (Feedback f073dac835): an Assistant ran only add and told the person its worker would do it."""
        with open(os.path.join(ROOT, "templates", "assistant.md")) as f:
            a = f.read()
        self.assertIn("`add` alone starts nothing: never tell the person a task's agent is on it, or will do it, before "
                      "its start said so.", a)


class NoTaskNumbers(unittest.TestCase):
    """SHEP-322: the person never sees or types a task number. The agents' instructions name a task by its title;
    its key (SHOP-2) is for commands only, and the prefix is nobody's to pick any more."""

    def read(self, name):
        with open(os.path.join(ROOT, "templates", name)) as f:
            return f.read()

    def test_the_assistant_names_tasks_by_title(self):
        a = self.read("assistant.md")
        for gone in ("PREFIX-n", "by its ID", "config --prefix", "The prefix is yours to pick", "by ID (", "PREFIX-An"):
            self.assertNotIn(gone, a)
        self.assertIn("name a task by its title, never by a key or a number", a)
        self.assertIn("Every `shepherdr-task` command takes a task by its title", a)
        self.assertIn("never write it in anything the person reads", a)
        self.assertIn("which wait, by title.", a)
        # the news it gets: the title in its words, the key only in the tag
        for line in re.findall(r"<shepherdr-news task=\"[A-Z]+-\d+\" event=\"[a-z-]+\"[^>]*>([^<]*)</shepherdr-news>", a):
            self.assertNotRegex(line, r"\b[A-Z]{2,}-\d+\b", line)
        # what it says to the person, in its examples, never holds a key
        for said in re.findall(r'\("([^"]+)"\)', a):
            self.assertNotRegex(said, r"\b[A-Z]{2,}-\d+\b", said)

    def test_the_worker_names_tasks_by_title(self):
        w = self.read("worker.md")
        self.assertIn("Name tasks by their titles in everything you write", w)
        self.assertIn("is for commands only: never write it anywhere the person reads", w)
        self.assertIn("[@Fix login](task:", w)

    def test_the_worker_proof_starts_with_for_you(self):
        w = self.read("worker.md")
        proof = next(l for l in w.splitlines() if l.startswith("- Proof,"))
        self.assertLess(proof.index('"For you"'), proof.index("what changed"))
        for words in ("check or decide", "could not prove", "decisions you took on your own"):
            self.assertIn(words, proof)


class ShellScripts(unittest.TestCase):
    """#731: macOS /bin/sh is bash 3.2, which scans a here-doc inside $( ) for quotes, so one apostrophe in its
    text breaks the whole script ("unexpected EOF while looking for matching `''"). Shipped scripts keep
    here-docs out of $( ), and each one parses."""

    def test_found_the_scripts(self):
        names = {os.path.relpath(f, ROOT) for f in shell_scripts()}
        self.assertIn(os.path.join("hooks", "session-note.sh"), names)
        self.assertIn("install.sh", names)
        self.assertIn(os.path.join("hooks", "ask-hook.sh"), names)
        self.assertIn(os.path.join("bin", "shepherdr-browser"), names)
        self.assertIn(os.path.join("bin", "shepherdr-desktop"), names)

    def test_no_here_doc_inside_command_substitution(self):
        # $( up to its first ), across lines, holding a here-doc (<< or <<-, not the <<< here-string)
        pat = re.compile(r"\$\([^)]*?(?<!<)<<-?(?!<)\s*['\"]?\w")
        for f in shell_scripts():
            with open(f, encoding="utf-8") as fh:
                m = pat.search(fh.read())
            self.assertIsNone(m, f"{os.path.relpath(f, ROOT)}: here-doc inside $( ): {m and m.group(0)!r}")

    def test_pattern_catches_the_old_note(self):
        pat = re.compile(r"\$\([^)]*?(?<!<)<<-?(?!<)\s*['\"]?\w")
        self.assertTrue(pat.search("note=$(cat <<'JSON'\nthe person's message\nJSON\n)"))
        self.assertTrue(pat.search("x=$(\n  cat <<EOF\nhi\nEOF\n)"))
        self.assertFalse(pat.search('new=$(jq -r .a <<<"$out")'))

    def test_no_bash4_builtins(self):
        # #736: macOS's /bin/bash 3.2 has no mapfile/readarray; restart.sh died there before restarting anything
        pat = re.compile(r"^[^#\n]*\b(mapfile|readarray)\b", re.M)
        for f in shell_scripts():
            with open(f, encoding="utf-8") as fh:
                m = pat.search(fh.read())
            self.assertIsNone(m, f"{os.path.relpath(f, ROOT)}: bash 4's {m and m.group(1)} (a while read loop works on 3.2)")

    def test_each_parses(self):
        # #908: macOS's bash is 3.2, and `bash -n` on a script that quotes an apostrophe inside a double-quoted ${...}
        # fails there ("syntax error near unexpected token `('"); plain bash fails it too, bash --posix and dash don't.
        # So every script parses under plain bash, and one whose first line says sh also under sh (dash here).
        import shutil
        import subprocess
        for f in shell_scripts():
            with open(f, encoding="utf-8") as fh:
                first = fh.readline()
            runs = [["bash", "-n"]] + ([] if "bash" in first else [["sh", "-n"]])
            for cmd in runs:
                if not shutil.which(cmd[0]):
                    continue
                out = subprocess.run(cmd + [f], capture_output=True, text=True)
                self.assertEqual(out.returncode, 0, f"{' '.join(cmd)} {os.path.relpath(f, ROOT)}: {out.stderr}")


class SessionNote(unittest.TestCase):
    """SHEP-42, SHEP-48: the chat's SessionStart hook (hooks/session-note.sh) adds every agent's Reactions
    words (shepherdr-task _session-note, on or off by its space) to its JSON: an Assistant's, a task worker's, an
    agent tab's. Outside Herdr it says nothing. hc and shepherdr-task are fakes."""

    def run_hook(self, role, terminal="t5", stdin=""):
        import shutil
        import subprocess
        import tempfile
        if not shutil.which("jq"):
            self.skipTest("needs jq")
        d = tempfile.mkdtemp()
        log = os.path.join(d, "asked")
        with open(os.path.join(d, "hc"), "w") as f:
            f.write(f"#!/bin/sh\necho '{json.dumps({'labels': {'shepherdr.role': role} if role else {}})}'\n")
        # what _session-note prints: JSON string content, escaped
        with open(os.path.join(d, "words"), "w") as f:
            f.write(json.dumps(' Reactions (on in Settings): <hc react="👀" to="x"/>', ensure_ascii=False)[1:-1])
        with open(os.path.join(d, "shepherdr-task"), "w") as f:
            f.write(f"#!/bin/sh\necho \"$@\" >> {log}\ncat {d}/words\n")
        for x in ("hc", "shepherdr-task"):
            os.chmod(os.path.join(d, x), 0o755)
        env = {**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "HC_TERMINAL_ID": terminal}
        if not terminal:
            env.pop("HC_TERMINAL_ID")
        out = subprocess.run(["sh", os.path.join(ROOT, "hooks", "session-note.sh")], capture_output=True, text=True, env=env, input=stdin)
        if not terminal:
            return out.stdout, os.path.exists(log)
        ctx = json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"]
        if not os.path.exists(log):
            return ctx, ""
        with open(log) as f:
            return ctx, f.read()

    def test_an_assistant_gets_its_reactions_words(self):
        ctx, asked = self.run_hook("coordinator")
        self.assertTrue(ctx.startswith("Shepherdr chat:"))
        self.assertTrue(ctx.endswith('`shepherdr-artifact guide` first. Reactions (on in Settings): <hc react="👀" to="x"/>'), ctx[-120:])
        self.assertEqual(asked.split(), ["_session-note", "t5"])

    def test_a_worker_and_an_agent_tab_get_theirs_too(self):
        for role, terminal in ((None, "t9"), ("", "t11")):
            ctx, asked = self.run_hook(role, terminal)
            self.assertTrue(ctx.endswith('`shepherdr-artifact guide` first. Reactions (on in Settings): <hc react="👀" to="x"/>'), ctx[-120:])
            self.assertEqual(asked.split(), ["_session-note", terminal])

    def test_it_passes_on_how_the_session_started(self):
        """Claude Code and Codex give the hook their JSON on stdin; its source (clear, compact...) goes to shepherdr-task, so
        an Assistant is pointed back at its instructions after /clear or /compact. None: asked as before."""
        for src in ("clear", "compact", "startup"):
            _, asked = self.run_hook("coordinator", stdin=json.dumps({"session_id": "x", "hook_event_name": "SessionStart", "source": src, "cwd": "/a b"}, indent=1))
            self.assertEqual(asked.split(), ["_session-note", "t5", "--source", src])
        _, asked = self.run_hook("coordinator", stdin="")
        self.assertEqual(asked.split(), ["_session-note", "t5"])

    def test_outside_herdr_it_says_nothing(self):
        out, asked = self.run_hook(None, "")
        self.assertEqual(out, "")
        self.assertFalse(asked)


class TestsOnAThrowawayHome(unittest.TestCase):
    """SHEP-147: no test reaches the person's real home (its question hook, chat cards, data, herdr-core)."""

    def test_every_test_file_loads_the_guard_first(self):
        import ast
        for f in sorted(os.listdir(J("test"))):
            if f.startswith("test") and f.endswith(".py"):
                body = ast.parse(open(J("test", f)).read()).body
                first = next(n for n in body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)))
                self.assertTrue(isinstance(first, ast.Import) and first.names[0].name == "home_guard",
                                f"test/{f}: `import home_guard` must be its first statement")
        preload = open(J("test", "preload.ts")).read()
        self.assertIn("SHEPHERDR_HC", preload)
        self.assertIn("HC_TERMINAL_SOCKET", preload)

    def test_the_run_is_on_a_throwaway_home(self):
        self.assertNotEqual(os.path.realpath(os.path.expanduser("~")), home_guard.REAL)
        for k in ("HC_TERMINAL_SOCKET", "HC_TERMINAL_ID", "HERDR_APP_HOME"):
            self.assertNotIn(k, os.environ)

    def test_touching_the_real_home_fails_at_once(self):
        import subprocess
        hook = os.path.join(home_guard.REAL, ".local", "share", "shepherdr-tools", "ask", "ask-hook.sh")
        with self.assertRaises(home_guard.RealHome):
            open(hook)
        with self.assertRaises(home_guard.RealHome):
            open(os.path.join(home_guard.REAL, ".config", "herdr-app", "data", "chat-asks", "req", "x.json"), "w")
        with self.assertRaises(home_guard.RealHome):
            subprocess.run(["true"], env={"HOME": home_guard.REAL, "PATH": os.environ["PATH"]})
        with self.assertRaises(home_guard.RealHome):
            subprocess.run(["true"], env={"PATH": os.environ["PATH"]})
        # this repo's own files are fine, wherever its worktree lives
        open(J("README.md")).close()
        subprocess.run(["true"], check=True)

    def test_an_old_name_of_ours_in_a_programs_environment_fails_at_once(self):
        """Feedback 66b22543d2: a rebased test still set HERDR_TASK_SETTINGS after main renamed it SHEPHERDR_TASK_SETTINGS;
        the program it started ignored it and read the settings file its HOME holds instead of the test's."""
        import subprocess
        env = {**os.environ, "HERDR_TASK_SETTINGS": "/x/settings.json"}
        with self.assertRaises(home_guard.RealHome) as e:
            subprocess.run(["true"], env=env)
        self.assertIn("HERDR_TASK_SETTINGS is the old name of SHEPHERDR_TASK_SETTINGS", str(e.exception))
        # with its new name beside it (an older install's terminal, kept on purpose), or Herdr's own names: fine
        subprocess.run(["true"], env={**env, "SHEPHERDR_TASK_SETTINGS": "/x/settings.json"}, check=True)
        subprocess.run(["true"], env={**os.environ, "HERDR_RELEASES_URL": "x", "HERDR_APP_HOME": "y"}, check=True)
        # an older install's terminal, tested on purpose (test_rename's stand-in), says so
        subprocess.run(["true"], env={**env, home_guard.OLD_ON_PURPOSE: "1"}, check=True)


class ATestsCoreNeverTakesALiveName(unittest.TestCase):
    """dmalis/shepherdr#899: a core a test starts lives in the run's own runtime folder, never the real one under a live
    session's name (a leaked one held the live Insiders session's socket and blocked its first install)."""

    @staticmethod
    def core_script(d):
        """A script named herdr-core that runs until it is told to stop (a process answers to its script's name)."""
        core = os.path.join(d, "herdr-core")
        with open(core, "w") as f:
            f.write("#!/bin/sh\ntrap 'exit 0' TERM\nwhile :; do sleep 0.2; done\n")
        os.chmod(core, 0o755)
        return core

    class Orphan:
        """A process this test didn't start as its child (it was reparented), as another run's core is."""

        def __init__(self, pid):
            self.pid = pid

        def poll(self):
            return None if os.path.exists(f"/proc/{self.pid}") else 0

        def kill(self):
            try:
                os.kill(self.pid, 9)
            except OSError:
                pass

        def wait(self, timeout=None):
            for _ in range(100):
                if self.poll() is not None:
                    break
                time.sleep(0.05)

    def fake_core(self, session, runtime=None, home=None, child=True):
        """A process named herdr-core, started the way a leak starts one: out of a test's sight (a shell the test
        runs, which execs it), HOME throwaway, HC_SESSION the live name, no runtime folder of its own. child=False:
        started in the background of a shell that then ends, so it is no child of this test's process."""
        import tempfile
        d = tempfile.mkdtemp(dir=os.environ["TMPDIR"])
        self.addCleanup(shutil.rmtree, d, True)
        core = self.core_script(d)
        env = {"PATH": os.environ["PATH"], "HOME": home or os.environ["HOME"], "HC_SESSION": session}
        if runtime:
            env["XDG_RUNTIME_DIR"] = runtime
        if not child:
            r = subprocess.run(["sh", "-c", f'"{core}" >/dev/null 2>&1 </dev/null & echo $!'], env=env, capture_output=True, text=True)
            p = self.Orphan(int(r.stdout.strip()))
        else:
            p = subprocess.Popen(["sh", "-c", f'exec "{core}"'], env=env)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        for _ in range(100):   # until it is the process the guard looks for
            try:
                with open(f"/proc/{p.pid}/comm") as f:
                    if f.read().strip() == "herdr-core":
                        break
            except OSError:
                pass
            time.sleep(0.02)
        return p

    def test_the_live_sessions_are_one_list(self):
        sys_path = os.path.join(ROOT, "mods", "tasks", "bin")
        import sys
        sys.path.insert(0, sys_path)
        from shepherdr_task import layout
        import throwaway
        live = set(layout.STABLE_SESSIONS) | {c["session"] for c in layout.CHANNELS.values()}
        self.assertIn("shepherdr-insiders", live)
        self.assertEqual(set(home_guard.LIVE_SESSIONS), live)
        self.assertIs(home_guard.LIVE_SESSIONS, throwaway.LIVE_SESSIONS)
        self.assertEqual(set(throwaway.LIVE_SESSIONS), live)

    def test_the_run_has_a_runtime_folder_of_its_own(self):
        run = os.environ.get("XDG_RUNTIME_DIR")
        self.assertTrue(run and os.path.isdir(run), run)
        self.assertNotEqual(os.path.realpath(run), os.path.realpath(home_guard.REAL_RUNTIME))
        self.assertFalse(home_guard.in_real_runtime(run))
        self.assertTrue(home_guard.in_real_runtime(home_guard.REAL_RUNTIME))
        # a socket of the longest herdr-core name fits in it
        self.assertLessEqual(len(os.fsencode(run)) + 1 + 52, 103)

    def harmless_hc(self):
        """A script named hc that does nothing, in the run's own folder, standing where the real hc would: if the guard
        failed to refuse the call, this test would run nothing (never a real hc, which would start a core)."""
        d = os.path.join(os.environ["TMPDIR"], "harmless")
        os.makedirs(d, exist_ok=True)
        self.addCleanup(shutil.rmtree, d, True)
        for name in ("hc", "herdr-core"):
            with open(os.path.join(d, name), "w") as f:
                f.write("#!/bin/sh\nexit 0\n")
            os.chmod(os.path.join(d, name), 0o755)
        return d

    def socket_core(self, runtime, session, obeys=True):
        """A process listening on <runtime>/herdr-core/<session>.sock as a core does. It ends when the fake hc on PATH
        is told `server stop` with that runtime folder and session (obeys), else the stop does nothing."""
        import sys
        script = os.path.join(self.bin, "listen.py")
        if not os.path.exists(script):
            with open(script, "w") as f:
                f.write("import os, socket, sys, time\np = sys.argv[1]\nos.makedirs(os.path.dirname(p), exist_ok=True)\n"
                        "s = socket.socket(socket.AF_UNIX)\ns.bind(p)\ns.listen(5)\n"
                        "open(p[:-5] + '.pid', 'w').write(str(os.getpid()))\nwhile True:\n    c = s.accept()[0]\n"
                        "    if c.recv(16) == b'stop' and os.path.exists(p[:-5] + '.obey'):\n        os._exit(0)\n    c.close()\n")
        path = os.path.join(runtime, "herdr-core", f"{session}.sock")
        for leftover in (path, path[:-5] + ".pid", path[:-5] + ".obey"):   # an earlier stand-in's
            if os.path.exists(leftover):
                os.unlink(leftover)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        p = subprocess.Popen([sys.executable, "-I", script, path])
        self.addCleanup(lambda: (p.kill(), p.wait()))
        for _ in range(200):
            if os.path.exists(path[:-5] + ".pid"):
                break
            time.sleep(0.02)
        else:
            self.fail("the stand-in core did not start")
        self.obeys[path] = obeys
        return p, path

    def fake_hc(self):
        """A script named hc first on PATH, as the real one picks its socket (HC_SOCKET, else the pin in the config of
        $XDG_CONFIG_HOME or $HOME/.config, else <XDG_RUNTIME_DIR>/herdr-core/<HC_SESSION>.sock): it logs `session
        runtime args config= home=`, and tells the core on that socket to stop (a stand-in core that obeys ends)."""
        import sys
        import tempfile
        self.bin = tempfile.mkdtemp(dir=os.environ["TMPDIR"])
        self.addCleanup(shutil.rmtree, self.bin, True)
        self.log = os.path.join(self.bin, "log")
        self.obeys = {}
        with open(os.path.join(self.bin, "send.py"), "w") as f:
            f.write("import socket, sys\ns = socket.socket(socket.AF_UNIX)\ns.connect(sys.argv[1])\ns.sendall(b'stop')\ns.close()\n")
        with open(os.path.join(self.bin, "hc"), "w") as f:
            f.write(f'#!/bin/sh\necho "$HC_SESSION $XDG_RUNTIME_DIR $* config=${{XDG_CONFIG_HOME-unset}} home=$HOME" >> {self.log}\n'
                    f'[ -e "{self.bin}/refuse" ] && {{ cat "{self.bin}/refuse" >&2; exit 77; }}\n'
                    'sock=$HC_SOCKET\n'
                    '[ -z "$sock" ] && sock=$(sed -n \'s/^socket *= *"\\(.*\\)".*/\\1/p\' "${XDG_CONFIG_HOME:-$HOME/.config}/herdr-core/config.toml" 2>/dev/null)\n'
                    '[ -z "$sock" ] && sock="$XDG_RUNTIME_DIR/herdr-core/$HC_SESSION.sock"\n'
                    f'{sys.executable} -I "{self.bin}/send.py" "$sock"\n'
                    "exit 0\n")
        os.chmod(os.path.join(self.bin, "hc"), 0o755)
        patch = mock.patch.dict(os.environ, {"PATH": f"{self.bin}:{os.environ['PATH']}"})
        patch.start()
        self.addCleanup(patch.stop)

    def an_obedient(self, runtime, session):
        p, path = self.socket_core(runtime, session)
        open(path[:-5] + ".obey", "w").close()
        return p, path

    def end_a_run_with_a_core_left(self, nested, obeys=True, refuse=None, link=False, silent=False, pin=False,
                                   swap=None, vanish=False):
        """end_run on a run whose runtime folder is inside its own folder (the fallback) or beside it, with a core a
        test left in it and another elsewhere. pin: a herdr-core config in the run's HOME names the other core's socket
        for every session; swap: "before" or "after" the socket was checked, its path becomes a link to the other core's
        socket; vanish: the core and its socket are gone once the stop has run.
        -> what was seen at the stop, what end_run said, whether it exited."""
        import tempfile
        self.fake_hc()
        base = home_guard.SHARED_TMP or "/tmp"
        run = tempfile.mkdtemp(prefix="rn", dir=base)
        shared = tempfile.mkdtemp(dir=os.environ["TMPDIR"])
        for d in (run, shared):
            self.addCleanup(shutil.rmtree, d, True)
        mine = os.path.join(run, "rt") if nested else home_guard.short_runtime(run)
        if nested:
            os.mkdir(mine)
        self.addCleanup(shutil.rmtree, mine, True)
        left, path = (self.an_obedient if obeys else self.socket_core)(mine, "th123x1")
        elsewhere, there = self.an_obedient(os.environ["XDG_RUNTIME_DIR"], "th123x2")   # beside the run's folder: not its core
        if refuse:
            with open(os.path.join(self.bin, "refuse"), "w") as f:
                f.write(refuse)
        if pin:
            cfg = os.path.join(os.environ["HOME"], ".config", "herdr-core")
            os.makedirs(cfg, exist_ok=True)
            self.addCleanup(shutil.rmtree, os.path.join(os.environ["HOME"], ".config"), True)
            with open(os.path.join(cfg, "config.toml"), "w") as f:
                f.write(f'socket = "{there}"\n')
        if link:   # a socket of the run's folder that is a link to the other folder's core
            os.symlink(there, os.path.join(mine, "herdr-core", "evil.sock"))
        order, exits = [], []
        real_stop = home_guard.stop_run_cores

        def stopping(runtime):   # what exists when the cores are stopped: both folders, still
            order.append((os.path.exists(run), os.path.exists(mine)))
            return real_stop(runtime)

        class Silent:   # a socket that can't be probed: it times out
            def __init__(self, *a, **k):
                pass

            def settimeout(self, t):
                pass

            def connect(self, path):
                raise socket.timeout("timed out")

            def close(self):
                pass
        def swapped():   # the path of the checked socket is now a link to the other folder's core
            os.unlink(path)
            os.symlink(there, path)
        real_checked, real_run = home_guard.run_sockets, subprocess.run

        def checked(rt):   # the check of the run's sockets: the swap comes right after the first one
            answer = real_checked(rt)
            if swap == "before" and not os.path.islink(path):
                swapped()
            return answer

        def the_stop(*a, **k):   # the stop: the core's path is swapped just before it connects, or the core is gone after it
            if swap == "after":
                swapped()
            out = real_run(*a, **k)
            if vanish:
                left.kill()
                left.wait()
                os.unlink(path)
            return out
        with mock.patch.object(home_guard, "stop_run_cores", stopping), mock.patch.object(home_guard, "STOP_WAIT", 0.5), \
                mock.patch.object(home_guard, "run_sockets", checked), mock.patch.object(home_guard.subprocess, "run", the_stop), \
                mock.patch.dict(os.environ, {"HC_SOCKET": "/nonexistent/hc.sock"}), \
                mock.patch.object(home_guard.socket, "socket", Silent if silent else home_guard.socket.socket), \
                contextlib.redirect_stderr(io.StringIO()) as said:
            home_guard.end_run(run, shared, set(), os.getpid(), exit=exits.append, runtime=mine)
        self.assertEqual(order, [(True, True)])
        self.assertFalse(os.path.exists(run))
        self.assertFalse(os.path.exists(mine))
        self.assertIsNone(elsewhere.poll())      # the other folder's core was never asked
        self.logged = open(self.log).read().splitlines() if os.path.exists(self.log) else []
        return left, path, said.getvalue(), exits

    def test_a_core_left_in_the_runs_runtime_folder_is_stopped_through_its_socket_before_the_folders_go(self):
        for nested in (True, False):
            with self.subTest(nested=nested):
                left, path, said, exits = self.end_a_run_with_a_core_left(nested)
                # asked once, through that folder and session, and HC_SOCKET (set in this process) did not reach it
                rt = os.path.dirname(os.path.dirname(path))
                self.assertEqual(len(self.logged), 1)
                self.assertRegex(self.logged[0], rf"^th123x1 {re.escape(rt)} server stop config=\S+ home=\S+$")
                self.assertIsNotNone(left.wait(timeout=10))
                self.assertIn("stopped at the run's end", said)
                self.assertEqual(exits, [])

    def test_a_socket_that_does_not_answer_the_stop_is_reported_and_fails_the_run_but_nothing_is_killed(self):
        for nested in (True, False):
            with self.subTest(nested=nested):
                left, path, said, exits = self.end_a_run_with_a_core_left(nested, obeys=False)
                self.assertIn(f"still there after its stop: {path}", said)
                self.assertEqual(exits, [1])
                self.assertIsNone(left.poll())   # no signal by pid: it runs on

    def test_a_link_in_the_runs_socket_folder_is_not_followed_but_reported(self):
        for nested in (True, False):
            with self.subTest(nested=nested):
                left, path, said, exits = self.end_a_run_with_a_core_left(nested, link=True)
                self.assertEqual(len(self.logged), 1)               # th123x1 only: never evil, never the other folder's core
                self.assertIn("evil.sock (a link or an unreadable folder, not followed)", said)
                self.assertEqual(exits, [1])

    def test_a_socket_that_cannot_be_probed_is_a_leftover_never_skipped(self):
        for nested in (True, False):
            with self.subTest(nested=nested):
                left, path, said, exits = self.end_a_run_with_a_core_left(nested, silent=True)
                self.assertIn(f"still there after its stop: {path}", said)
                self.assertEqual(exits, [1])

    def test_only_a_socket_plainly_gone_is_gone(self):
        for error, gone in ((FileNotFoundError, True), (ConnectionRefusedError, True), (socket.timeout, False),
                            (PermissionError, False), (OSError, False)):
            class Fake:
                def __init__(self, *a, **k):
                    pass

                def settimeout(self, t):
                    pass

                def connect(self, path):
                    raise error("x")

                def close(self):
                    pass
            with self.subTest(error=error.__name__), mock.patch.object(home_guard.socket, "socket", Fake):
                self.assertEqual(home_guard.present("/any"), not gone)

    def test_a_stop_the_guard_refuses_is_a_leftover_with_the_guards_words(self):
        for nested in (True, False):
            with self.subTest(nested=nested):
                left, path, said, exits = self.end_a_run_with_a_core_left(
                    nested, refuse="shepherdr-task: server stop on the protected session is refused")
                self.assertIn(f"{path} (shepherdr-task: server stop on the protected session is refused)", said)
                self.assertEqual(exits, [1])
                self.assertIsNone(left.poll())

    def test_the_stop_reaches_the_socket_it_checked_whatever_a_config_pins(self):
        # the real HOME's herdr-core config pins every session to the other core's socket: the stop runs in folders
        # of the run's own, where no config of the person's is read, and is given the checked socket itself
        for nested in (True, False):
            with self.subTest(nested=nested):
                left, path, said, exits = self.end_a_run_with_a_core_left(nested, pin=True)
                rt = os.path.dirname(os.path.dirname(path))
                self.assertEqual(len(self.logged), 1)
                config, home = re.search(r"config=(\S+) home=(\S+)$", self.logged[0]).groups()
                self.assertTrue(home.startswith(rt + os.sep) and config.startswith(rt + os.sep), self.logged[0])
                self.assertIsNotNone(left.wait(timeout=10))   # the checked core stopped; the other (asserted in the helper) did not
                self.assertEqual(exits, [])

    def test_a_link_swapped_in_after_the_check_is_not_followed(self):
        for nested in (True, False):
            for swap in ("before", "after"):
                with self.subTest(nested=nested, swap=swap):
                    left, path, said, exits = self.end_a_run_with_a_core_left(nested, swap=swap)
                    # the other core is asserted untouched in the helper; the link is reported, the run fails
                    self.assertRegex(said, re.escape(path) + r" \([^)]*not followed\)")
                    self.assertEqual(exits, [1])
                    if swap == "after":   # the stop holds the socket it checked: that core ends
                        self.assertIsNotNone(left.wait(timeout=10))
                    else:                 # the link is no socket: no stop is run at all
                        self.assertEqual(self.logged, [])
                        self.assertIsNone(left.poll())

    def test_a_refusal_stays_in_the_report_when_the_socket_is_gone_by_the_final_poll(self):
        for nested in (True, False):
            with self.subTest(nested=nested):
                refusal = "shepherdr-task: server stop on the protected session is refused"
                left, path, said, exits = self.end_a_run_with_a_core_left(nested, refuse=refusal, vanish=True)
                self.assertIn(f"{path} ({refusal})", said)
                self.assertEqual(exits, [])   # nothing is left running: the report is the only trace

    def test_nothing_in_the_guard_ends_a_process_by_its_pid(self):
        with open(os.path.join(ROOT, "test", "home_guard.py")) as f:
            code = f.read()
        self.assertNotRegex(code, r"SIGTERM|SIGKILL|os\.killpg|os\.kill\([^)]*,\s*(?!0\))[^)\s]")

    def test_the_real_runtime_folder_is_never_asked_to_stop(self):
        self.fake_hc()
        self.assertEqual(home_guard.stop_run_cores(home_guard.REAL_RUNTIME), ([], [], {}))
        self.assertFalse(os.path.exists(self.log))

    def test_a_killed_runs_runtime_folder_goes_with_the_next_run_but_a_live_ones_stays(self):
        import tempfile
        d = tempfile.mkdtemp(dir=os.environ["TMPDIR"])
        self.addCleanup(shutil.rmtree, d, True)
        done = subprocess.Popen(["true"])
        done.wait()
        dead, live, other = (os.path.join(d, n) for n in (f"rt{done.pid}-abcdefgh", f"rt{os.getpid()}-abcdefgh", "rt-notarun"))
        for p in (dead, live, other):
            os.mkdir(p)
            os.utime(p, (0, 0))
        self.assertEqual(home_guard.clean_stale_runs(d, os.getpid() + 1), [os.path.basename(dead)])
        self.assertEqual(sorted(os.listdir(d)), sorted([os.path.basename(live), os.path.basename(other)]))

    def test_a_core_started_in_the_real_runtime_folder_under_a_live_name_fails_at_once(self):
        d = self.harmless_hc()
        base = {"HOME": os.environ["HOME"], "PATH": os.environ["PATH"]}
        # a script in the run's folder counts as a fake; here it stands for the real one
        with mock.patch.object(home_guard, "_program_is_a_fake", return_value=False):
            for session in ("shepherdr", "shepherdr-insiders", "default"):
                for env in (dict(base, HC_SESSION=session),                                              # no runtime folder: the real one
                            dict(base, HC_SESSION=session, XDG_RUNTIME_DIR=home_guard.REAL_RUNTIME)):    # named, and the same
                    with self.subTest(session=session, env=sorted(env)):
                        with self.assertRaises(home_guard.RealCore):
                            subprocess.Popen([os.path.join(d, "hc"), "server", "start"], env=env)
            with self.assertRaises(home_guard.RealCore):
                subprocess.Popen([os.path.join(d, "herdr-core"), "serve"], env=dict(base, HC_SESSION="shepherdr-insiders"))
            with self.assertRaises(home_guard.RealCore):   # no HC_SESSION: hc's default session, the Herdr app's
                subprocess.Popen([os.path.join(d, "hc"), "ls"], env=base)

    def test_a_core_in_a_runtime_folder_of_its_own_or_under_a_throwaway_name_is_fine(self):
        base = {"HOME": os.environ["HOME"], "PATH": os.environ["PATH"]}
        which = os.path.join(self.harmless_hc(), "hc")
        for env in (dict(base, HC_SESSION="shepherdr-insiders", XDG_RUNTIME_DIR=os.environ["XDG_RUNTIME_DIR"]),
                    dict(base, HC_SESSION="th123x1"), dict(base, HC_SESSION="th123x1", XDG_RUNTIME_DIR=home_guard.REAL_RUNTIME)):
            with self.subTest(env=env):
                # hc itself would start a core: the guard looks at the call, so this is only checked, never run
                home_guard._core_call((which, [which, "server", "start"], None, env))
        # a fake (a script in the run's own folder) starts no core, even for a live name and the real runtime folder
        subprocess.run([which, "server", "start"], env=dict(base, HC_SESSION="shepherdr-insiders"), check=True)

    def test_the_leaked_core_is_found_and_named(self):
        if not os.path.isdir("/proc"):
            self.skipTest("needs /proc")
        before = home_guard.pids()
        p = self.fake_core("shepherdr-insiders")
        found = home_guard.leaked_cores(before)
        self.assertEqual([(c["pid"], c["session"], c["home"]) for c in found],
                         [(p.pid, "shepherdr-insiders", os.environ["HOME"])])

    def test_cores_that_are_not_a_leak_are_left_alone(self):
        if not os.path.isdir("/proc"):
            self.skipTest("needs /proc")
        before = home_guard.pids()
        own = self.fake_core("shepherdr-insiders", runtime=os.environ["XDG_RUNTIME_DIR"])      # the run's own folder
        throwaway = self.fake_core("th123x1")                                                  # a throwaway name
        live = self.fake_core("shepherdr-insiders", home="/gone/live-home")                    # the live one, restarted
        # another test run's leak, beside this one: its HOME is in its own folder, and it is no child of this run
        other = self.fake_core("shepherdr-insiders", home="/gone/other-runs-home", child=False)
        with mock.patch.object(home_guard, "REAL", "/gone/live-home"):
            self.assertEqual(home_guard.leaked_cores(before), [])
        for p in (own, throwaway, live, other):
            self.assertIsNone(p.poll())

    def test_a_test_that_leaks_a_core_fails_and_the_core_is_named(self):
        if not os.path.isdir("/proc"):
            self.skipTest("needs /proc")
        import sys
        import tempfile
        d = tempfile.mkdtemp(dir=os.environ["TMPDIR"])
        self.addCleanup(shutil.rmtree, d, True)
        core = self.core_script(d)
        pidfile = os.path.join(d, "pid")
        with open(os.path.join(d, "test_leaky.py"), "w") as f:
            f.write(f"import home_guard\nimport os, subprocess, unittest\n\n\nclass Leaky(unittest.TestCase):\n"
                    f"    def test_leaks(self):\n"
                    f"        p = subprocess.Popen(['sh', '-c', 'echo $$ > {pidfile}; exec {core}'],\n"
                    f"                             env={{'PATH': os.environ['PATH'], 'HOME': os.environ['HOME'], "
                    f"'HC_SESSION': 'shepherdr-insiders'}},\n"
                    f"                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
                    f"        import time; time.sleep(0.5)\n\n    def test_clean(self):\n        pass\n\n\n"
                    f"if __name__ == '__main__':\n    unittest.main()\n")
        r = subprocess.run([sys.executable, "-I", "-c",
                            f"import sys; sys.path[:0] = [{os.path.join(ROOT, 'test')!r}, {d!r}]; import unittest; "
                            f"unittest.main(module='test_leaky', argv=['x', '-v'])"],
                           env=dict(os.environ), capture_output=True, text=True, timeout=120)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stderr, r"test_leaks .*ERROR")
        self.assertRegex(r.stderr, r"test_clean .*ok")        # only the case that leaked fails
        self.assertIn("live session shepherdr-insiders", r.stderr)
        with open(pidfile) as f:
            pid = int(f.read())
        os.kill(pid, 9)    # the test's own clean-up: the guard names the core, it never ends it by pid
        self.assertIn(f"pid {pid}", r.stderr)


class OneWaitEverywhere(unittest.TestCase):
    """dmalis/shepherdr#584: every live line a worker or the Assistant reads names the one wait on a reviewer or helper
    the briefs name (#562: `shepherdr-task wait-for <it> --timeout 90`, again on each exit 3), never the 600 s one Claude
    Code moved to the background. Its words come from one place, wait_words.py; templates.py keeps older words only as
    the text its migrations look for in people's templates.

    The rule takes no reading of sentences: every hc wait command in the templates and in the strings shepherdr-task builds
    stands inside one of the exact instructions in ALLOWED below, each found once and with its reason, and none of them
    is a wait on a reviewer or helper (that wait is wait-for, whatever --timeout an hc wait carries); every wait length
    written there is WAIT_S."""

    HERE = J("mods", "tasks", "bin", "shepherdr_task")
    # an hc wait command (the guard's `$me` is hc): up to its closing backtick or quote, a bracket or the line's end
    HC_WAIT = re.compile(r"(?:\bhc|\$me) wait\b[^`'\"\n)]*")
    # a wait length: a wait-for or hc wait command's --timeout
    LENGTH = re.compile(r"(?:wait-for|\bhc wait|\$me wait)\b[^`'\"\n)]*?--timeout[ =](\d+)")
    # Every hc wait there is, pinned to the exact instruction it stands in (a module's f-string values as {}):
    # (where, that instruction) -> why it is no wait on a reviewer or helper. An hc wait outside them fails, as does
    # an instruction found twice or not at all.
    WHY_NOT_HC_WAIT = "`hc wait` alone can end at its startup or on a message to you"
    ALLOWED = {
        ("templates/assistant.md", "Between messages, `hc wait --children any` waits for the person or your workers."):
            "the Assistant waiting for the person or its workers",
        ("templates/assistant.md",
         "Workers it started are listed with their addresses: watch them with `hc wait <t>`."):
            "the Assistant watching the workers it started",
        ("templates/worker.md", WHY_NOT_HC_WAIT): "the worker's wait sentence: why wait-for is the wait",
        ("templates.WORKER_MD", WHY_NOT_HC_WAIT): "the built-in words of templates/worker.md: the same sentence",
        ("shepherdr_task/wait_words.py", WHY_NOT_HC_WAIT): "worker_rule(), that same sentence",
        ("shepherdr_task/catch_up.py", "Wait on your reviewer with {}, not a bare `hc wait`: that can end while it is still"
                                   " starting"): "the brief's review line: why wait-for is the wait",
        ("shepherdr_task/settings.py", "wait for it with {} (hc wait alone can end at its startup, turn 0, or on a "
                                   "message to you)"): "the Settings block's Reviewer line: why wait-for is the wait",
        ("shepherdr_task/cli.py", "until it really stops (hc wait, again through its startup)"):
            "wait-for's --help: how it differs from hc wait",
        ("shepherdr_task/helper_wait.py", "hc wait {} failed: is it a terminal of yours? (hc ls shows them)"):
            "wait-for's own error when its hc wait fails",
    }

    @classmethod
    def setUpClass(cls):
        import sys
        sys.path.insert(0, J("mods", "tasks", "bin"))
        from shepherdr_task import wait_words
        cls.ww = wait_words

    @staticmethod
    def read(path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    @staticmethod
    def strings(src):
        """Each string a module can emit: its string constants and f-strings (a value as {}), docstrings left out."""
        import ast
        tree = ast.parse(src)
        docs, parts = set(), set()
        for n in ast.walk(tree):
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
                first = n.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                    docs.add(id(first.value))
            if isinstance(n, ast.JoinedStr):
                parts.update(id(v) for v in n.values)
        for n in ast.walk(tree):
            if isinstance(n, ast.JoinedStr):
                yield "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in n.values)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs | parts:
                yield n.value

    def texts(self):
        """(where, text): the shipped templates, the strings of every shepherdr-task module but templates.py (its older
        words are migration text), and the words templates.py builds."""
        import glob
        from shepherdr_task import templates
        for p in sorted(glob.glob(J("templates", "*.md"))):
            yield f"templates/{os.path.basename(p)}", self.read(p)
        for p in sorted(glob.glob(os.path.join(self.HERE, "*.py"))):
            if os.path.basename(p) != "templates.py":
                for s in self.strings(self.read(p)):
                    yield f"shepherdr_task/{os.path.basename(p)}", s
        yield "templates.WORKER_MD", templates.WORKER_MD
        yield "templates.REVIEWER_MD", templates.REVIEWER_MD

    def unallowed(self, texts):
        """The hc waits in texts outside every ALLOWED instruction of their place, and the ALLOWED instructions not
        found exactly once: both empty when the rule holds."""
        import collections
        extra, found = [], collections.Counter()
        for where, text in texts:
            spans = []
            for key in self.ALLOWED:
                if key[0] == where:
                    for o in re.finditer(re.escape(key[1]), text):
                        spans.append((o.start(), o.end()))
                        found[key] += 1
            for m in self.HC_WAIT.finditer(text):
                cmd = m.group(0).rstrip()
                if not any(s <= m.start() and m.start() + len(cmd) <= e for s, e in spans):
                    extra.append(f"{where}: {cmd}")
        return sorted(extra), sorted(f"{k[0]}: {k[1]} ({found[k]}×)" for k in self.ALLOWED if found[k] != 1)

    def test_every_hc_wait_is_allowed(self):
        extra, gone = self.unallowed(self.texts())
        self.assertEqual(extra, [])
        self.assertEqual(gone, [])

    def test_every_wait_length_is_wait_s(self):
        bad = [f"{where}: --timeout {n}" for where, text in self.texts() for n in self.LENGTH.findall(text)
               if n != str(self.ww.WAIT_S)]
        self.assertEqual(bad, [])
        # one constant: shepherdr-task's own code says the wait only through wait_words, never a number of its own
        own = [where for where, text in self.texts()
               if where.startswith("shepherdr_task/") and where != "shepherdr_task/wait_words.py" and self.LENGTH.search(text)]
        self.assertEqual(own, [])
        # and nothing shipped says the 600 s wait (templates.py: its migrations' text)
        old = []
        for p in text_files():
            if p != os.path.join(self.HERE, "templates.py"):
                try:
                    if "--timeout 600" in self.read(p):
                        old.append(os.path.relpath(p, ROOT))
                except (UnicodeDecodeError, OSError):
                    pass
        self.assertEqual(old, [])

    def test_the_rule_sees_a_wrong_wait(self):
        # a wait on a reviewer added to a template or to shepherdr-task's words fails, whatever its timeout, and so does an
        # allowed command in another instruction (review rounds 2 and 3: the last two, in the Assistant's template)
        texts = list(self.texts())
        self.assertEqual(self.unallowed(texts), ([], []))
        for line in ("Wait for your reviewer with `hc wait t5` on the machine where it started.",
                     "Wait for your reviewer:\n```sh\nhc wait t5\n```", "Then `hc wait --timeout 600 sd-1-review`.",
                     "Wait with 'hc wait t5' also on remote machines.", "Wait (`$me wait $sub`).",
                     "Wait for your reviewer with hc wait --timeout 90 t5.",
                     "Wait for your reviewer with `hc wait <t>`."):
            for where in ("templates/assistant.md", "shepherdr_task/catch_up.py"):   # ALLOWED has an hc wait in both
                with self.subTest(line, where=where):
                    want = [f"{where}: {self.HC_WAIT.search(line).group(0).rstrip()}"]
                    self.assertEqual(self.unallowed(texts + [(where, line)]), (want, []))
        # an allowed instruction said twice fails too
        twice = [(w, t + "\n" + t if w == "templates/assistant.md" else t) for w, t in texts]
        self.assertEqual(len(self.unallowed(twice)[1]), 2)
        self.assertEqual(self.LENGTH.findall("`shepherdr-task wait-for t5 --timeout 600`"), ["600"])

    def test_every_live_wait_is_the_one_wait(self):
        from shepherdr_task import agent_menu, catch_up, guard, reviewer_start, templates
        ww = self.ww
        self.assertEqual(ww.wait_for("x-review"), f"shepherdr-task wait-for x-review --timeout {ww.WAIT_S}")
        menu = {"cli": "Codex", "what": "its rate-limit menu"}
        k = {"name": "sd-1-review", "address": "t1", "labels": {"shepherdr.agent": "codex"}}
        live = {
            "the shipped worker template": self.read(J("templates", "worker.md")),
            "the built-in worker words": templates.WORKER_MD,
            "the guard's refusals": guard.SCRIPT,
            "the brief's catch-up": catch_up.review_words("shepherdr-task", "main", 1, True),
            "the menu note": agent_menu.note("sd-1-review", menu, findings=False),
            "the start-screen notices": " ".join([reviewer_start.message(k, "startup", "Trust?"),
                                                  reviewer_start.message(k, "screen", ""), reviewer_start.moved_on("sd-1-review")]),
        }
        for what, text in live.items():
            self.assertNotIn("--timeout 600", text, what)
            self.assertEqual([n for n in self.LENGTH.findall(text) if n != str(ww.WAIT_S)], [], what)
        # the notices and refusals say how and when to wait again, as the briefs do
        for what in ("the brief's catch-up", "the menu note", "the start-screen notices", "the guard's refusals"):
            self.assertIn(f"--timeout {ww.WAIT_S}` in the foreground, {ww.AGAIN}", live[what].replace("\\`", "`"), what)
        self.assertEqual(guard.SCRIPT.count(f"in the foreground, {ww.AGAIN}"), 2)   # both refusals
        self.assertNotIn("@WAIT", guard.SCRIPT)   # every placeholder filled
        # the shipped template says the wait as plain text, the installer copies it as it is: it is wait_words' own
        # sentence (a new WAIT_S fails here until templates/worker.md says it too), as the built-in words are
        for what in ("the shipped worker template", "the built-in worker words"):
            self.assertIn(ww.worker_rule(), live[what], what)
            self.assertNotIn(templates.ONE_OLD, live[what], what)
            self.assertEqual(self.LENGTH.findall(live[what]), [str(ww.WAIT_S)], what)

    def test_a_task_start_leaves_the_shipped_template(self):
        # what the installer copies stays byte for byte as it is when a worker starts: nothing rewrites it
        import shutil
        import tempfile
        from unittest import mock
        from shepherdr_task import templates
        with tempfile.TemporaryDirectory() as d, mock.patch.object(templates, "TEMPLATES", d):
            shutil.copy(J("templates", "worker.md"), os.path.join(d, "worker.md"))
            templates.instructions("worker")
            self.assertEqual(self.read(os.path.join(d, "worker.md")), self.read(J("templates", "worker.md")))


class TerminalAndScreenInMenus(unittest.TestCase):
    """Terminal and Screen are rows of the space's name menu and the task's ⋯ menu, never header buttons."""

    def src(self, name):
        with open(os.path.join(ROOT, 'web', 'plugins', name, 'client.tsx')) as f:
            return f.read()

    def test_no_header_buttons(self):
        for name in ('terminal', 'screens'):
            s = self.src(name)
            self.assertNotIn('reg.header.push', s, name)
            self.assertNotIn('reg.taskHeader.push', s, name)

    def test_rows_in_both_menus(self):
        t, sc = self.src('terminal'), self.src('screens')
        self.assertIn('spaceTermRow', t)
        self.assertIn('taskTermRow', t)
        self.assertEqual(sc.count('screenRow(getState().ui'), 2)

    def test_header_keeps_tasks_and_artifacts(self):
        for name in ('tasks', 'artifacts'):
            self.assertIn('reg.header.push', self.src(name), name)

    def test_no_voice_button_in_the_header(self):
        # the voice call's button is the message box's round button (SHEP-363)
        self.assertNotIn('reg.header.push', self.src('voice'))


class OneStartIntent(unittest.TestCase):
    """Layer 3d (docs/specs/layers/3d-start-intent.md): who added a task and its start intent have one writer,
    shepherdr_task/launch_gate.py (added, intend), and the Start gate's first entry (may_start) is asked by begin() and
    switch, the two first starts of a worker. A second writer, or a first start that skips the gate, fails here."""

    WRITE = re.compile(r"""\[["'](?:start_intent|added_by)["']\]\s*=(?!=)|\b(?:start_intent|added_by)=""")

    def test_one_writer(self):
        found = []
        folder = os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task")
        for name in sorted(os.listdir(folder)):
            if name.endswith(".py") and name != "launch_gate.py":
                with open(os.path.join(folder, name)) as f:
                    found += [f"{name}:{i}" for i, line in enumerate(f, 1) if self.WRITE.search(line)]
        self.assertEqual(found, [], "added_by and start_intent are written only by launch_gate.added / intend")

    def test_the_first_starts_ask_the_gate(self):
        with open(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task", "start_gate.py")) as f:
            src = f.read()
        for fn in ("def begin(", "def cmd_switch("):
            body = src[src.index(fn):]
            body = body.split("\ndef ")[0]
            self.assertIn("may_start(t)", body, f"{fn.split('(')[0][4:]} asks launch_gate.may_start before a first worker")


class OneLaunchGate(unittest.TestCase):
    """dmalis/shepherdr#754: shepherdr_task/launch_gate.py is the one place an agent starts without the person's own action
    in that moment, so a provider's plan-limit stop is read fresh, right before every such start, in one place.

    Every `hc run` in the shipped code (and the fork's own tools) is pinned here, by file and count, with why it is
    allowed: it goes through the gate, it starts no agent, or it is the person's own action. A new `hc run` anywhere,
    or one more in a pinned file, fails this test until it goes through launch_gate (launch_gate.start, task_start or
    assistant_start) and is pinned here with its reason."""

    GATED = "through launch_gate"
    # (file, count) -> why it may say `hc run`
    ALLOWED = {
        ("mods/tasks/bin/shepherdr_task/launch.py", 1): GATED + ".task_start: every worker start by launch()",
        ("mods/tasks/bin/shepherdr_task/revive.py", 1): GATED + ".assistant_start: an Assistant's reboot, news or peer "
                                                        "restart",
        ("mods/tasks/bin/shepherdr_task/carry_over.py", 1): GATED + ".start, its log read again before each start (the retry too): carry-over's move to "
                                                            "Shepherdr's session",
        ("mods/tasks/bin/shepherdr_task/review_records.py", 2): GATED + ".task_start: the reviewer's start; the other is "
                                                                "the command shown on its row (shown_command), never run",
        ("mods/tasks/bin/shepherdr_task/scheduler.py", 1): "the scheduler, Shepherdr's own loop: no agent",
        ("mods/tasks/bin/shepherdr_task/link.py", 1): "an action's job (shepherdr-task --detach): no agent",
        ("service/shells.ts", 1): "the person's own shell in a task's folder: no agent",
        ("service/actions.ts", 1): "the person's own message starting their space's Assistant",
        ("service/spaces.ts", 1): "the person's own New space starting its Assistant",
        ("service/restart.sh", 3): "the person's own Restart; rename's resumed restart is gated in it "
                                   "(SHEPHERDR_RESTART_GATE: shepherdr-task _log-stop right before any start)",
        ("tools/sync/watchdog.py", 1): "the install watchdog's alert: shepherdr-task alert, no agent",
        ("tools/trial", 1): "a throwaway trial's stand-in reviewer (sh -c echo) in its own session: no agent",
    }
    TOPS = ("mods", "bin", "hooks", "herdr", "service", "core", "tools")
    # an hc run argv in Python or TypeScript: "hc", "run" / ["run", "--bg" / ("run", "--bg"; in shell: hc run at a word
    CODE = re.compile(r"""["']hc["']\s*,\s*["']run["']|[\[(]\s*["']run["']\s*,\s*["']--bg["']""")
    SHELL = re.compile(r"(?:^|[\s$(`;|&])hc run\b")

    def found(self):
        got = {}
        for top in self.TOPS:
            for d, dirs, files in os.walk(J(top)):
                dirs[:] = [x for x in dirs if x not in ("__pycache__", "node_modules", "tests")]
                for f in files:
                    path = os.path.join(d, f)
                    rel = os.path.relpath(path, ROOT)
                    if re.search(r"\.test\.[tj]s$|\.(md|json|svg|png|pyc|woff2|ico)$", f):
                        continue
                    try:
                        with open(path, encoding="utf-8") as fh:
                            src = fh.read()
                    except (UnicodeDecodeError, OSError):
                        continue
                    shell = f.endswith(".sh") or src.startswith(("#!/bin/sh", "#!/bin/bash", "#!/usr/bin/env bash"))
                    n = 0
                    for line in src.split("\n"):
                        if line.lstrip().startswith(("#", "//", "*")):
                            continue  # a comment says it, nothing runs it
                        n += len((self.SHELL if shell else self.CODE).findall(line))
                    if n:
                        got[rel] = n
        return got

    def test_every_hc_run_is_gated_or_no_agent(self):
        got = self.found()
        pinned = {f: n for f, n in self.ALLOWED}
        self.assertEqual({f: n for f, n in got.items() if pinned.get(f) != n}, {},
                         "an hc run that isn't pinned in OneLaunchGate.ALLOWED: route an agent's start through "
                         "launch_gate, or pin it there with why it needs no gate")
        self.assertEqual({f: n for f, n in pinned.items() if f not in got}, {}, "a pinned hc run is gone: unpin it")

    def test_gated_files_start_through_the_gate(self):
        for (f, _), why in self.ALLOWED.items():
            if not why.startswith(self.GATED):
                continue
            with open(J(f), encoding="utf-8") as fh:
                src = fh.read()
            self.assertIn("launch_gate", src, f)
            # no direct start of the argv it builds: run(hc_argv ...), hc_in(<session>, "run" | *start ...) or
            # run(["hc", *base ...)
            self.assertIsNone(re.search(r"\brun\(\s*hc_argv\b|hc_in\(\s*\w+\s*,\s*(?:\"run\"|\*start\b)|"
                                        r"\brun\(\s*\[\s*\"hc\"\s*,\s*\*base", src), f)

    def test_the_gate_reads_the_stop_and_starts_only_hc_run(self):
        with open(J("mods", "tasks", "bin", "shepherdr_task", "launch_gate.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('argv[:1] != ["run"]', src)
        self.assertIn("provider_cut", src)

    def test_the_starts_outside_python_read_the_stop_right_before_they_start(self):
        """Carry-over's starts (its retry too) each carry a fresh refusal, and restart.sh's gated restart reads the stop
        before any of its starts, which rename asks for."""
        with open(J("mods", "tasks", "bin", "shepherdr_task", "carry_over.py"), encoding="utf-8") as fh:
            src = fh.read()
        starts = re.findall(r"launch_gate\.start\(([^\n]*)", src)
        self.assertGreaterEqual(len(starts), 2)
        self.assertTrue(all("refusal=" in s for s in starts), starts)
        with open(J("service", "restart.sh"), encoding="utf-8") as fh:
            sh = fh.read()
        gate = sh.index("_log-stop")
        first_run = min(m.start() for m in self.SHELL.finditer(sh) if not sh[:m.start()].rsplit("\n", 1)[-1].lstrip().startswith("#"))
        self.assertLess(gate, first_run, "restart.sh's gate must come before every hc run it makes")
        with open(J("mods", "tasks", "bin", "shepherdr_task", "rename.py"), encoding="utf-8") as fh:
            self.assertIn('_RESTART_GATE": "1"', fh.read())


OUT_OF_RULE = ("Need",)  # the closed sets ClosedSets' raw-compare rule leaves out: see its values()


class ClosedSets(unittest.TestCase):
    """docs/specs/communication.md, "Closed sets": code that speaks the contract compares a closed set's value through
    its generated enum (shepherdr_task.protocol_gen, web/shared/protocol-gen.ts), never as a raw string: a new value goes
    into protocol/'s schema and bin/protocol-gen, never typed in place. Compares are found by syntax (Python's ast; the
    TypeScript parser through test/closed-sets-scan.ts), so parentheses, spacing and comments change nothing. Strict
    for every file that imports a generated module, tests aside (their expected values are written by hand). Everywhere
    else a ratchet: code still on today's words compares the same values raw (task states like done or ready), and each
    such compare is grandfathered by its enclosing scope and its own text (a case with its selector) in RAW ({file:
    {"scope: compare": count}}), so removing one never makes room for another, and a compare moved to another function
    or switch counts as new. A change that removes some writes the file again in the same pull request:
    `cd test && SHEPHERDR_RAW_COMPARES_WRITE=1 python3 -m unittest test_repo.ClosedSets` (refused while any is new)."""

    GENERATED = ("mods/tasks/bin/shepherdr_task/protocol_gen.py", "web/shared/protocol-gen.ts")
    RAW = J("test", "closed-sets-raw.json")
    SCAN = J("test", "closed-sets-scan.ts")

    @classmethod
    def code_files(cls):
        """Shipped Python, TypeScript and JavaScript, the generated modules and tests aside: {repo path: its text}."""
        out = {}
        for top in SHIPPED:
            for d, dirs, files in os.walk(J(top)):
                dirs[:] = [x for x in dirs if x not in ("__pycache__", "node_modules")]
                for f in files:
                    rel = os.path.relpath(os.path.join(d, f), ROOT)
                    if not f.endswith((".py", ".ts", ".tsx", ".js", ".mjs", ".jsx")) or rel in cls.GENERATED \
                            or re.search(r"\.test\.[jt]sx?$", f):
                        continue
                    with open(J(rel), encoding="utf-8") as fh:
                        out[rel] = fh.read()
        return dict(sorted(out.items()))

    @staticmethod
    def values():
        """Every generated enum's values, but Need's: its words (yes, decision) are everyday words, so a raw compare of
        them is almost never a need. Code that reads a typed need uses the enum; layer 10's Needs module may scope this
        rule to its own files (docs/specs/layers/2-the-contract.md)."""
        import sys
        from enum import Enum
        sys.path.insert(0, J("mods", "tasks", "bin"))
        from shepherdr_task import protocol_gen
        return {m.value for o in vars(protocol_gen).values()
                if isinstance(o, type) and issubclass(o, Enum) and o is not Enum and o.__name__ not in OUT_OF_RULE
                for m in o}

    @staticmethod
    def py_compares(src):
        """[(value, "scope: the compare's text")] in Python source: ==, !=, is, in and not in with a string literal on
        either side, or in a literal list, tuple, set or dict's keys (also inside set(), frozenset(), tuple(), list()
        or dict()); a match case's literal, with its subject. The scope is the enclosing classes and functions."""
        import ast
        tree = ast.parse(src)
        parent = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
        text = lambda n: " ".join((ast.get_source_segment(src, n) or "").split())  # noqa: E731

        def scope(n):
            names = []
            while n in parent:
                n = parent[n]
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    names.append(n.name)
            return ".".join(reversed(names)) or "<module>"

        def lit(n):
            return n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else None

        def members(n):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in (
                    "set", "frozenset", "tuple", "list", "dict") and len(n.args) == 1:
                n = n.args[0]
            if isinstance(n, (ast.Tuple, ast.List, ast.Set)):
                return n.elts
            if isinstance(n, ast.Dict):
                return [k for k in n.keys if k is not None]
            return [n]
        out = []
        for n in ast.walk(tree):
            if isinstance(n, ast.Compare):
                operands = [n.left] + n.comparators
                for i, op in enumerate(n.ops):
                    if not isinstance(op, (ast.Eq, ast.NotEq, ast.Is, ast.IsNot, ast.In, ast.NotIn)):
                        continue
                    pair = [operands[i], operands[i + 1]]
                    if isinstance(op, (ast.In, ast.NotIn)):
                        pair = [pair[0]] + members(pair[1])
                    out += [(v, f"{scope(n)}: {text(n)}") for v in map(lit, pair) if v is not None]
            elif isinstance(n, ast.MatchValue) and lit(n.value) is not None:
                match = n
                while not isinstance(match, ast.Match):
                    match = parent[match]
                out.append((lit(n.value), f"{scope(n)}: match {text(match.subject)}: case {text(n.value)}"))
        return out

    @classmethod
    def ts_compares(cls, sources):
        """{path: [(value, the compare's text)]} for TypeScript and JavaScript sources, read by the real parser."""
        p = subprocess.run(["bun", cls.SCAN], input=json.dumps(sources), capture_output=True, text=True, cwd=ROOT)
        if p.returncode:
            raise RuntimeError(p.stderr)
        return {k: [tuple(x) for x in v] for k, v in json.loads(p.stdout).items()}

    @classmethod
    def compares(cls, sources, values):
        """{path: [(value, text)]}, each a raw compare against a closed set's value."""
        found = {k: cls.py_compares(s) for k, s in sources.items() if k.endswith(".py")}
        found.update(cls.ts_compares({k: s for k, s in sources.items() if not k.endswith(".py")}))
        return {k: [(v, t) for v, t in found[k] if v in values] for k in sources}

    def test_the_rule_catches_a_raw_merge(self):
        values = self.values()
        self.assertIn("merge", values)
        caught = {"a.py": 'if action == "merge":\n    pass\n', "b.py": 'if a in ("merge", other):\n    pass\n',
                  "f.py": 'if action in {"merge": merge}:\n    pass\n', "g.py": 'ok = a in frozenset(["merge"])\n',
                  "h.ts": 'if (new Set(["merge"]).has(action)) {}', "i.ts": 'const ok = new Set<string>(["merge"]).has(a);',
                  "c.py": 'if "merge" not in allowed:\n    pass\n', "d.py": 'if action == ("merge"):\n    pass\n',
                  "e.py": 'match a:\n    case "merge":\n        pass\n',
                  "a.ts": "if (action === 'merge') {}", "b.ts": 'if (action === ("merge")) {}',
                  "c.ts": 'switch (a) { case `merge`: break; }', "d.ts": 'if (["merge"].includes(a)) {}',
                  "e.ts": 'if (allowed.has("merge")) {}', "f.js": 'if (a /* x */ !== "merge") {}',
                  "g.tsx": 'const x = a == ("merge" as string) ? <b/> : null;'}
        clean = {"h.py": 'if action == Action.MERGE:\n    pass\n# action == "merge"\nlabel = "merge"\n'
                         'run(["gh", "pr", "merge"])\n',
                 "j.ts": 'if (a === Action.MERGE) {}\n// a === "merge"\nconst l = "merge";\nif (a === `${x}merge`) {}\n'
                         'run(["gh", "pr", "merge"]);\n'}
        got = self.compares({**caught, **clean}, values)
        for k in caught:
            self.assertEqual([v for v, _ in got[k]], ["merge"], k)
        for k in clean:
            self.assertEqual(got[k], [], k)

    def test_a_compare_is_known_by_its_scope_and_its_selector(self):
        values = self.values()
        same = {"a.py": 'def f(a):\n    return a == "done"\n', "b.py": 'def g(a):\n    return a == "done"\n',
                "c.py": 'def f(a, b):\n    match b:\n        case "done":\n            pass\n',
                "a.ts": 'function f(t) { switch (t.state) { case "done": break; } }',
                "b.ts": 'function f(t) { switch (t.kind) { case "done": break; } }',
                "c.ts": 'const g = (t) => { switch (t.state) { case "done": break; } };'}
        got = {k: [t for _, t in v] for k, v in self.compares(same, values).items()}
        self.assertEqual(got, {"a.py": ['f: a == "done"'], "b.py": ['g: a == "done"'],
                               "c.py": ['f: match b: case "done"'],
                               "a.ts": ['f: switch (t.state) case "done"'], "b.ts": ['f: switch (t.kind) case "done"'],
                               "c.ts": ['g: switch (t.state) case "done"']})

    def test_code_on_the_contract_compares_through_the_enums(self):
        sources = {k: s for k, s in self.code_files().items()
                   if re.search(r"""\bprotocol_gen\b|["'][./@a-z-]*protocol-gen(\.ts)?["']""", s)}
        bad = [f"{rel}: raw {v!r} in {t}" for rel, found in self.compares(sources, self.values()).items()
               for v, t in found]
        self.assertEqual(bad, [])

    # Needs' own files (layer 10c): Need's words (yes, decision) are everyday words elsewhere, so OUT_OF_RULE leaves
    # them out; here a need's kind is only ever read through the generated Need (docs/specs/layers/2-the-contract.md)
    NEEDS_FILES = ("mods/tasks/bin/shepherdr_task/needs_rule.py", "mods/tasks/bin/shepherdr_task/settlement.py",
                   "web/shared/may-settle.ts", "web/shared/needs.ts")

    def test_needs_own_files_compare_a_needs_words_through_its_enum(self):
        import sys
        sys.path.insert(0, J("mods", "tasks", "bin"))
        from shepherdr_task.protocol_gen import Need
        words = {m.value for m in Need} - self.values()   # the words only Need has: another set's are the ratchet's
        self.assertTrue({"yes", "decision"} <= words)
        caught = self.compares({"a.py": 'if need == "decision":\n    pass\n', "b.ts": "if (n.need === 'yes') {}"}, words)
        self.assertEqual({k: [v for v, _ in f] for k, f in caught.items()}, {"a.py": ["decision"], "b.ts": ["yes"]})
        files = self.code_files()
        self.assertTrue(set(self.NEEDS_FILES) <= set(files), "each of Needs' files is still where this rule looks")
        bad = [f"{rel}: raw {v!r} in {t}" for rel, found in self.compares(
            {k: files[k] for k in self.NEEDS_FILES}, words).items() for v, t in found]
        self.assertEqual(bad, [], "Needs' files read a need's words through the generated Need")

    def test_raw_compares_elsewhere_only_go_down(self):
        now = {}
        for rel, found in self.compares(self.code_files(), self.values()).items():
            for _, t in found:
                now.setdefault(rel, {})[t] = now.get(rel, {}).get(t, 0) + 1
        now = {rel: dict(sorted(per.items())) for rel, per in now.items()}
        with open(self.RAW, encoding="utf-8") as f:
            allowed = json.load(f)
        new = [f"{rel}: {t} ({n}, at most {allowed.get(rel, {}).get(t, 0)})"
               for rel, per in now.items() for t, n in per.items() if n > allowed.get(rel, {}).get(t, 0)]
        self.assertEqual(new, [], "a new raw compare against a closed set: compare its generated enum")
        if now != allowed and os.environ.get("SHEPHERDR_RAW_COMPARES_WRITE") == "1":
            with open(self.RAW, "w", encoding="utf-8") as f:
                json.dump(now, f, indent=1, sort_keys=True, ensure_ascii=False)
                f.write("\n")
            allowed = now
        self.assertEqual(now, allowed, "fewer raw compares now: write the file again (see ClosedSets)")


class OneGuardDecision(unittest.TestCase):
    """Layer 11 (docs/specs/layers/11-guards-and-prompts.md): whether an agent's command runs, is refused or is held for
    the developer is decided in one place, shepherdr_task/guard_intent.py's guard(), over its one rule table. Its
    adapters are the PATH stand-in (guard.py, whose words to ask on come from the table) and `shepherdr-task _guard`
    (cli.py); nothing else imports it. The Assistant's yes word, the decision's other input, is read only where it is
    pinned here: a new reader is a second rule for the same decision. Pins only go down (the contract part deletes the
    stand-in's own sh rules, and the installer's run by its path)."""

    OWNER = "mods/tasks/bin/shepherdr_task/guard_intent.py"
    ADAPTERS = {"mods/tasks/bin/shepherdr_task/guard.py", "mods/tasks/bin/shepherdr_task/cli.py"}
    YES_WORD = {"mods/tasks/bin/shepherdr_task/guard.py": 5, "bin/shepherdr": 3,
                "mods/tasks/bin/shepherdr_task/self_update.py": 1}

    def files(self):
        out = subprocess.run(["git", "-C", ROOT, "ls-files", "--cached", "--others", "--exclude-standard",
                              "mods/tasks/bin", "bin", "service", "core", "tools", "hooks"],
                             capture_output=True, text=True).stdout
        return [p for p in out.split() if os.path.isfile(J(p)) and not re.search(r"\.test\.|/test_", p)
                and p != self.OWNER and (p.endswith((".py", ".ts", ".js", ".sh")) or p.startswith("bin/"))]

    @staticmethod
    def text(path):
        with open(J(path), encoding="utf-8", errors="replace") as f:
            return f.read()

    def test_only_its_adapters_ask_it(self):
        users = {p for p in self.files() if re.search(r"\bguard_intent\b", self.text(p))}
        self.assertEqual(users - self.ADAPTERS, set(), "decide through the stand-in or `_guard`, never a second caller")

    def test_the_yes_word_is_read_only_where_pinned(self):
        now = {}
        for p in self.files():
            n = self.text(p).count("SHEPHERDR_GUARD_ASKED")
            if n:
                now[p] = n
        over = {p: (n, self.YES_WORD.get(p, 0)) for p, n in now.items() if n > self.YES_WORD.get(p, 0)}
        self.assertEqual(over, {}, "file: (yes-word reads now, pinned): the decision is guard_intent.guard()'s")
        fewer = {p: (now.get(p, 0), n) for p, n in self.YES_WORD.items() if now.get(p, 0) < n}
        self.assertEqual(fewer, {}, "fewer now: lower their pins in OneGuardDecision.YES_WORD")

    # 11b: a second decision is caught by its words and its need: only these write a refusal or a hold, and only the
    # decision raises the developer's need for a held command (a prompt row); counts only go down
    # #889: a hand `gh pr merge` with no no-reply author to name, decided by the author rule's owner (the stand-in relays it)
    WORDS = {"mods/tasks/bin/shepherdr_task/guard.py": 3, "bin/shepherdr": 1, "mods/tasks/bin/shepherdr_task/merge_guard.py": 1}
    PROMPT_ROWS = {}

    def test_no_second_decision_writes_a_refusal_or_raises_a_held_command(self):
        for pins, pattern in ((self.WORDS, r"Shepherdr (?:refused|held)"), (self.PROMPT_ROWS, r"""["']source["']: *["']prompt["']""")):
            now = {p: n for p in self.files() if (n := len(re.findall(pattern, self.text(p))))}
            self.assertEqual({p: (n, pins.get(p, 0)) for p, n in now.items() if n != pins.get(p, 0)}, {},
                             f"file: (now, pinned) for {pattern}: decide in guard_intent.guard(), raise there (ask_developer)")

    def test_the_stand_in_asks_on_the_tables_words(self):
        import sys
        sys.path.insert(0, J("mods", "tasks", "bin"))
        from shepherdr_task import guard, guard_intent
        self.assertNotIn("@RISKY@", guard.SCRIPT)
        self.assertIn(guard_intent.risky_sh(), guard.SCRIPT)
        for name, words in guard_intent.RISKY.items():
            with self.subTest(name):
                self.assertIn(name, guard.GUARDED)
                for w in words or ():
                    self.assertIn(f" {w} ", guard_intent.risky_sh())


class OneAgentWord(unittest.TestCase):
    """Layer 6 (docs/specs/layers/6-agent-state.md): whether an agent is starting, working, asking, resting or gone is
    worked out in one place, shepherdr_task/agent_word.py's agent_state() and its twin service/agent-state.ts's
    agentState(), from herdr-core's record. Every other read of herdr-core's raw status word (status_word(), a
    status's .state, a record's .get("status").get("state") in any of its spellings) is pinned here by file and count,
    and may only go down: a new reader, or one more in a pinned file, fails this test until it asks the word instead
    (agent_word.MID_TURN, rests_clean(); midTurn() or the Hub's word() in the service)."""

    RAW = re.compile(r"status_word\(|status_state\(|status\??\.state\b"
                     r"|get\([\"']status[\"'][^)]*\)(?:\s*or\s*\{\}\))*\.get\([\"']state[\"']\)")
    OWNERS = {"mods/tasks/bin/shepherdr_task/agent_word.py", "service/agent-state.ts"}
    # file -> its raw reads now (layer 6b moves the rest behind the word)
    PINNED = {
        "mods/tasks/bin/shepherdr_task/agents.py": 15, "mods/tasks/bin/shepherdr_task/tick.py": 11,
        "mods/tasks/bin/shepherdr_task/review_records.py": 6, "mods/tasks/bin/shepherdr_task/reviewers.py": 4,
        "mods/tasks/bin/shepherdr_task/news.py": 4, "mods/tasks/bin/shepherdr_task/reviewer_start.py": 3,
        "mods/tasks/bin/shepherdr_task/output.py": 3, "mods/tasks/bin/shepherdr_task/machines.py": 2,
        "mods/tasks/bin/shepherdr_task/ask_wait.py": 1, "mods/tasks/bin/shepherdr_task/rename.py": 1,
        "mods/tasks/bin/shepherdr_task/start_gate.py": 1,
        "mods/tasks/bin/shepherdr_task/task_records.py": 1, "mods/tasks/bin/shepherdr_task/revive.py": 1,
        "mods/tasks/bin/shepherdr_task/home.py": 1, "mods/tasks/bin/shepherdr_task/carry_over.py": 1,
        "mods/tasks/bin/shepherdr_task/archive.py": 1,
        "service/actions.ts": 8, "service/model.ts": 5, "service/agents.ts": 4, "service/main.ts": 2,
        "service/compat.ts": 2, "service/watch.ts": 1, "service/recap.ts": 1, "service/jobs.ts": 1, "service/chats.ts": 1,
        "service/agent-update.ts": 1, "core/screens.js": 1, "core/chat-view.js": 1, "core/chat-reader.js": 1,
    }

    def counts(self):
        out = subprocess.run(["git", "-C", ROOT, "ls-files", "--cached", "--others", "--exclude-standard",
                              "mods/tasks/bin/shepherdr_task", "service", "core"], capture_output=True, text=True).stdout
        now = {}
        for path in out.split():
            if not re.search(r"\.(py|ts|js)$", path) or re.search(r"\.test\.|/test_", path) or path in self.OWNERS \
                    or not os.path.exists(J(path)):
                continue
            n = len(self.RAW.findall(open(J(path), encoding="utf-8").read()))
            if n:
                now[path] = n
        return now

    def test_no_new_reader_of_the_raw_status_word(self):
        over = {p: (n, self.PINNED.get(p, 0)) for p, n in self.counts().items() if n > self.PINNED.get(p, 0)}
        self.assertEqual(over, {}, "file: (raw status reads now, pinned): ask agent_word.agent_state() / agentState() instead")

    def test_the_pins_only_go_down(self):
        now = self.counts()
        fewer = {p: (now.get(p, 0), n) for p, n in self.PINNED.items() if now.get(p, 0) < n}
        self.assertEqual(fewer, {}, "fewer raw status reads now: lower their pins in OneAgentWord.PINNED")

    def test_it_catches_a_bypass(self):
        self.assertEqual(len(self.RAW.findall('if status_word(k) == "working" or t.status?.state === "blocked":')), 2)
        # part 1's follow-up: the record's own dict reads, whichever way they are spelled
        for line in ('k.get("status", {}).get("state")', '(k.get("status") or {}).get("state")',
                     '((old or {}).get("status") or {}).get("state")',
                     # layer 6c: single-quoted too (6b's review round 1)
                     "k.get('status', {}).get('state')", "(k.get('status') or {}).get('state')"):
            with self.subTest(line):
                self.assertEqual(len(self.RAW.findall(line)), 1)

    def test_a_bypass_in_a_new_file_fails_through_the_repository_scan(self):
        """The scan itself, not only the pattern: a new file with a dict read of the status word is counted."""
        new = "mods/tasks/bin/shepherdr_task/_bypass_probe.py"
        with open(J(new), "w", encoding="utf-8") as f:
            f.write('def busy(k):\n    return (k.get("status") or {}).get("state") == "working"\n')
        try:
            self.assertEqual(self.counts().get(new), 1)
        finally:
            os.remove(J(new))


class TaskStatusSeesItsReviewer(unittest.TestCase):
    """Feedback 8f54e1fcf7: task_status(task, live) was called with its workers alone (live_agents() leaves out its
    worker's helpers), so a reviewer held on its start screen never moved its task to Needs you there. Every call of
    task_status() in the engine passes the task's helpers (task_agents() or running_helpers()), even when it reads only
    the status."""

    @staticmethod
    def short_calls(source):
        import ast
        return [n.lineno for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)
                and getattr(n.func, "id", getattr(n.func, "attr", None)) == "task_status" and len(n.args) + len(n.keywords) < 3]

    def test_every_call_passes_its_helpers(self):
        folder = J("mods/tasks/bin/shepherdr_task")
        short = {}
        for name in sorted(os.listdir(folder)):
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    lines = self.short_calls(f.read())
                if lines:
                    short[name] = lines
        self.assertEqual(short, {}, "file: lines that call task_status() without its helpers")

    def test_it_catches_a_bypass(self):
        self.assertEqual(self.short_calls("x = task_status(t, running)[0]\ny = agents.task_status(t, w, h)"), [1])


class CommandSeam(unittest.TestCase):
    """Layer 3b: `test/cmdspace.py` stands in for the old commands.py in the tests that patched its names. It is
    transitional: no new test file imports it (a rebuilt module's tests take the ports or the arguments instead), and a
    file leaves this list when its module's rebuild moves it off."""

    ALLOWED = {"cmdspace.py", "task_kit.py", "test_answer_first.py", "test_feedback_tie.py", "test_hand_up.py", "test_landing.py",
               "test_main_breaks.py", "test_project_vision.py", "test_prompts.py", "test_queue_owed.py", "test_review_records.py",
               "test_review_risk.py", "test_review_wake.py", "test_task_agent_state.py", "test_task_delivery.py",
               "test_task_merge_gate.py", "test_task_needs.py", "test_task_review_ledger.py", "test_task_schedules.py",
               "test_task_start_gate.py", "test_triage.py", "test_triage_fix.py", "test_vision_hold.py", "test_who_decides.py",
               "test_whole_words.py", "tools/test_after_merge.py", "tools/test_finish.py", "tools/test_nothing_to_merge.py"}

    def test_no_new_test_file_imports_it(self):
        found = set()
        for f in [*os.listdir(J("test")), *("tools/" + x for x in os.listdir(J("test", "tools")))]:
            if f.endswith(".py") and f != "test_repo.py":
                with open(J("test", *f.split("/")), encoding="utf-8") as fh:
                    if re.search(r"\bcmdspace\b", fh.read()):
                        found.add(f)
        self.assertEqual(sorted(found - self.ALLOWED), [], "a new test file stands in for a module's names through cmdspace: "
                         "give it the module's port or argument instead (docs/specs/layers/3b-split-and-ports.md, 5)")


class OneProjectOneLayout(unittest.TestCase):
    """#859: there is no `fork/` any more. The fork's scripts are in tools/, its specs in docs/specs/, its tests in
    test/tools/ and test/e2e/; AGENTS.md is the one instructions file. Three stubs stay at the old paths a saved
    schedule still calls (each runs the new path); the Assistant updates the saved checks and then deletes them and
    this list."""

    STUBS = {"fork/bin/install-check": "tools/install-check", "fork/bin/watch-check": "tools/watch-check",
             "fork/bin/release-check": "tools/release-check"}

    def test_nothing_new_goes_under_fork(self):
        out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "fork", "FORK.md"], cwd=ROOT,
                             stdout=subprocess.PIPE, universal_newlines=True).stdout.split()
        self.assertEqual(sorted(set(out) - set(self.STUBS)), [],
                         "new files go to tools/ (scripts), docs/specs/, test/tools/ or test/e2e/, never fork/ or FORK.md")

    def test_each_stub_runs_its_new_path(self):
        """What a saved schedule needs: the stub passes its arguments on and answers with the new script's exit status."""
        import shutil
        import tempfile
        for old, new in self.STUBS.items():
            for real in (old, new):
                self.assertTrue(os.access(os.path.join(ROOT, real), os.X_OK), f"{real} is executable")
            with tempfile.TemporaryDirectory() as scratch:
                for rel, body in ((old, None), (new, '#!/bin/sh\nprintf "%s|" "$@"\nexit 7\n')):
                    path = os.path.join(scratch, rel)
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    if body is None:
                        shutil.copy(os.path.join(ROOT, rel), path)      # copies its mode too
                    else:
                        with open(path, "w", encoding="utf-8") as f:
                            f.write(body)
                        os.chmod(path, 0o755)
                r = subprocess.run([os.path.join(scratch, old), "--json", "two words"], stdout=subprocess.PIPE,
                                   universal_newlines=True)
                self.assertEqual((r.returncode, r.stdout), (7, "--json|two words|"), old)


class E2ERunnerAnswersNoPrompt(unittest.TestCase):
    """The end-to-end runner never presses a key in, types into, or answers a card of, an agent, and never accepts a
    card for the developer (a prompt stops the run, a story that needs the Accept ends at its card: test/e2e/README.md,
    "No prompt is ever answered")."""

    def test_no_hc_keys_or_send_in_the_runner(self):
        found = []
        d = os.path.join(ROOT, "test", "e2e")
        for name in sorted(os.listdir(d)):
            if name.endswith(".py"):
                with open(os.path.join(d, name), encoding="utf-8") as f:
                    found += [f"{name}:{n}" for n, line in enumerate(f, 1)
                              if re.search(r"""hc\(\s*["'](keys|send|type)["']|\.answer\(|\.accept\(|"type": "(answer|accept)""", line)]
        self.assertEqual(found, [], "the runner answers a prompt or accepts a card: it must stop on it instead")


class ChannelRoot(unittest.TestCase):
    """dmalis/shepherdr#848 (docs/specs/channels.md): one root per channel, from one variable that only layout.py
    resolves. Three rules hold it: no new hand-built Shepherdr path, Shepherdr's own commands run by their path, and
    every legacy import, move or heal returns under a root before it touches anything."""

    # a Shepherdr path or name built by hand: the root's places, ~/.herdr, the templates folder, the commands folder
    PATH_RE = re.compile(r"""\.local/share/shepherdr|["']\.local["'],\s*["']share["'],\s*["']shepherdr["']|\.config/shepherdr|"""
                         r"""["']\.config["'],\s*["']shepherdr["']|\.local/state/shepherdr|["']\.local["'],\s*["']state["'],\s*["']shepherdr["']|"""
                         r"""\.cache/shepherdr|\.config/herdr-app|["']\.config["'],\s*["']herdr-app["']|herdr-core/templates|"""
                         r"""["']herdr-core["'],\s*["']templates["']|/var/tmp/shepherdr|\.local/bin/shepherdr|["']\.local["'],\s*["']bin["']|["'/]\.herdr\b""")
    TOPS = ("mods", "bin", "hooks", "herdr", "service", "core", "web/src", "web/plugins", "web/shared", "tools")
    # where the places are resolved (layout.py, its shell and one-file copies, core/paths.js, service/paths.ts' readers)
    # and today's hand-built ones, each Stable's by definition: another machine's shell over hc exec (machines.py,
    # cli.py's --on, home.py, link.py, held_there.py, feedback-machines.ts, jobs.ts, asks*.ts, sync.ts, secrets-move.ts),
    # the installer and the old-name passes (bin/shepherdr, rename.py, machine_system.py), the sync and its trials
    # (tools/), the old layout's fallbacks (~/.herdr), the words agents read (templates.py), and the guard's live
    # checks. Counts only go down: a new one goes through layout.py (Python), core/paths.js or service/paths.ts.
    PINNED = {"bin/shepherdr": 19, "bin/shepherdr-browser": 2, "bin/shepherdr-desktop": 2,
              "bin/shepherdr-secret": 14, "core/agents.js": 1, "core/ask-wait.js": 1, "core/paths.js": 20,
              "core/secrets.js": 2, "core/voice.js": 2, "tools/rehearse": 3, "tools/trial": 3,
              "tools/sync/install.py": 3, "tools/sync/issues.py": 1, "herdr/open-shepherdr/main.js": 1,
              "herdr/window-notice/notice.js": 1, "hooks/ask-hook.sh": 1,
              "mods/artifacts/bin/shepherdr-artifact": 14, "mods/tasks/bin/shepherdr_task/base.py": 4,
              "mods/tasks/bin/shepherdr_task/channel_install.py": 2, "mods/tasks/bin/shepherdr_task/cli.py": 5,
              "mods/tasks/bin/shepherdr_task/feedback.py": 1, "mods/tasks/bin/shepherdr_task/feedback_ship.py": 1,
              "mods/tasks/bin/shepherdr_task/guard.py": 4, "mods/tasks/bin/shepherdr_task/held_there.py": 1,
              "mods/tasks/bin/shepherdr_task/home.py": 1, "mods/tasks/bin/shepherdr_task/launch.py": 1,
              "mods/tasks/bin/shepherdr_task/layout.py": 28, "mods/tasks/bin/shepherdr_task/link.py": 1,
              "mods/tasks/bin/shepherdr_task/machine.py": 1, "mods/tasks/bin/shepherdr_task/machine_alert.py": 1,
              "mods/tasks/bin/shepherdr_task/machine_system.py": 3, "mods/tasks/bin/shepherdr_task/machines.py": 24,
              "mods/tasks/bin/shepherdr_task/rename.py": 5, "mods/tasks/bin/shepherdr_task/settings.py": 1,
              "mods/tasks/bin/shepherdr_task/settings_safe.py": 1, "mods/tasks/bin/shepherdr_task/store.py": 1,
              "mods/tasks/bin/shepherdr_task/templates.py": 6, "mods/tasks/bin/shepherdr_task/triage_stale.py": 1,
              "service/artifacts.ts": 1, "service/asks-there.ts": 1, "service/asks.ts": 1,
              "service/feedback-machines.ts": 1, "service/jobs.ts": 2, "service/main.ts": 3, "service/paths.ts": 6,
              "service/restart.sh": 3, "service/screens.ts": 1, "service/secrets-move.ts": 2,
              "service/secrets.ts": 2, "service/settings-keeper.ts": 1, "service/settings.ts": 1,
              "service/sync.ts": 2}

    def hand_built(self):
        out = {}
        for top in self.TOPS:
            for d, dirs, files in os.walk(J(top)):
                dirs[:] = [x for x in dirs if x not in ("__pycache__", "node_modules", "tests", "generated")]
                for f in files:
                    if re.search(r"\.test\.(ts|js|tsx)$", f) or f.endswith((".svg", ".png", ".md", ".json", ".css", ".woff2")):
                        continue
                    p = os.path.join(d, f)
                    try:
                        with open(p, encoding="utf-8") as fh:
                            lines = fh.read().split("\n")
                    except UnicodeDecodeError:
                        continue
                    ext = os.path.splitext(f)[1]
                    py = ext == ".py" or (ext == "" and lines[0].startswith("#!") and "python" in lines[0])
                    indoc, n = False, 0
                    for line in lines:
                        if py and line.count('"""') == 1:
                            indoc = not indoc
                            continue
                        s = line.strip()
                        if indoc or s.startswith(("#", "//", "*", "/*")):
                            continue
                        line = re.sub(r"\s#\s.*$", "", line) if py or ext in ("", ".sh") else re.sub(r"\s//\s.*$", "", line)
                        n += bool(self.PATH_RE.search(line))
                    if n:
                        out[os.path.relpath(p, ROOT)] = n
        return out

    def test_no_new_hand_built_shepherdr_path(self):
        now = self.hand_built()
        more = {f: f"{n} (at most {self.PINNED.get(f, 0)})" for f, n in now.items() if n > self.PINNED.get(f, 0)}
        self.assertEqual(more, {}, "a Shepherdr path built by hand: take it from layout.py's places() (Python), "
                                   "core/paths.js or service/paths.ts, so a channel's root reaches it")
        fewer = {f: n for f, n in self.PINNED.items() if now.get(f, 0) < n}
        self.assertEqual(fewer, {}, "fewer hand-built paths now: lower ChannelRoot.PINNED")

    def test_own_commands_run_by_their_path(self):
        """The service runs Shepherdr's commands through ownCommand()/command() (service/paths.ts), and shepherdr-task
        finds them with layout.own_command(): under a root, the root's bin, never PATH's (a profile may put Stable's
        ~/.local/bin first)."""
        bad = []
        # a bare name in an argv, or as a fallback or a default (`|| "shepherdr-task"`, `bin = "shepherdr-task"`)
        bare = re.compile(r"""\[\s*["']shepherdr(-task|-artifact|-secret|-browser|-desktop|-mcp)?["']\s*[,\]]|"""
                          r"""(\|\||\?\?|\w\s=)\s*["']shepherdr-(task|artifact|secret|browser|desktop|mcp)["']\s*[,\]);]""")
        for f in sorted(os.listdir(J("service"))):
            if f.endswith(".ts") and not f.endswith(".test.ts") and f != "paths.ts":   # paths.ts owns the names
                with open(J("service", f), encoding="utf-8") as fh:
                    bad += [f"service/{f}:{i}" for i, ln in enumerate(fh, 1) if bare.search(ln) and not ln.strip().startswith("//")]
        which = re.compile(r"""shutil\.which\(\s*["']shepherdr""")
        pkg = J("mods", "tasks", "bin", "shepherdr_task")
        for f in sorted(os.listdir(pkg)):
            if f.endswith(".py") and f != "layout.py":
                with open(os.path.join(pkg, f), encoding="utf-8") as fh:
                    bad += [f"shepherdr_task/{f}:{i}" for i, ln in enumerate(fh, 1) if which.search(ln)]
        self.assertEqual(bad, [], "a Shepherdr command looked up on PATH: use ownCommand() (service) or "
                                  "layout.own_command() (shepherdr-task)")

    # every legacy import, move and heal: (file in shepherdr_task, function, or Class.method)
    LEGACY = [("layout.py", "migrate"), ("layout.py", "heal"), ("layout.py", "heal_back"), ("layout.py", "ensure"),
              ("rename.py", "migrate"), ("rename.py", "ensure"), ("rename.py", "agents_pass"), ("store.py", "Store.migrate")]

    def test_every_legacy_entry_returns_under_a_root(self):
        import ast
        pkg = J("mods", "tasks", "bin", "shepherdr_task")
        bad = []
        for f, name in self.LEGACY:
            with open(os.path.join(pkg, f), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            fn, scope = None, tree.body
            for part in name.split("."):
                fn = next((n for n in scope if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == part), None)
                scope = fn.body if fn else []
            if not fn:
                bad.append(f"{f}: {name} is gone (rename it here)")
                continue
            # an `if` among its first statements whose test calls is_root() and whose body returns
            ok = any(isinstance(st, ast.If) and any(isinstance(c, ast.Call) and getattr(c.func, "id", getattr(c.func, "attr", "")) == "is_root"
                                                    for c in ast.walk(st.test))
                     and any(isinstance(b, ast.Return) for b in st.body)
                     for st in fn.body[:6])
            if not ok:
                bad.append(f"{f}: {name} has no `if ...is_root(): return` among its first statements")
        with open(os.path.join(pkg, "automations.py"), encoding="utf-8") as fh:
            src = fh.read()
        if "if not test and not layout.is_root():" not in src:
            bad.append("automations.py: the scheduler's maintenance round runs under a root")
        self.assertEqual(bad, [], "a legacy entry without the root check (docs/specs/channels.md, 'A root has no old data')")


def workflows():
    """Every workflow in the repo, the one the e2e run copies into its scratch repository included (name -> text)."""
    for d in (J(".github", "workflows"), J("test", "e2e", "project", ".github", "workflows")):
        for f in sorted(os.listdir(d)):
            if f.endswith((".yml", ".yaml")):
                with open(os.path.join(d, f), encoding="utf-8") as fh:
                    yield (f if d.startswith(J(".github")) else f"e2e/{f}"), fh.read()


class OneBunVersion(unittest.TestCase):
    """The Bun the installer fetches when none is there is the Bun every CI job runs (#872): one version, so a machine
    that installs Bun builds and runs the service on what the checks proved. Its types are that version's too."""

    def test_the_installer_fetches_the_bun_ci_uses(self):
        ci = {v for _, t in workflows() for v in re.findall(r"bun-version:\s*(\S+)", t)}
        self.assertEqual(len(ci), 1, f"every CI job pins the same Bun, got {sorted(ci)}")
        with open(J("bin", "shepherdr"), encoding="utf-8") as f:
            installer = re.search(r'^BUN_VERSION = "([^"]+)"', f.read(), re.M).group(1)
        self.assertEqual({installer}, ci)
        with open(J("package.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["devDependencies"]["@types/bun"], installer, "Renovate leaves @types/bun to the hand-made Bun change")


class SupplyChain(unittest.TestCase):
    """#827, layer 1c (docs/specs/rebuild.md, "Dependencies"): what the supply chain's checks rest on, held so a later change
    can't quietly drop one. Each tool's own behaviour on a bad input is test/tools/test_supply_chain.py's."""

    def test_every_action_is_pinned_to_a_full_commit_sha_with_its_version_in_a_comment(self):
        for name, t in workflows():
            for line in t.splitlines():
                m = re.match(r"\s*(?:-\s+)?uses:\s*(\S+)(.*)$", line)
                if not m or m.group(1).startswith("./"):
                    continue
                self.assertRegex(m.group(1), r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$", f"{name}: {line.strip()} is not pinned to a commit")
                self.assertRegex(m.group(2), r"^\s+# v\d+(\.\d+)*\s*$", f"{name}: {line.strip()} lacks its version in a comment")

    def test_nothing_pipes_a_download_into_a_shell(self):
        """The installer used to run `curl https://bun.sh/install | bash`: whatever that served was run."""
        bad = []
        for top in ("bin", "install.sh", "hooks", ".github", "mods", "service", "tools"):
            path = J(top)
            files = [path] if os.path.isfile(path) else [os.path.join(d, f) for d, _, fs in os.walk(path) for f in fs]
            for f in files:
                try:
                    with open(f, encoding="utf-8") as fh:
                        body = fh.read()
                except (UnicodeDecodeError, OSError):
                    continue
                for n, line in enumerate(body.splitlines(), 1):
                    if re.search(r"(curl|wget)\b[^\n]*\|\s*(sudo\s+)?(ba|da|z)?sh\b", line) or "bun.sh/install" in line:
                        bad.append(f"{os.path.relpath(f, ROOT)}:{n}")
        self.assertEqual(bad, [], "a download is checked against a pinned checksum before it runs (install_bun, supply-chain.yml)")

    def test_renovate_is_configured_weekly_grouped_with_security_at_once(self):
        with open(J(".github", "renovate.json5"), encoding="utf-8") as f:
            t = f.read()
        body = "\n".join(line for line in t.splitlines() if not line.lstrip().startswith("//"))
        self.assertIn('"config:best-practices"', body, "digest-pinned Actions, the lockfile kept, a release age for npm")
        self.assertRegex(body, r'schedule: \["\* 0-5 \* \* 1"\]', "one weekly window")
        self.assertRegex(body, r"lockFileMaintenance: \{\s*enabled: true", "the lockfile kept")
        self.assertRegex(body, r"vulnerabilityAlerts: \{\s*enabled: true,\s*schedule: \[\],", "a security update at once, outside the window")
        self.assertIn("osvVulnerabilityAlerts: true", body)
        self.assertRegex(body, r'matchManagers: \["github-actions"\],\s*groupName: "GitHub Actions",\s*separateMajorMinor: true', "Actions grouped, a major update apart")
        self.assertRegex(body, r'matchManagers: \["bun"\],\s*groupName: "packages",\s*separateMajorMinor: true', "packages grouped, a major update apart (said, not left to the default)")
        self.assertRegex(body, r'matchDepNames: \["bun", "@types/bun"\],\s*enabled: false', "Bun's version moves by hand with its checksums")

    def test_the_scheduled_workflow_runs_every_check_the_pull_request_does(self):
        t = dict(workflows())["supply-chain.yml"]
        jobs = re.findall(r"^  ([a-z-]+):$", t.split("\njobs:\n", 1)[1], re.M)
        self.assertEqual(jobs[:2], ["audit", "osv"], "each scanner is a job of its own: one failing doesn't skip the other")
        self.assertNotIn("needs:", t, "no job waits for another: a failed scanner would skip the rest")
        for command in ("tools/supply-chain audit", "tools/supply-chain osv --osv-scanner", "tools/supply-chain sbom --check",
                        "tools/supply-chain notices --check", "tools/supply-chain bun-pins", "renovate-config-validator --strict",
                        "sha256sum --check"):
            self.assertIn(command, t)
        self.assertIn("schedule:", t)
        self.assertIn("workflow_call:", t)
        self.assertIn("uses: ./.github/workflows/supply-chain.yml", dict(workflows())["check.yml"])

    def test_the_files_the_checks_read_are_there(self):
        for f in ("osv-scanner.toml", "sbom.spdx.json", "THIRD_PARTY_NOTICES.txt", "tools/supply-chain", ".github/renovate.json5"):
            self.assertTrue(os.path.isfile(J(f)), f)


# A home path with a name in it. A `<user>`, `${user}`, `...` or `~/` is generic and never matches.
HOME_PATH = re.compile(r"(?<![\w.-])/(?:home|Users)/([A-Za-z0-9_][A-Za-z0-9_.-]*)")
# The files that hold a home path on purpose, each with the made-up user names it uses (never a real person's) and,
# per group, the reason. In any other file, or with any other name, a named home path fails, so a new one (a record, a
# log, a doc) is seen. A test that needs a made-up path lists itself and its names here; a real name is written
# `~/` or `<home>`.
FIXTURE_FILES = {
    "a made-up path in a test of what must be hidden, refused or kept out of public text": {
        "service/feedback.test.ts": {"sam"},
        "test/test_feedback_check.py": {"localuser"},
        "test/test_feedback_report.py": {"sam"},
        "test/test_triage.py": {"someone"},
        "test/tools/test_finish.py": {"someone"},
        "test/tools/test_health.py": {"someone"},
        "test/tools/test_install.py": {"someone"},
        "test/tools/test_merged.py": {"someone"},
        "test/tools/test_public.py": {"someone", "x"},
        "web/plugins/feedback/report.test.tsx": {"sam"},
    },
    "a made-up folder in the demo's fictional day": {
        "web/demo/data.ts": {"sam"},
        "web/demo/serve.ts": {"sam"},
    },
    "a made-up folder, home or process path in a test of how paths, folders, spaces, machines or trust are read or shown": {
        "core/chat-log.test.js": {"me"},
        "core/screens.test.js": {"me"},
        "service/agent-menu.test.ts": {"me"},
        "service/carry-over.test.ts": {"someone"},
        "service/ended-assistant.test.ts": {"me"},
        "service/list-reads.test.ts": {"dev"},
        "service/mcp/wrap.test.ts": {"x"},
        "service/next.test.ts": {"x", "y"},
        "service/only-terminal.test.ts": {"me"},
        "service/own-spaces.test.ts": {"someone"},
        "service/repo-settings.test.ts": {"u"},
        "service/settings-keeper.test.ts": {"p"},
        "service/space-folder.test.ts": {"someone"},
        "service/trust-asker.test.ts": {"me"},
        "service/trust-card.test.ts": {"me"},
        "service/trust-tip.test.ts": {"me"},
        "service/watch.test.ts": {"me"},
        "test/test_harness.py": {"x"},
        "test/test_install.py": {"u", "x"},
        "test/test_leftovers.py": {"demo"},
        "test/test_running_cmd.py": {"u"},
        "test/test_shepherdr_browser_libs.py": {"someone"},
        "test/task_kit.py": {"me"},
        "test/test_task_agent_state.py": {"demo", "me", "x"},
        "test/test_task_delivery.py": {"me"},
        "test/test_task_hand_in.py": {"jane"},
        "test/test_task_tmp.py": {"someone-else", "x"},
        "test/tools/test_e2e.py": {"p"},
        "web/plugins/tasks/from-space.test.tsx": {"sam"},
        "web/plugins/tasks/repo-line.test.tsx": {"sam"},
        "web/plugins/tasks/where.test.tsx": {"sam"},
        "web/plugins/triage/triage.test.tsx": {"sam"},
        "web/shared/view.test.ts": {"sam"},
        "web/shared/where.test.ts": {"me"},
        "web/src/list.test.tsx": {"sam"},
        "web/src/where.test.tsx": {"sam"},
    },
}
FIXTURE_NAMES = {path: set(names) for group in FIXTURE_FILES.values() for path, names in group.items()}



def home_path_names(text, made_up=frozenset()):
    """The names in the text's home paths that aren't in `made_up`, as [(line number, name)]."""
    return [(n, m.group(1)) for n, line in enumerate(text.split("\n"), 1) for m in HOME_PATH.finditer(line)
            if m.group(1).strip(".") and m.group(1) not in made_up]


def tracked_texts(path):
    """What Git tracks at a path, as the texts to read: a symlink's target; else the file's bytes read as UTF-8 with
    any that aren't replaced (so what follows them is still read), and, where it holds NULs, as UTF-16 too (a Windows
    export). [] for a missing path."""
    if os.path.islink(path):
        return [os.readlink(path)]
    if not os.path.isfile(path):
        return []
    with open(path, "rb") as f:
        raw = f.read()
    texts = [raw.decode("utf-8", errors="replace").replace("\0", "\n")]
    if b"\0" in raw:
        texts += [raw.decode(codec, errors="replace") for codec in ("utf-16-le", "utf-16-be")]
    return texts


class NoHomePathsInTrackedFiles(unittest.TestCase):
    """Everything here is public (AGENTS.md): a tracked file never holds a path into someone's home folder. A review
    record with one reached main once (#874)."""

    def test_no_tracked_file_has_a_real_home_path(self):
        raw = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, stdout=subprocess.PIPE).stdout
        bad = []
        for rel in filter(None, raw.decode("utf-8").split("\0")):
            names = FIXTURE_NAMES.get(rel, frozenset())
            bad += [f"{rel}:{n}" for text in tracked_texts(J(rel)) for n, _ in home_path_names(text, names)]
        self.assertEqual(bad, [], "a home path with a real name, or a made-up one in a file FIXTURE_FILES doesn't list: "
                                  "write `~/` or `<home>`, or list the file there with its reason")

    def test_every_listed_fixture_file_exists_and_needs_its_place(self):
        raw = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, stdout=subprocess.PIPE).stdout
        tracked = set(filter(None, raw.decode("utf-8").split("\0")))
        self.assertEqual(sorted(set(FIXTURE_NAMES) - tracked), [], "a listed file that isn't tracked")
        used = {rel: {name for t in tracked_texts(J(rel)) for _, name in home_path_names(t)} for rel in FIXTURE_NAMES}
        self.assertEqual({rel: sorted(names) for rel, names in used.items() if names != FIXTURE_NAMES[rel]}, {},
                         "a listed file's names are the ones it holds: take off what it no longer has")

    def test_it_sees_a_review_record_like_the_leaked_one(self):
        record = "### Must fix\n- **Blocker.** [Ownership check](" + "/home/" + "alice/.local/share/shepherdr/test/x.py#L9)\n"
        self.assertEqual(home_path_names(record), [(2, "alice")])
        self.assertEqual(home_path_names("see " + "/Users/" + "alice/dev/shop"), [(1, "alice")])

    def test_a_made_up_name_passes_only_in_its_own_file(self):
        """A listed file allows the names it lists, no other: `sam` added to a file that lists `x` is seen."""
        path = "see " + "/home/" + "sam/dev/shop"
        self.assertEqual(home_path_names(path, FIXTURE_NAMES["service/feedback.test.ts"]), [])
        self.assertEqual(home_path_names(path, FIXTURE_NAMES["test/tools/test_public.py"]), [(1, "sam")])
        self.assertEqual(home_path_names(path, FIXTURE_NAMES.get("test/test_new_thing.py", frozenset())), [(1, "sam")])
        for rel in (".review-last.md", "docs/develop.md", "service/next.ts", "test/test_new_thing.py"):
            self.assertNotIn(rel, FIXTURE_NAMES)

    def test_generic_forms_pass_everywhere(self):
        text = "\n".join(["~/dev/shop", "<home>/dev", "/home/<user>/x", "/Users/${user}/x", "`/home/...`", "web/home/x"])
        self.assertEqual(home_path_names(text), [])

    def test_a_symlink_target_nuls_and_non_utf8_bytes_do_not_hide_a_path(self):
        import tempfile
        path = "/home/" + "alice/dev"
        with tempfile.TemporaryDirectory() as d:
            made = {"link": None, "odd.txt": b"caf\xe9\nsee " + path.encode(), "capture.txt": b"\0\x01\nsee " + path.encode(),
                    "export.txt": ("see " + path).encode("utf-16"), "export-be.txt": ("see " + path).encode("utf-16-be")}
            for name, data in made.items():
                if data is None:
                    os.symlink(path, os.path.join(d, name))
                else:
                    with open(os.path.join(d, name), "wb") as f:
                        f.write(data)
            for name in made:
                with self.subTest(name):
                    found = [hit for t in tracked_texts(os.path.join(d, name)) for hit in home_path_names(t)]
                    self.assertTrue(found and all(h[1] == "alice" for h in found), found)
            self.assertEqual(tracked_texts(os.path.join(d, "missing")), [])

    def test_a_review_record_is_ignored(self):
        out = subprocess.run(["git", "check-ignore", "-q", ".review-last.md"], cwd=ROOT)
        self.assertEqual(out.returncode, 0, ".review-last.md is in .gitignore")


class NeedRowsGuard(unittest.TestCase):
    """Layer 7 (docs/specs/layers/7-alerts-then-the-outbox.md, part 1): alerts are durable Needs rows, raised and
    cleared only through need_rows.py, the one writer of the machine's .need-rows.json; and the shared shepherdr.alert
    label (four writers, last one wins: Feedback 4b5aa9627a) gains no writer. LABEL_LEFT counts each file's writes of it,
    which stay only for the switch's off side: they only go down (part 3 takes them to none). Raises and clears are
    counted apart (part 2): a clear of the label (an empty value) never pays for a new raise."""

    FOLDER = J("mods", "tasks", "bin", "shepherdr_task")
    LABEL = re.compile(r"(?:shepherdr\.alert|\{ALERT\})=(\"\])?")
    RAISES_LEFT = {"needs.py": 1, "revive.py": 1, "tick.py": 1, "triage.py": 1}
    CLEARS_LEFT = {"needs.py": 1, "revive.py": 1, "tick.py": 1}

    def files(self):
        for f in sorted(os.listdir(self.FOLDER)):
            if f.endswith(".py"):
                with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                    yield f, fh.read()

    def test_only_need_rows_names_its_file(self):
        bad = [f for f, text in self.files() if ".need-rows." in text and f != "need_rows.py"]
        self.assertEqual(bad, [], "the alert rows are raised and cleared through need_rows (raise_need, clear_need)")

    def test_the_shared_label_gains_no_writer(self):
        raises, clears = {}, {}
        for f, text in self.files():
            for clear in self.LABEL.findall(text):
                d = clears if clear else raises
                d[f] = d.get(f, 0) + 1
        self.assertEqual(raises, self.RAISES_LEFT, "a new alert is a row (need_rows.raise_need), never the shared label "
                         "(a removal lowers its RAISES_LEFT count)")
        self.assertEqual(clears, self.CLEARS_LEFT, "a label's clear stays only beside its raise (a removal lowers its "
                         "CLEARS_LEFT count)")


class OneOwnerCheck(unittest.TestCase):
    """dmalis/shepherdr#1083, the third time after #1052 and #1080: a root-owned file's owner asked from inside the
    execution boundary, where bwrap's user namespace shows root's files as nobody's, refused a sound start. One place
    decides where an owner can be asked (boundary.carried(), read by boundary.owner_problem): nothing else calls
    boundary.trusted(), no reader takes a `carried` flag a caller could forget, and no other code checks for root's
    owner or reads the policy file itself."""

    FOLDER = J("mods", "tasks", "bin", "shepherdr_task")
    READERS = {"policy", "again_problem", "boundary_runner", "owner_problem", "root_policy_problem"}

    @classmethod
    def bypasses(cls, f, text):
        """Each place in file f (its text) that goes round the one owner check, as "f:line what"."""
        import ast
        tree = ast.parse(text)
        bad = []
        allowed = [range(n.lineno, n.end_lineno + 1) for n in ast.walk(tree)
                   if f == "boundary.py" and isinstance(n, ast.FunctionDef) and n.name == "owner_problem"]
        named = f == "boundary.py" or any(isinstance(n, ast.ImportFrom) and (n.module or "").endswith("boundary")
                                          and any(a.name == "trusted" for a in n.names) for n in ast.walk(tree))
        for n in ast.walk(tree):
            if isinstance(n, ast.FunctionDef) and n.name in cls.READERS and "carried" in [
                    a.arg for a in [*n.args.args, *n.args.kwonlyargs]]:
                bad.append(f"{f}:{n.lineno} def {n.name}(carried)")
            if not isinstance(n, ast.Call):
                continue
            g = n.func
            name = getattr(g, "attr", None) or getattr(g, "id", None)
            if name in cls.READERS and any(k.arg == "carried" for k in n.keywords):
                bad.append(f"{f}:{n.lineno} {name}(carried=)")
            direct = (isinstance(g, ast.Attribute) and g.attr == "trusted" and isinstance(g.value, ast.Name)
                      and g.value.id == "boundary") or (named and isinstance(g, ast.Name) and g.id == "trusted")
            if direct and not any(n.lineno in r for r in allowed):
                bad.append(f"{f}:{n.lineno} trusted()")
        if f != "boundary.py":
            for i, line in enumerate(text.splitlines(), 1):
                if re.search(r"st_uid\s*[!=]=\s*0\b", line) or re.search(r"open\(\s*(boundary\.)?POLICY\b", line):
                    bad.append(f"{f}:{i} root's owner or the policy file read")
        return bad

    def test_every_owner_check_goes_through_the_one_rule(self):
        bad = []
        for f in sorted(os.listdir(self.FOLDER)):
            if f.endswith(".py"):
                with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                    bad += self.bypasses(f, fh.read())
        self.assertEqual(bad, [], "a root-owned file's owner is asked only through boundary.owner_problem, and inside or "
                         "outside the wall is boundary.carried()'s alone, never a caller's flag (#1083)")

    def test_the_guard_catches_each_bypass(self):
        planted = ("from . import boundary\nfrom .boundary import trusted\n"
                   "def again_problem(script, carried=False):\n    pass\n"
                   "def f(p):\n    boundary.trusted(p)\n    trusted(p)\n    boundary.policy(None, carried=True)\n"
                   "    return os.stat(p).st_uid != 0 or open(boundary.POLICY)\n")
        self.assertEqual(self.bypasses("x.py", planted),
                         ["x.py:3 def again_problem(carried)", "x.py:6 trusted()", "x.py:7 trusted()",
                          "x.py:8 policy(carried=)", "x.py:9 root's owner or the policy file read"])
        ok = "def owner_problem(path):\n    return '' if carried() else trusted(path)\ndef g(p):\n    return trusted(p)\n"
        self.assertEqual(self.bypasses("boundary.py", ok), ["boundary.py:4 trusted()"])

    def test_the_rule_is_written_at_the_code(self):
        with open(os.path.join(self.FOLDER, "boundary.py"), encoding="utf-8") as fh:
            self.assertIn("# One rule for every owner check", fh.read())

    def test_no_words_tell_anyone_to_chown(self):
        """#1175: a refusal's words never send anyone to change a file's owner (an agent's card told the person to chown
        root's own policy file, from the owner check's words inside the wall). The machine's setup owns its files."""
        bad = []
        for folder in (self.FOLDER, J("templates"), J("mods", "artifacts", "bin")):
            for f in sorted(os.listdir(folder)):
                path = os.path.join(folder, f)
                if os.path.isfile(path) and not f.endswith(".pyc"):
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        bad += [f"{f}:{i}" for i, line in enumerate(fh, 1) if re.search(r"\bchown\b", line)]
        self.assertEqual(bad, [], "no Shepherdr words suggest a chown (#1175)")


class OutboxGuard(unittest.TestCase):
    """Layer 7 (docs/specs/layers/7-alerts-then-the-outbox.md, part 2): the conversation store has one writer, outbox.py.
    No other file of shepherdr_task names its file or opens SQLite, and nothing in the service writes it."""

    FOLDER = J("mods", "tasks", "bin", "shepherdr_task")

    def test_only_the_outbox_opens_the_store(self):
        bad = []
        for f in sorted(os.listdir(self.FOLDER)):
            if not f.endswith(".py") or f == "outbox.py":
                continue
            with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                text = fh.read()
            if ".conversations.db" in text or re.search(r"^\s*(import sqlite3|from sqlite3 )", text, re.M):
                bad.append(f)
        self.assertEqual(bad, [], "the message store is read and written through outbox.py (deliver, state, mark)")

    def test_the_service_never_writes_the_store(self):
        bad = []
        for root in (J("service"), J("core"), J("web")):
            for d, _, names in os.walk(root):
                if "node_modules" in d:
                    continue
                for n in names:
                    if n.endswith((".ts", ".tsx", ".js")):
                        with open(os.path.join(d, n), encoding="utf-8", errors="replace") as fh:
                            if ".conversations.db" in fh.read():
                                bad.append(os.path.join(d, n))
        self.assertEqual(bad, [], "Bun never writes the conversation store (rebuild.md, the bridge rule)")


class FanOutGuard(unittest.TestCase):
    """Layer 10d (docs/specs/layers/10-authority-fan-out-and-wakeups.md, "Part 10d"): fan_out.fan_out has one live
    caller, fan_send.py, which records its answer before anything is typed; the read of what is still owed
    (outbox.of_kind) is fan_send's alone; a stored question is carried to another space's Assistant or closed as moved
    on only by reconcile.py, so no second path re-addresses or clears one."""

    FOLDER = J("mods", "tasks", "bin", "shepherdr_task")

    def users(self, pattern, skip=()):
        out = []
        for f in sorted(os.listdir(self.FOLDER)):
            if not f.endswith(".py") or f in skip:
                continue
            with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                if re.search(pattern, fh.read()):
                    out.append(f)
        return out

    def test_only_the_fan_out_send_asks_fan_out_and_reads_what_is_owed(self):
        self.assertEqual(self.users(r"\bfan_out\.fan_out\(|from \.fan_out import fan_out\b"), ["fan_send.py"])
        self.assertEqual(self.users(r"\bof_kind\(", skip=("outbox.py",)), ["fan_send.py"])

    def test_only_reconciliation_carries_or_clears_a_stored_question(self):
        self.assertEqual(self.users(r"How\.MOVED_ON", skip=("outbox.py",)), ["reconcile.py"])
        self.assertEqual(self.users(r"@\{space\}"), ["reconcile.py"])

    UNKNOWN = r"Mark\.UNKNOWN|\bmark\([^)]*[\"']unknown[\"']"

    def test_only_the_fan_out_send_claims_a_try(self):
        """10d part 2: a try is claimed (its mark unknown, before the paste) only by fan_send.trying, so a pass that
        dies after the paste never types it again and no other path marks a try it didn't make. 12d: page_send says
        unknown only for the developer's chat message the service's own held line claimed before typing it (layer 9d's
        going) and found so after a restart: the try is the service's, never another path's."""
        self.assertEqual(self.users(self.UNKNOWN, skip=("outbox.py", "protocol_gen.py")), ["fan_send.py", "page_send.py"])

    TASK = r"Kind\.TASK\.value|[\"']kind[\"']: *[\"']task[\"']"
    DELIVER = r"\boutbox\.deliver\(|\bfrom \.outbox import [^\n]*\bdeliver\b"

    def test_a_task_s_conversation_is_recorded_only_at_its_start_and_messages_only_by_their_own_module(self):
        """10d part 3: a task's own conversation (`task:<task>`) is recorded only by task_conversation.py, and the
        store is written only by the modules that own a kind's send: a heads-up, a setting and every fan-out go
        through fan_send.py, the page's own messages through page_send.py (12c), a typed ask through ask_outbox.py, a
        migrated wait through settlement.py, a carry through reconcile.py. A new deliver elsewhere is a second path to
        a message."""
        self.assertEqual(self.users(self.TASK, skip=("protocol.py", "protocol_gen.py")), ["task_conversation.py"])
        self.assertEqual(self.users(self.DELIVER, skip=("outbox.py",)),
                         ["ask_outbox.py", "fan_send.py", "page_send.py", "reconcile.py", "settlement.py",
                          "task_conversation.py"])

    HAND_UP = r"[\"']hand-up[\"'], *\[|\bKind\.HAND_UP\.value\b|\btake_back\("
    HOLDS = r"\boutbox\.holds\(|\bfrom \.outbox import [^\n]*\bholds\b"

    def test_a_hand_up_card_is_recorded_and_closed_only_by_settlement_and_a_hold_read_only_at_the_send(self):
        """10d part 4: a hand-up's card is recorded (`hand-up`) and taken back on its card (outbox.take_back) only
        through settlement.py, so `alert --task` and `--settled` have one path to it; whether a hold holds a task's
        worker (outbox.holds, the contract's held reach) is read only by the send it governs, heads_up.py."""
        self.assertEqual(self.users(self.HAND_UP, skip=("outbox.py", "protocol.py", "protocol_gen.py")), ["settlement.py"])
        self.assertEqual(self.users(self.HOLDS, skip=("outbox.py",)), ["heads_up.py"])

    def test_a_bypass_fails_it(self):
        self.assertTrue(re.search(self.HAND_UP, 'outbox.deliver(mid, "hand-up", ["developer"], sender=s)'))
        self.assertTrue(re.search(self.HAND_UP, "outbox.take_back(mid, words)"))
        self.assertTrue(re.search(self.HOLDS, "if outbox.holds(cid):"))
        self.assertTrue(re.search(self.TASK, 'outbox.deliver("task:X", Kind.TASK.value, [w], sender=a)'))
        self.assertTrue(re.search(self.TASK, '{"kind": "task", "from": "assistant:sp1"}'))
        self.assertTrue(re.search(self.DELIVER, 'outbox.deliver(mid, "heads-up", [w], sender="shepherdr")'))
        self.assertTrue(re.search(r"\bfan_out\.fan_out\(", "got = fan_out.fan_out(ev, agents)"))
        self.assertTrue(re.search(r"How\.MOVED_ON", "outbox.settle(cid, outbox.How.MOVED_ON, by=x)"))
        self.assertTrue(re.search(self.UNKNOWN, "outbox.mark(mid, to, Mark.UNKNOWN)"))
        self.assertTrue(re.search(self.UNKNOWN, 'outbox.mark(mid, to, "unknown")'))


class SettlementGuard(unittest.TestCase):
    """Layer 9b (docs/specs/layers/9-safe-delivery-and-settlement.md, "Part 9b"): a conversation closes only through
    outbox.settle, and its state is read only through outbox.messages_of: the contract's book is built over the store in
    outbox.py alone, deliver refuses a closing act, and no other file of shepherdr_task builds a book of its own or
    reads the shadow's log but its module."""

    FOLDER = J("mods", "tasks", "bin", "shepherdr_task")

    def test_only_the_outbox_builds_a_book_of_the_store(self):
        bad = []
        for f in sorted(os.listdir(self.FOLDER)):
            if not f.endswith(".py") or f in ("outbox.py", "protocol.py"):
                continue
            with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                text = fh.read()
            if re.search(r"\.conversations\(|\bConversations\(", text) or ".settle-shadow.jsonl" in text and f != "settle_shadow.py":
                bad.append(f)
        self.assertEqual(bad, [], "settle and messages_of (outbox.py) are the one way to close and to read a conversation")

    def test_deliver_refuses_a_closing_act(self):
        import sys
        sys.path.insert(0, J("mods", "tasks", "bin"))
        from shepherdr_task import outbox
        sys.path.insert(0, J("test"))
        from memory_ports import MemoryConversations
        for kind, payload in (("answer", {"outcome": "answered", "words": "yes"}), ("withdrawal", {"reason": "no"})):
            with self.assertRaises(outbox.Refused):
                outbox.deliver(f"{kind}:question:SHOP-7:1", kind, ["worker:SHOP-7"], re="question:SHOP-7:1",
                               sender="assistant:shop", payload=payload, storage=MemoryConversations())

    # Layer 10c: with settlement on, every answer goes through settle (settlement.answer), which asks may_settle. Today's
    # wait record is saved only after it: an answer's own write (wait_record.settle_answered) is made by the answer
    # command, after settlement.check and before its list is saved, settled last in its lock; and by
    # overrides.settle_stale, a clear (a hold gone), never a settle.
    ANSWER_WRITES = {"asks.py": 1, "overrides.py": 1}

    def code(self, f):
        with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
            return fh.read()

    def test_only_settlement_asks_may_settle_and_only_the_answer_command_answers_a_wait(self):
        asks, writes = [], {}
        for f in sorted(os.listdir(self.FOLDER)):
            if not f.endswith(".py") or f in ("needs_rule.py", "needs_rule_gen.py"):
                continue
            text = self.code(f)
            if re.search(r"\bneeds_rule\.may_settle\(|from \.needs_rule import [^\n]*\bmay_settle\b", text) and f != "settlement.py":
                asks.append(f)
            n = len(re.findall(r"\bsettle_answered\(", text))
            if n and f != "wait_record.py":
                writes[f] = n
        self.assertEqual(asks, [], "who may settle a need is asked only by settle's caller, settlement.py")
        self.assertEqual(writes, self.ANSWER_WRITES, "an answer's write to today's wait record has one path")
        cmd = self.code("asks.py")
        cmd = cmd[cmd.index("def cmd_answer("):]
        self.assertLess(cmd.index("settlement.check("), cmd.index("settle_answered("),
                        "the answer command asks whether it may settle before it does anything of today's")
        self.assertLess(cmd.index("settlement.answer("), cmd.index("except Busy"),
                        "and settles inside its list's lock, before today's record is saved")


class MergeGateGuard(unittest.TestCase):
    """Layer 8b (docs/specs/layers/8-the-review-ledger.md, "The gate's foundations"): the holds a merge asks are one
    ordered list, merge_gate.HOLDS, asked through merge_gate.decide by the one merge call (merge_guard.pr_merge). No other
    file asks the base's holds itself (When main breaks, the issue lines, an earlier queue entry, the repo's pre-ready
    checks at the merge), so their order has one home. A hold's own file may call itself."""

    FOLDER = J("mods", "tasks", "bin", "shepherdr_task")
    ASK = re.compile(r"""\b(main_breaks\.hold|issue_link\.merge_hold|pre_ready\.hold|queue_owed\.hold|land_line\.hold)\(|from \.(?:main_breaks|issue_link|pre_ready|queue_owed|land_line) import [^\n]*\b(?:hold|merge_hold)\b""")

    def test_only_the_gate_asks_the_holds(self):
        found = []
        for f in sorted(os.listdir(self.FOLDER)):
            if f.endswith(".py") and f != "merge_gate.py":
                with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                    found += [f"{f}: {m.group(0)}" for m in self.ASK.finditer(fh.read())]
        self.assertEqual(found, [], "a merge's holds are merge_gate.HOLDS, asked through decide")
        with open(os.path.join(self.FOLDER, "merge_guard.py"), encoding="utf-8") as fh:
            self.assertIn("decide(s, t, head, v, accept, call, forge)", fh.read(), "the one merge call asks decide")

    def test_the_guard_sees_each_way_of_asking(self):
        for line in ("main_breaks.hold(s, t)", "issue_link.merge_hold(t, gh, True)", "from .queue_owed import hold as h",
                     "from .pre_ready import waits, hold"):
            self.assertTrue(self.ASK.search(line), line)
        for line in ("main_breaks.waits(err)", "from .pre_ready import run_owed", "landing.merge_hold(s, t, a)"):
            self.assertFalse(self.ASK.search(line), line)


class ReviewLedgerGuard(unittest.TestCase):
    """Layer 8 (docs/specs/layers/8-the-review-ledger.md): a task's review rounds have one writer,
    review_ledger.record, which checks each round's typed fields (kind, outcome, risk, timing, Must fix) before it
    keeps it. No other file appends to, assigns or empties t["reviews"]; review_ledger.py itself writes it once, in
    record. Its readers move onto ledger() in the layer's next part, and this guard grows to them then."""

    FOLDER = J("mods", "tasks", "bin", "shepherdr_task")
    WRITE = re.compile(r"""setdefault\(\s*["']reviews["']|\[\s*["']reviews["']\s*\]\s*(?:=(?!=)|\+=|\.(?:append|extend|insert|clear|pop|remove)\b)|\.pop\(\s*["']reviews["']""")

    def test_only_the_ledger_writes_a_tasks_rounds(self):
        found = {}
        for f in sorted(os.listdir(self.FOLDER)):
            if f.endswith(".py"):
                with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                    n = len(self.WRITE.findall(fh.read()))
                if n:
                    found[f] = n
        self.assertEqual(found, {"review_ledger.py": 1}, "a review round is written only by review_ledger.record")

    def test_the_guard_sees_each_way_of_writing(self):
        for line in ('t.setdefault("reviews", []).append(r)', 't["reviews"] = []', "t['reviews'].append(r)",
                     't["reviews"] += [r]', 't.pop("reviews", None)', 't["reviews"].clear()'):
            self.assertTrue(self.WRITE.search(line), line)
        for line in ('t.get("reviews") or []', 'len(t["reviews"])', 'if t["reviews"] == []:'):
            self.assertFalse(self.WRITE.search(line), line)


class LandLineGuard(unittest.TestCase):
    """Layer 8, what lands is what was checked (#832): the Merge gate learns its base's newest commit only from the
    GitHub port's tip(), the branch itself. A pull request's baseRefOid lags (#1005 merged on one three merges old), so
    no hold of the gate reads it, and the line's own record (land_line.KEY) is written only by land_line.py."""

    FOLDER = J("mods", "tasks", "bin", "shepherdr_task")

    def test_the_gate_never_reads_a_views_base_commit(self):
        for f in ("merge_gate.py", "merge_guard.py", "pre_ready.py", "land_line.py"):
            with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                self.assertNotRegex(fh.read(), r"""["']baseRefOid["']""", f)

    def test_only_land_line_writes_the_line(self):
        found = []
        for f in sorted(os.listdir(self.FOLDER)):
            if f.endswith(".py") and f != "land_line.py":
                with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                    found += [f] if re.search(r"""["']land_line["']""", fh.read()) else []
        self.assertEqual(found, [], "the line to land is land_line.py's record")


class PageGuard(unittest.TestCase):
    """Layer 12 (docs/specs/layers/12-the-page.md): the page over revisioned patches and Delivery's record. A page's
    revision and its steps go through patch.ts's Feed (the service's one feed, live.ts) and follow() (the page's one
    adapter, kernel.ts): no second resume. And the page draws a message's delivery state only from what Delivery says
    its sender sees (a mark's `seen`), through web/shared/marks.ts and the plugin that draws it: no page file outside
    them reads `Seen` or a mark's `seen`, so none works a delivery state out of its own. Layer 12b:
    the service reads the conversation store only through service/conversations.ts (shepherdr-task messages, read
    only): no service file opens the store or reads it another way."""

    FEED = re.compile(r"\bnew Feed\(|\bfollow\(\{")
    FEED_HOMES = {"service/live.ts", "web/src/kernel.ts"}
    SEEN = re.compile(r"\bSeen\.[A-Z]|\.seen\s*[!=]==")
    STORE = re.compile(r"conversations\.db|\"messages\", \"--json\"")
    STORE_HOMES = {"service/conversations.ts", "service/main.ts"}
    SEEN_HOMES = {"web/shared/marks.ts", "web/plugins/conversations/views.tsx"}

    def page_files(self):
        return {rel: s for rel, s in ClosedSets.code_files().items() if rel.startswith("web" + os.sep) or rel.startswith("web/")}

    def test_one_feed_and_one_follower(self):
        bad = sorted(rel for rel, s in ClosedSets.code_files().items()
                     if self.FEED.search(s) and rel.replace(os.sep, "/") not in self.FEED_HOMES)
        self.assertEqual(bad, [], "a page's revision is served by live.ts's Feed and followed by kernel.ts's follow()")

    def test_the_page_reads_delivery_only_through_marks(self):
        bad = sorted(rel for rel, s in self.page_files().items()
                     if self.SEEN.search(s) and rel.replace(os.sep, "/") not in self.SEEN_HOMES)
        self.assertEqual(bad, [], "the page draws a mark from Delivery's seen, through web/shared/marks.ts")
        self.assertEqual(sorted(h for h in self.SEEN_HOMES if not os.path.exists(J(h))), [])

    def test_the_service_reads_conversations_through_one_reader(self):
        bad = sorted(rel for rel, s in ClosedSets.code_files().items()
                     if rel.replace(os.sep, "/").startswith("service/") and self.STORE.search(s)
                     and rel.replace(os.sep, "/") not in self.STORE_HOMES)
        self.assertEqual(bad, [], "the service reads the conversation store through service/conversations.ts")

    def test_the_developers_sends_are_recorded_through_one_writer(self):
        """Layer 12c: the page's sends are recorded and their marks moved only through service/sends.ts (shepherdr-task
        chat-mark, shepherdr_task/page_send.py): no second writer of a chat message's record."""
        files = ClosedSets.code_files()
        bad = sorted(rel for rel, s in files.items() if '"chat-mark"' in s
                     and rel.replace(os.sep, "/") not in {"service/sends.ts", "mods/tasks/bin/shepherdr_task/cli.py"})
        self.assertEqual(bad, [], "a chat message's record is written through service/sends.ts")
        bad = sorted(rel for rel, s in files.items() if re.search(r"\bpage_send\b", s)
                     and rel.replace(os.sep, "/") not in {"mods/tasks/bin/shepherdr_task/cli.py", "service/sends.ts",
                                                          "mods/tasks/bin/shepherdr_task/page_send.py"})
        self.assertEqual(bad, [], "page_send is the chat-mark command's, and only its")


class DeliveryEvidenceGuard(unittest.TestCase):
    """Layer 9 (docs/specs/layers/9-safe-delivery-and-settlement.md, part 9a): Delivered only from evidence. Whether a
    mark may turn taken, and whether a message may be typed again on its own, is decided by one rule per language
    (shepherdr_task/evidence.py, service/protocol/evidence.ts: judge), and what a sender sees of a mark only by the
    contract's seen() over kinds.json's seen table. Nothing else names the evidence or its reasons, or reads the
    table."""

    HOMES = {"mods/tasks/bin/shepherdr_task/evidence.py", "service/protocol/evidence.ts"}
    SEEN_READERS = {"mods/tasks/bin/shepherdr_task/protocol.py", "service/protocol/contract.ts"}
    RULE = re.compile(r"\b(Evidence|Unconfirmed)\.[A-Z]|\b(EVIDENCE|UNCONFIRMED)\b")
    TABLE = re.compile(r"""registry(\["seen"\]|\.seen\b)""")

    def test_one_evidence_rule_per_language(self):
        files = ClosedSets.code_files()
        bad = sorted(rel for rel, text in files.items() if self.RULE.search(text) and rel not in self.HOMES)
        self.assertEqual(bad, [], "a mark turns taken, or a message is typed again, only on evidence.judge's verdict")
        self.assertEqual(sorted(self.HOMES - set(files)), [])

    def test_the_seen_table_is_read_only_through_seen(self):
        bad = sorted(rel for rel, text in ClosedSets.code_files().items()
                     if self.TABLE.search(text) and rel not in self.SEEN_READERS)
        self.assertEqual(bad, [], "what a sender sees of a mark comes from the contract's seen(mark)")

    # ---- layer 9d: the marks' writes, not only the rule's names (9a's follow-up) ---------------------------------------
    OUTBOX = "mods/tasks/bin/shepherdr_task/outbox.py"
    JUDGE_USE = re.compile(r"from \.evidence import|from \. import [^\n]*\bevidence\b|\bevidence\.judge\b|import \{[^}]*\bjudge\b[^}]*\} from \"[./]*(protocol/)?evidence(\.ts)?\"")
    MARK_SQL = re.compile(r"(update|insert into)\s+marks\b|(update|insert into|delete from)\s+operations\b", re.I)
    BY_HAND = re.compile(r"""\bmark\([^)]*(Mark\.(TAKEN|TYPED)\b|["'](taken|typed)["'])""")

    def test_judge_is_asked_only_by_delivery(self):
        """A mark turns taken, and a message is typed again on its own, only on the verdict Delivery's confirm() asks
        for (outbox.py); the service's evidence.ts is played by its fixture runner alone until the page reads marks."""
        bad = sorted(rel for rel, text in ClosedSets.code_files().items() if self.JUDGE_USE.search(text)
                     and rel not in {self.OUTBOX, "service/protocol/evidence-play.ts"})
        self.assertEqual(bad, [], "ask outbox.confirm(): it moves the mark on evidence.judge's verdict")

    def test_every_move_to_typed_or_taken_goes_through_delivery(self):
        files = ClosedSets.code_files()
        sql = sorted(rel for rel, text in files.items() if self.MARK_SQL.search(text) and rel != self.OUTBOX)
        self.assertEqual(sql, [], "the marks and operations are written by outbox.py alone")
        by_hand = sorted(rel for rel, text in files.items() if self.BY_HAND.search(text))
        self.assertEqual(by_hand, [], "typed through outbox.typed() (each try kept), taken through outbox.confirm()")
        # inside the outbox: the one write to taken is confirm()'s, on judge's verdict
        src = files[self.OUTBOX]
        confirm = src[src.index("def confirm("):src.index("\ndef ", src.index("def confirm(") + 1)]
        self.assertIn("judge(", confirm)
        self.assertEqual(src.count("Mark.TAKEN, None"), 1, "one move to taken, confirm()'s")
        self.assertIn("return Mark.TAKEN, None", confirm)


class AuthorityGuard(unittest.TestCase):
    """Layer 10 (docs/specs/layers/10-authority-fan-out-and-wakeups.md, part 10a): who may settle a need is the Needs
    table's second column, read only by its two readers (needs_rule.py's may_settle, may-settle.ts's maySettle), never worked
    out again by a reader; and who a message reaches is read from the role profiles only by the contract (its reaches)
    and fan_out (a scope to its recipients). 10b adds every write of an authority key; layer 18 makes it Needs' whole
    guard."""

    TABLE_READERS = {"mods/tasks/bin/shepherdr_task/needs_rule.py", "mods/tasks/bin/shepherdr_task/needs_rule_gen.py",
                     "web/shared/needs.ts", "web/shared/may-settle.ts"}
    PROFILE_READERS = {"mods/tasks/bin/shepherdr_task/protocol.py", "mods/tasks/bin/shepherdr_task/fan_out.py",
                       "service/protocol/contract.ts"}
    TABLE = re.compile(r"needs-rule\.json|needs_rule_gen")
    RECEIVES = re.compile(r"""\[\s*["']receives["']\s*\]|\.receives\b|\.get\(\s*["']receives["']""")
    # 10b: the settings file is written only by the two safe writers, which hand it to the authority boundary with its
    # switch on; each place that calls one is named here (a new writer is added knowingly, and goes through them)
    WRITE_WHOLE = re.compile(r"\bwrite_whole\(")
    SAFE_WRITE = re.compile(r"\bsettings_safe\.write\(|\bwriteSettingsFile\(")
    SAFE_WRITERS = {"mods/tasks/bin/shepherdr_task/triage.py", "mods/tasks/bin/shepherdr_task/analytics.py",
                    "service/settings.ts", "service/sync.ts", "service/settings-keeper.ts", "service/settings-safe.ts"}
    # a raw whole-file write of the settings file on another machine (the fenced path): only these, each of which
    # goes through the receiving machine's boundary when it is fenced (sync.ts saveThere, serve-from.ts)
    RAW_THERE = re.compile(r"sync-tmp|\bSYNC_TMP\b|f=\\?\"\$SHEP_SETTINGS\\?\"")
    RAW_WRITERS = {"service/sync.ts", "service/settings-keeper.ts", "service/serve-from.ts", "service/settings.ts"}

    def test_the_needs_table_is_read_only_by_its_readers(self):
        files = ClosedSets.code_files()
        bad = sorted(rel for rel, text in files.items() if self.TABLE.search(text) and rel not in self.TABLE_READERS)
        self.assertEqual(bad, [], "who may settle a need, and its level, come from needs_rule.may_settle / needs.ts")
        self.assertEqual(sorted(self.TABLE_READERS - set(files)), [])

    def test_who_a_message_reaches_is_read_from_the_profiles_in_two_places(self):
        bad = sorted(rel for rel, text in ClosedSets.code_files().items()
                     if self.RECEIVES.search(text) and rel not in self.PROFILE_READERS)
        self.assertEqual(bad, [], "recipients come from the contract's reaches or fan_out.fan_out, never a third reading")

    def test_the_guard_sees_each_way_of_reading_the_profiles(self):
        for line in ('p["receives"]', "p['receives']", "profile.receives", 'p.get("receives")', "p.get('receives', [])"):
            self.assertTrue(self.RECEIVES.search(line), line)
        self.assertFalse(self.RECEIVES.search("receives_from = 1"))

    def test_the_settings_file_is_written_only_through_the_boundary(self):
        files = ClosedSets.code_files()
        whole = sorted(rel for rel, text in files.items() if self.WRITE_WHOLE.search(text))
        self.assertEqual(whole, ["mods/tasks/bin/shepherdr_task/authority.py", "mods/tasks/bin/shepherdr_task/settings_safe.py"],
                         "the file's own save runs only under the boundary's locks (authority.save) or with its switch off")
        safe = sorted(rel for rel, text in files.items() if self.SAFE_WRITE.search(text))
        self.assertEqual(sorted(set(safe) - self.SAFE_WRITERS), [], "a new settings writer goes through settings_safe.write / "
                         "writeSettingsFile, which hand it to the boundary: name it in SAFE_WRITERS")
        raw = sorted(rel for rel, text in files.items() if self.RAW_THERE.search(text))
        self.assertEqual(sorted(set(raw) - self.RAW_WRITERS), [], "a raw whole-file write of the settings file passes the "
                         "boundary: save through shepherdr-task _settings-save there")
        with open(J("service", "settings-safe.ts"), encoding="utf-8") as fh:
            self.assertIn("if (boundaryOn(path)) return throughBoundary(", fh.read(), "the service's one writer asks the switch first")
        with open(J("service", "settings.ts"), encoding="utf-8") as fh:
            self.assertIn('if [ -d "$f.sync-tmp" ]; then echo fenced; exit 6; fi', fh.read(),
                          "the window's push leaves a machine whose boundary is on to its own file")
        with open(J("mods", "tasks", "bin", "shepherdr_task", "settings_safe.py"), encoding="utf-8") as fh:
            self.assertIn("if authority.on(path):\n        authority.save(", fh.read(), "shepherdr-task's asks the switch first")

    def test_the_guard_sees_each_way_of_writing_the_file(self):
        for line in ("settings_safe.write_whole(p, d)", "write_whole(path, d, reset=True)"):
            self.assertTrue(self.WRITE_WHOLE.search(line), line)
        for line in ("settings_safe.write(path, d)", "writeSettingsFile(writableSettings(), next)"):
            self.assertTrue(self.SAFE_WRITE.search(line), line)
        self.assertTrue(self.RAW_THERE.search('cat > "$f.sync-tmp"'))
        self.assertTrue(self.RAW_THERE.search('`${SH}f="$SHEP_SETTINGS"; mkdir -p'))

    # 10b part 2 (#920): who may set a task's Review, rounds and proof is one rule, authority.may_set, asked only by
    # overrides.py (every path: add/edit --set, answer --final-check, a schedule's --set, a move); who set each value
    # (a task's `overrides`) is written only there; a guarded field is set by name only through it (answer_first's
    # Final check asks overrides.final_check_auth first)
    MAY_SET = re.compile(r"\bmay_set\(")
    OVERRIDE_RECORD = re.compile(r"""setdefault\(\s*["']overrides["']|\[\s*["']overrides["']\s*\]\s*=""")
    GUARDED_SET = re.compile(r"""\bset_task\([^,()]+,\s*["'](review|review_rounds|final_check|proof|merge|decides|review_not_green)["']""")

    def test_who_may_set_a_tasks_review_is_one_rule(self):
        files = ClosedSets.code_files()
        asked = sorted(rel for rel, text in files.items() if self.MAY_SET.search(text))
        self.assertEqual(asked, ["mods/tasks/bin/shepherdr_task/authority.py", "mods/tasks/bin/shepherdr_task/overrides.py"],
                         "a path that sets a task's Review, rounds or proof asks overrides.py, which asks authority.may_set")
        kept = sorted(rel for rel, text in files.items() if self.OVERRIDE_RECORD.search(text))
        self.assertEqual(kept, ["mods/tasks/bin/shepherdr_task/overrides.py"], "who set a task's value: overrides.keep only")
        named = sorted(rel for rel, text in files.items() if self.GUARDED_SET.search(text))
        self.assertEqual(named, ["mods/tasks/bin/shepherdr_task/answer_first.py"],
                         "a guarded field set by name goes through overrides first (answer_first: final_check_auth)")
        with open(J("mods", "tasks", "bin", "shepherdr_task", "answer_first.py"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertLess(text.index("overrides.final_check_auth("), text.index('set_task(t, "final_check", final)'))

    def test_the_guard_sees_each_way_of_setting_who_set_it(self):
        for line in ('t.setdefault("overrides", {})', "t['overrides'] = {}", 'authority.may_set(fields, sp, who, f)'):
            self.assertTrue(self.OVERRIDE_RECORD.search(line) or self.MAY_SET.search(line), line)
        self.assertTrue(self.GUARDED_SET.search('set_task(t, "proof", "on")'))
        self.assertFalse(self.GUARDED_SET.search('set_task(t, "model", "opus")'))


class SendGateGuard(unittest.TestCase):
    """Layer 9, part 9c (docs/specs/layers/9-safe-delivery-and-settlement.md): the send gate. Whether text may be typed
    into an agent now (starting, asking, its word not known) is one rule per language (shepherdr_task/send_gate.py,
    service/send-gate.ts), and its switch is read only there. Every place that types into a terminal (herdr-core's
    send) is counted by file: GATED ones ask the gate; LEFT ones don't yet, each with why, and move to Delivery's one
    send path in 9d. A new place fails here: send through a gated path, or ask the gate and add it to GATED."""

    HOMES = {"mods/tasks/bin/shepherdr_task/send_gate.py", "service/send-gate.ts"}
    SHADOW = "mods/tasks/bin/shepherdr_task/settle_shadow.py"   # 9b: settle computed beside answer, behind the same switch
    SWITCH = re.compile(r"""["']safe-delivery["']""")
    SEND = re.compile(r"""\[\s*["']hc["']\s*,\s*["']send["']|\[\s*["']send["']\s*,|\bhub\.send\(""")
    GATED = {
        "mods/tasks/bin/shepherdr_task/news.py": 3,  # news_send (Agent state's NOT_YET), plain_send behind send_or_hold and held_pass
        "service/actions.ts": 3,                     # the page's send and the held line (sendNow, drain: asPerson), a reaction
    }
    LEFT = {
        "core/send.js": 2,                                   # the typing itself (sendTyped): its callers ask the gate
        "mods/tasks/bin/shepherdr_task/herdr_core_port.py": 1,  # the port's send: the harness adapter's type-in (6c) moves it
        "mods/tasks/bin/shepherdr_task/machines.py": 1,      # another machine's send: refuses a starting, asking or working agent itself
        "service/main.ts": 2,                                # the jobs' and the engine's sends through the service: 9d
        "service/recap.ts": 1,                               # a recap's ask: asked only of a resting agent
        "service/secrets.ts": 2,                             # a secret's kept or declined line, to the agent that asked it
    }

    def test_the_switch_is_read_only_by_the_gate(self):
        files = ClosedSets.code_files()
        bad = sorted(rel for rel, text in files.items()
                     if self.SWITCH.search(text) and rel not in self.HOMES | {"service/next.ts", self.SHADOW})
        self.assertEqual(bad, [], "the send gate's switch is read by send_gate.held and send-gate.ts gate() alone")
        self.assertEqual(sorted(self.HOMES - set(files)), [])

    def test_every_place_that_types_into_a_terminal_is_counted(self):
        found = {rel: len(self.SEND.findall(text)) for rel, text in ClosedSets.code_files().items() if self.SEND.search(text)}
        self.assertEqual(found, {**self.GATED, **self.LEFT},
                         "a new send into a terminal: go through a gated path, or ask the send gate (a removal lowers LEFT)")

    def test_the_gated_paths_ask_the_gate(self):
        files = ClosedSets.code_files()
        self.assertGreaterEqual(files["mods/tasks/bin/shepherdr_task/news.py"].count("gate_holds(k)"), 2)
        self.assertGreaterEqual(len(re.findall(r"\bgate\((?:m\.)?hub,", files["service/actions.ts"])), 5)

    # ---- layer 9d: the decision itself, on the last read before each send (9c's follow-ups) --------------------------
    # each engine function that types, and what decides on its own last read of the agent: the gate, or news's NOT_YET
    ENGINE_SENDS = {"news_send": "waits_for_news", "person_send": "gate_holds", "plain_send": "gate_holds"}
    # the service's sends that don't take the last look, each with why
    SERVICE_UNGATED = {
        "hub.send(f.addr, f.text)": "a new Assistant's first message (holdFirst): its own wait for idle past its start "
                                    "screens; the word says starting until it is taken (9c, turned down)",
        "hub.send(a, reactionLine(": "a reaction: gate() is asked right before it (9c)",
    }

    def test_each_engine_send_decides_on_its_own_last_read(self):
        import ast
        src = ClosedSets.code_files()["mods/tasks/bin/shepherdr_task/news.py"]
        found = {}
        for fn in ast.walk(ast.parse(src)):
            if not isinstance(fn, ast.FunctionDef):
                continue
            body = ast.get_source_segment(src, fn) or ""
            if self.SEND.search(body) and not any(isinstance(n, ast.FunctionDef) and n is not fn and self.SEND.search(
                    ast.get_source_segment(src, n) or "") for n in ast.walk(fn)):
                found[fn.name] = body
        self.assertEqual(sorted(found), sorted(self.ENGINE_SENDS), "a new function that types: ask the gate on its last read")
        for name, decides in self.ENGINE_SENDS.items():
            body = found[name]
            last_read = body.index('hc_json("get"')
            self.assertGreater(body.index(f"{decides}(k)"), last_read, f"{name}: the decision on the read it types after")

    def test_each_service_send_takes_the_last_look(self):
        files = ClosedSets.code_files()
        calls = re.findall(r"hub\.send\([^\n]*", files["service/actions.ts"])
        gated = [c for c in calls if re.match(r"hub\.send\(args\[1\], args\[2\], false, true\)", c)]
        ungated = [c for c in calls if c not in gated]
        self.assertEqual(len(gated), 1, "the page's send and the held line type through asPerson, gated")
        self.assertEqual(sorted(k for k in self.SERVICE_UNGATED if any(c.startswith(k) for c in ungated)),
                         sorted(self.SERVICE_UNGATED))
        self.assertEqual(len(ungated), len(self.SERVICE_UNGATED), "a new hub.send: pass gated (true), or name why not")
        hub = files["service/hub.ts"]
        self.assertIn("gated ? lastLook(record) : null", hub)
        self.assertLess(hub.index("lastLook(record)"), hub.index('"terminal.send"'), "looked at before it types")


class TaskStoreGuard(unittest.TestCase):
    """Layer 5 (docs/specs/layers/5-the-task-store.md): every file shepherdr-task keeps is locked and replaced through
    durable.py's one lock and one write (durable.Lock, durable.write, durable.move), never with its own fcntl or
    os.replace (#734: a write that skipped the store's lock lost a save). A task list's confirmed save (durable.replace)
    is store.Store's, and rename.py's migration's, which runs over another install's store before a Store can open it.
    LEFT holds the files still on their own calls, each with why: its count only goes down (lower it as you remove
    one; a file not in it may have none)."""

    FOLDER = J("mods", "tasks", "bin", "shepherdr_task")
    CALL = re.compile(r"\bfcntl\.flock\(|\bos\.replace\(")
    LEFT = {
        "durable.py": 5,     # the one lock and the one write themselves
        "layout.py": 15,     # the layout migration's own lock, journal and link swaps, step by step
        "machines.py": 4,    # inside INSTALL, the script it sends to another machine to run there (a string)
        "task_tmp.py": 3,    # a shared lock on a task's temp folder, also taken from a shell line it builds
    }

    def calls(self):
        out = {}
        for f in sorted(os.listdir(self.FOLDER)):
            if f.endswith(".py"):
                with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                    n = len(self.CALL.findall(fh.read()))
                if n:
                    out[f] = n
        return out

    def test_every_lock_and_whole_file_write_goes_through_durable(self):
        self.assertEqual(self.calls(), self.LEFT, "a file's own fcntl.flock or os.replace: use durable.Lock, durable.write "
                         "or durable.move (a removal lowers its LEFT count)")

    def test_a_task_list_is_saved_only_by_the_store(self):
        bad = []
        for f in sorted(os.listdir(self.FOLDER)):
            if f.endswith(".py") and f not in ("durable.py", "store.py", "rename.py"):
                with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                    if re.search(r"\bdurable\.replace\(|\bfrom \.durable import [^\n]*\breplace\b", fh.read()):
                        bad.append(f)
        self.assertEqual(bad, [], "a task list is saved by store.Store (task_store.change), never written around it")

    # A write that goes around the Store to a task list or its archive (#1140's list: the check above sees only
    # durable.replace). Read from the code's syntax, not its text: a call that writes, moves or removes a file
    # (durable.write/write_json/move/append/replace, os.rename/replace/remove/unlink, shutil.*, open for writing,
    # Path.write_text) whose path is built from a function that names a task list or an archive (store_files,
    # list_paths, store_path, resolve_store, folder_store_path, archive_file, an ".archive-" name), or a variable from a
    # loop over them. The files that write lists are the store's, the migration's before a Store can open (rename.py)
    # and durable.py itself.
    LIST_PATHS = re.compile(r"store_files|list_paths|store_path|resolve_store|folder_store_path|archive_file|\.archive-")
    WRITERS = {"write", "write_json", "replace", "move", "append", "rename", "copy", "copyfile", "copy2", "remove",
               "unlink", "rmtree", "write_text", "write_bytes"}
    WRITES_TO = {"durable", "os", "shutil"}

    @classmethod
    def list_write_bypasses(cls, source):
        """[(line, call)] in this Python source: each write to a path that names a task list or its archive, or to a
        variable of a loop over them (inside that loop only)."""
        import ast
        tree, bad = ast.parse(source), []

        def writes_to(call, loop):
            f = call.func
            if isinstance(f, ast.Name) and f.id == "open":
                mode = call.args[1] if len(call.args) > 1 else next((k.value for k in call.keywords if k.arg == "mode"), None)
                if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str) and set(mode.value) & set("wax+")):
                    return False
                paths = call.args[:1]
            elif isinstance(f, ast.Attribute) and f.attr in cls.WRITERS and (
                    isinstance(f.value, ast.Name) and f.value.id in cls.WRITES_TO or f.attr in ("write_text", "write_bytes")):
                paths = call.args if f.attr in ("copy", "copyfile", "copy2", "move", "rename", "replace") else call.args[:1]
            else:
                return False
            return any(cls.LIST_PATHS.search(ast.unparse(x)) or {y.id for y in ast.walk(x) if isinstance(y, ast.Name)} & loop
                       for x in paths)

        def names(x):
            return {y.id for y in ast.walk(x) if isinstance(y, ast.Name)}

        def assigned(scope, loop):
            """Names a scope (a function or the module, not the functions in it) sets from a path that names a list or
            its archive, or from such a name: `_, path = store_path(folder)`, then `tmp = path + ".x"`."""
            found, pairs, todo = set(), [], list(ast.iter_child_nodes(scope))
            while todo:
                n = todo.pop()
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                    continue
                todo.extend(ast.iter_child_nodes(n))
                if isinstance(n, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and n.value is not None:
                    pairs.append((n.value, n.targets if isinstance(n, ast.Assign) else [n.target]))
            grew = True
            while grew:
                grew = False
                for value, targets in pairs:
                    if cls.LIST_PATHS.search(ast.unparse(value)) or names(value) & (loop | found):
                        new = set().union(*(names(t) for t in targets)) - found
                        if new:
                            found |= new
                            grew = True
            return found

        def scan(node, loop):
            for n in ast.iter_child_nodes(node):
                inner = loop
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    inner = loop | assigned(n, loop)
                if isinstance(n, ast.For) and cls.LIST_PATHS.search(ast.unparse(n.iter)):
                    inner = loop | {y.id for y in ast.walk(n.target) if isinstance(y, ast.Name)}
                if isinstance(n, ast.Call) and writes_to(n, loop):
                    bad.append((n.lineno, ast.unparse(n)))
                scan(n, inner)
        scan(tree, assigned(tree, set()))
        return bad

    def test_the_bypass_check_sees_the_writes_it_is_for(self):
        for code in ('durable.write(store_path(folder)[1], text)',
                     'for p in store_files():\n    durable.write_json(p, {})',
                     'open(os.path.join(STORE, ".archive-0123456789ab.jsonl"), "a")',
                     'os.rename(archive_file(path, d), elsewhere)',
                     'shutil.copy(x, list_paths()[0])',
                     'def f(folder):\n    _, path = store_path(folder)\n    durable.write(path, text)',
                     'def f(folder):\n    _, path = store_path(folder)\n    with open(path, "w") as fh:\n        fh.write(x)',
                     'def f(folder):\n    p = archive_file(a, d)\n    tmp = p + ".x"\n    os.remove(tmp)'):
            self.assertTrue(self.list_write_bypasses(code), code)
        for code in ('durable.write_json(NEWS, state)', 'open(path)', 'for p in store_files():\n    read(p)',
                     'out.append(store_path(folder))',
                     'def f(folder):\n    _, path = store_path(folder)\n    return read(path)\ndef g(path):\n    durable.write(path, x)'):
            self.assertEqual(self.list_write_bypasses(code), [], code)

    def test_a_task_list_or_its_archive_is_written_only_by_the_store_whatever_the_call(self):
        bad = {}
        for f in sorted(os.listdir(self.FOLDER)):
            if f.endswith(".py") and f not in ("durable.py", "store.py", "rename.py"):
                with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                    found = self.list_write_bypasses(fh.read())
                if found:
                    bad[f] = found
        self.assertEqual(bad, {}, "a task list and its archive are written by store.Store, never around it")

    STORE_FILES = ("store.py", "task_store.py", "archive.py", "task_records.py")

    def test_the_stores_own_files_compare_a_tasks_state_through_its_enum(self):
        """A task's state is store.TaskState (layer 5, from layer 2's closed sets): the store's own files never compare
        its raw word, ClosedSets' grandfathered ones included."""
        import sys
        sys.path.insert(0, J("mods", "tasks", "bin"))
        from shepherdr_task.store import TaskState
        words = {s.value for s in TaskState}
        bad = []
        for f in self.STORE_FILES:
            with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                bad += [f"{f}: {c}" for v, c in ClosedSets.py_compares(fh.read()) if v in words and "state" in c]
        self.assertEqual(bad, [], "compare a task's state through store.TaskState")

    def test_a_lists_archive_is_written_only_by_the_store(self):
        """The archive (store.py, "the archive") has one writer: Store.set_aside appends, fold_archive takes it back."""
        bad = []
        for f in sorted(os.listdir(self.FOLDER)):
            if f.endswith(".py") and f not in ("durable.py", "store.py"):
                with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                    if re.search(r"\bdurable\.append\(|\bfrom \.durable import [^\n]*\bappend\b|\.archive-", fh.read()):
                        bad.append(f)
        self.assertEqual(bad, [], "a list's archive is written by store.Store only")

    def test_a_launch_claim_is_written_only_by_its_module(self):
        """The launch claim (layer 5, launch_claim.py): a task's `launching` is set, dropped and adopted only there,
        so no second start path launches a worker before its claim is saved."""
        bad = []
        for f in sorted(os.listdir(self.FOLDER)):
            if f.endswith(".py") and f != "launch_claim.py":
                with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                    if re.search(r"""\[["']launching["']\]\s*=(?!=)|\.pop\(["']launching["']|setdefault\(["']launching["']""", fh.read()):
                        bad.append(f)
        self.assertEqual(bad, [], "a task's launch claim goes through launch_claim.py (claim, done, undo, adopt)")


class CallerGuard(unittest.TestCase):
    """Layer 5b part 3 (docs/specs/layers/5b-the-owner.md, "caller()"): who calls is worked out in one place,
    caller.py, from the kernel's evidence. Another process's environment is read only there (and by the two that
    read it for other ends, named), and the old rule (overrides.kind, labels only) gains no new users: a new check of
    who calls uses caller.caller."""

    FOLDER = TaskStoreGuard.FOLDER
    ENVIRON = {"caller.py", "leftovers.py", "sessions.py"}      # leftovers: stray processes; sessions: an agent's log
    KIND = {"launch_gate.py", "overrides.py", "vision_hold.py"}  # the old rule's users: only ever fewer

    def matching(self, pattern):
        out = set()
        for f in sorted(os.listdir(self.FOLDER)):
            if f.endswith(".py"):
                with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                    if re.search(pattern, fh.read(), re.M):
                        out.add(f)
        return out

    def test_only_caller_reads_another_process_environment_to_tell_who_calls(self):
        self.assertLessEqual(self.matching(r"[\"/]environ\b"), self.ENVIRON)

    def test_the_old_labels_only_rule_gains_no_users(self):
        self.assertLessEqual(self.matching(r"import kind\b|\boverrides\.kind\(|kind\(caller_labels"), self.KIND)


class ProjectMoveGuard(unittest.TestCase):
    """#848 phase 2 part 2 (docs/specs/channels.md, "Part 2: a project moves"): a project's channel line, its hold and
    the move's record are written only by shepherdr_task/project_move.py, the one module that moves a project. Others
    read the line (`--get`) or ask project_move."""

    OWNER = "mods/tasks/bin/shepherdr_task/project_move.py"

    def test_only_the_move_writes_a_projects_channel_line_hold_or_record(self):
        found = []
        for p in text_files():
            rel = os.path.relpath(p, ROOT)
            if rel == self.OWNER or ".test." in rel or "/test_" in rel or not rel.endswith((".py", ".ts", ".js", ".sh", ".tsx")) and not rel.startswith("bin/"):
                continue
            try:
                with open(p, encoding="utf-8") as f:
                    lines = f.read().splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            for n, ln in enumerate(lines, 1):
                code = ln.split("#", 1)[0] if rel.endswith(".py") or rel.startswith("bin/") else ln.split("//", 1)[0]
                writes_line = re.search(r"config\b.*(shepherdr\.channel|GIT_KEY)", code) and "--get" not in code
                if writes_line or "shepherdr.moving" in code or re.search(r"shepherdr-move\.json", code):
                    found.append(f"{rel}:{n}")
        self.assertEqual(found, [])


class NeedsReadersGuard(unittest.TestCase):
    """Layer 10c, part 2 (docs/specs/layers/10-authority-fan-out-and-wakeups.md): with the switch settlement on, the
    service sets Needs' owners once where it builds the snapshot's attention (service/attention.ts attend, through
    needs.ts ownedByNeeds), so the tray and the glance feed (needs-you.ts), the counts and the badge read them there.
    What reaches a device (push.ts) and voice (voice-hear.ts) read whose an action is only through Needs' door
    (attentionNow), never today's attention or yours directly, which would be a second answer."""

    READERS = ("service/push.ts", "service/voice-hear.ts")
    BYPASS = re.compile(r"\battentionOf\(|\byours\(|\bprojectAttention\(|\.attention\??\.actions\b")

    def test_the_readers_ask_whose_it_is_only_through_needs(self):
        files = ClosedSets.code_files()
        self.assertEqual(sorted(set(self.READERS) - set(files)), [])
        bad = sorted(rel for rel in self.READERS if self.BYPASS.search(files[rel]))
        self.assertEqual(bad, [], "a reader of Needs you reads attentionNow (web/shared/needs.ts), never attentionOf or yours")
        for rel in self.READERS:
            self.assertRegex(files[rel], r"\battentionNow\(", rel)
        self.assertRegex(files["service/attention.ts"], r"settlementOn\(snap\) \? ownedByNeeds\(",
                         "the service's attention carries Needs' owners while the switch is on")

    def test_the_guard_sees_a_bypass(self):
        for bypass in ("attentionOf(snap).actions", "yours(snap, undefined, now)", "snap.attention?.actions.filter",
                       "projectAttention(snap, now)"):
            self.assertRegex(bypass, self.BYPASS)
        for door in ("attentionNow(snap).actions", "attentionNow(snap, now).actions.filter"):
            self.assertNotRegex(door, self.BYPASS)


class LayerSwitches(unittest.TestCase):
    """Every switch read from Everywhere's plugins_on/plugins_off is declared in one list, service/next.ts PLUGINS,
    which the service (pluginOn, a Settings toggle) and the page (the snapshot's `off`) both read. One read elsewhere
    and missing there is on in the page's eyes while it is off, and a toggle of another plugin drops it from plugins_on
    (found in 10c part 2: settlement, task-archive, task-owner)."""

    READERS = r"(?:plugin_on|plugin_opted_in|plugin_off|addon_off|pluginOn)"
    # a switch's id handed to a reader by its literal or by a module constant, or a constant a direct reader of
    # plugins_on names (authority.py's SWITCH, settings-safe.ts's BOUNDARY)
    CONSTANT = r"[A-Z][A-Z0-9_]*"
    SET = r"^(?:export\s+)?(?:const\s+)?{}(?:\s*,\s*\w+)*\s*(?::\s*\w+\s*)?=\s*[\"']([a-z][a-z0-9_-]*)[\"']"

    @classmethod
    def exported(cls, files):
        """Every TypeScript constant exported as a string literal, by name (a reader may import its switch's id)."""
        out = {}
        for text in files.values():
            for name, value in re.findall(r"^export const (" + cls.CONSTANT + r")\s*=\s*\"([a-z][a-z0-9_-]*)\"", text, re.M):
                out.setdefault(name, value)
        return out

    @classmethod
    def imported(cls, text, files, folder="mods/tasks/bin/shepherdr_task"):
        """A Python module's constants imported from a sibling (`from .guard_intent import SWITCH as INTENT`), by the
        name this module uses, with the literal the sibling sets."""
        out = {}
        for mod, names in re.findall(r"^from \.(\w+) import ([^\n(]+)", text, re.M):
            other = files.get(f"{folder}/{mod}.py", "")
            for name, alias in re.findall(r"(" + cls.CONSTANT + r")(?:\s+as\s+(" + cls.CONSTANT + r"))?", names):
                m = re.search(cls.SET.format(name), other, re.M)
                if m:
                    out[alias or name] = m.group(1)
        return out

    @classmethod
    def declared(cls):
        with open(J("service/next.ts"), encoding="utf-8") as f:
            text = f.read()
        block = text[text.index("export const PLUGINS"):]
        block = block[:block.index("\n];")]
        out = set(re.findall(r'\{\s*id:\s*"([a-z][a-z0-9-]*)"', block))
        for c in re.findall(r"\{\s*id:\s*(" + cls.CONSTANT + r")\b", block):
            out.add(re.search(cls.SET.format(c), text, re.M).group(1))
        return out

    @classmethod
    def named(cls, text, shared=None):
        """The switch ids this file reads -> (ids, constants it names but sets nowhere: here, or exported elsewhere)."""
        if not re.search(r"plugins_on|plugins_off|" + cls.READERS + r"\(", text):
            return set(), set()
        names = set(re.findall(cls.READERS + r"""\(\s*["']([a-z][a-z0-9-]*)["']""", text))
        consts = set(re.findall(cls.READERS + r"\(\s*(" + cls.CONSTANT + r")\b", text))
        if "plugins_on" in text:
            consts |= set(re.findall(r"\b((?:[A-Z_]*_)?SWITCH|BOUNDARY)\s*(?::\s*\w+\s*)?=\s*[\"']", text))
        unresolved = set()
        for c in consts:
            m = re.search(cls.SET.format(c), text, re.M)
            if m:
                names.add(m.group(1))
            elif c in (shared or {}):
                names.add(shared[c])
            else:
                unresolved.add(c)
        return names, unresolved

    def test_every_switch_read_is_declared_in_plugins(self):
        declared, files = self.declared(), ClosedSets.code_files()
        shared = self.exported(files)
        # base.py's aliases (an older name read as its plugin's: "browser" is Screens)
        alias = dict(re.findall(r'"([a-z-]+)":\s*"([a-z-]+)"', re.search(r"_PLUGIN_OF\s*=\s*\{[^}]*\}",
                                files["mods/tasks/bin/shepherdr_task/base.py"]).group(0)))
        self.assertTrue(set(alias.values()) <= declared, alias)
        missing, unresolved = [], []
        for rel, text in sorted(files.items()):
            if rel == "service/next.ts":
                continue
            names, consts = self.named(text, {**shared, **self.imported(text, files)})
            missing += [f"{rel}: {n}" for n in sorted({alias.get(x, x) for x in names} - declared)]
            unresolved += [f"{rel}: {c}" for c in sorted(consts)]
        self.assertEqual(missing, [], "a switch read from plugins_on is declared in service/next.ts PLUGINS (hidden: true "
                                      "for one Settings › Plugins doesn't list)")
        self.assertEqual(unresolved, [], "a switch handed to a plugin reader by a constant set in the same file")
        self.assertGreaterEqual(declared, {"settlement", "task-archive", "task-owner", "outbox", "safe-delivery", "conversations"})

    def test_the_guard_sees_a_switch_missing_from_the_list(self):
        declared = self.declared()
        for text, want in (('SWITCH = "brand-new"\ndef on():\n    return plugin_opted_in(SWITCH)\n', "brand-new"),
                           ('export const BOUNDARY = "brand-new";\nconst on = (e) => e.plugins_on.includes(BOUNDARY);\n', "brand-new"),
                           ('if (pluginOn("brand-new")) start();\n', "brand-new"),
                           ('PLUGIN, KEY = "brand-new", "k"\nplugin_off(PLUGIN)\n', "brand-new")):
            names, _ = self.named(text)
            self.assertIn(want, names - declared, text)
        self.assertEqual(self.named('x = plugin_on(NAME)\n')[1], {"NAME"})
        # a constant with a digit, imported from the file that exports it
        self.assertEqual(self.named('if (pluginOn(LAYER_99)) go();\n', {"LAYER_99": "brand-new"}), ({"brand-new"}, set()))
        self.assertEqual(self.named('if (pluginOn(LAYER_99)) go();\n')[1], {"LAYER_99"})
        # a Python constant imported from a sibling under another name
        files = {"mods/tasks/bin/shepherdr_task/brand.py": 'SWITCH = "brand-new"\n'}
        text = "from .brand import SWITCH as BRAND, other\nplugin_on(BRAND)\n"
        self.assertEqual(self.named(text, self.imported(text, files)), ({"brand-new"}, set()))


class OwnerGuard(unittest.TestCase):
    """Layer 5b (docs/specs/layers/5b-the-owner.md): the owner's API has one server, one client and one start rule.
    Only owner.py serves a Unix socket or reads a peer's credentials, names the owner's socket or the rollback's mark,
    and only the scheduler's round keeps it served (owner.keep); task_store's reads ask it through owner.ask."""

    FOLDER = TaskStoreGuard.FOLDER
    # The mark's name is "rollback", and so is SQLite's statement that ends a transaction: execute("rollback") is that.
    OWNERS_OWN = (r"start_unix_server|SO_PEERCRED|LOCAL_PEER|\bsock\.(?:bind|listen)\(|['\"]\.owner\.sock['\"]"
                  r"|(?<!execute\()['\"]rollback['\"]")

    def files(self):
        for f in sorted(os.listdir(self.FOLDER)):
            if f.endswith(".py") and f != "owner.py":
                with open(os.path.join(self.FOLDER, f), encoding="utf-8") as fh:
                    yield f, fh.read()

    def test_only_the_owner_serves_its_socket_and_reads_who_calls(self):
        bad = [f for f, text in self.files() if re.search(self.OWNERS_OWN, text)]
        self.assertEqual(bad, [], "a Unix socket served, a peer read or the owner's socket or fence named outside owner.py")

    def test_the_guard_tells_the_rollbacks_mark_from_sqlites_rollback(self):
        for named in ('FENCE = "rollback"', "state_path('rollback')", 'os.path.join(folder, "rollback")',
                      'execute(state_path("rollback"))'):
            self.assertRegex(named, self.OWNERS_OWN)
        for transaction in ('db.execute("rollback")', "self.db.execute('rollback')"):
            self.assertNotRegex(transaction, self.OWNERS_OWN)

    def test_only_the_schedulers_round_keeps_the_owner_served(self):
        keepers = [f for f, text in self.files() if re.search(r"\bowner\.(keep|serve)\(", text)]
        self.assertEqual(keepers, ["automations.py"], "the owner is served by the scheduler's round (cmd_scheduler) only")

    def test_reads_ask_the_owner_only_through_owner_ask(self):
        callers = [f for f, text in self.files() if re.search(r"\bowner\.(call|ask|write)\(", text)]
        self.assertEqual(callers, ["task_store.py"], "the store's calls reach the owner through task_store (owner.ask, "
                                                    "owner.write)")

    def test_the_owners_changes_are_named_in_one_module(self):
        """Part 2: a write crosses to the owner as a named change, and every one is in task_changes.py."""
        bad = [f for f, text in self.files() if f != "task_changes.py" and re.search(r"^@named\b|\bCHANGES\[", text, re.M)]
        self.assertEqual(bad, [], "a change the owner makes is named in task_changes.py")

    def test_only_the_rollbacks_down_step_fences_and_runs_a_down_step(self):
        """The wiring (5b-the-owner.md, "The wiring"): the rollback's fence goes up and down, and a store's down step
        runs, only in tools/sync/down.py (the install step's rollback calls it); owner.py and store.py define them."""
        bad = []
        for folder in (self.FOLDER, os.path.join(ROOT, "tools", "sync")):
            for f in sorted(os.listdir(folder)):
                if f.endswith(".py") and f not in ("down.py", "owner.py", "store.py"):
                    with open(os.path.join(folder, f), encoding="utf-8") as fh:
                        if re.search(r"\b(?:un)?fence\(|\bfold_archive\(|\bDOWN\[", fh.read()):
                            bad.append(f)
        self.assertEqual(bad, [], "a fence or a down step outside tools/sync/down.py")

    def test_only_the_backups_put_the_store_back(self):
        bad = [f for f, text in self.files() if f not in ("backups.py", "store.py")
               and re.search(r"\brestore_lists\(|\bbackup_files\(", text)]
        self.assertEqual(bad, [], "the store is backed up and put back only by backups.py")


class OneLogPerLanguage(unittest.TestCase):
    """Layer 4b (docs/specs/layers/4-install-health.md): shepherdr-task's processes write their log through logs.py and
    the service through log.ts, in one line format: no module keeps a log file or a line format of its own."""
    PY = os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task")
    # a file of another program's captured output, or a record Shepherdr reads back, is not a process's log
    OWN = re.compile(r"""\blogging\b|open\([^\n]*\.(log|jsonl)["'][^\n]*, ["']a["']|strftime\(["']%H:%M:%S["']\)""")

    def test_no_python_module_but_logs_writes_a_log_of_its_own(self):
        bad = []
        for f in sorted(os.listdir(self.PY)):
            if f.endswith(".py") and f != "logs.py":
                with open(os.path.join(self.PY, f), encoding="utf-8") as fh:
                    bad += [f"{f}: {x.strip()}" for x in fh.read().splitlines()
                            if self.OWN.search(x.split("#")[0]) and "logging must not" not in x]
        self.assertEqual(bad, [], "log through logs.info, logs.warn or logs.error (logs.py)")

    def test_the_service_logs_only_through_its_log(self):
        """The two commands that print their answer to the person or as JSON are not logs."""
        answers = {"secrets-move.ts", "serve-from.ts"}
        bad = []
        for dirpath, _, files in os.walk(os.path.join(ROOT, "service")):
            for n in sorted(files):
                if n.endswith((".ts", ".js")) and ".test." not in n and n not in answers and "vendor" not in dirpath:
                    with open(os.path.join(dirpath, n), encoding="utf-8") as fh:
                        bad += [f"{n}: {x.strip()[:80]}" for x in fh.read().splitlines()
                                if re.search(r"\bconsole\.\w+\(", x.split("//")[0])]
        self.assertEqual(bad, [], "log through log.info, log.warn or log.error (service/logs.ts)")


class EffectiveSettingsOneDeclaration(unittest.TestCase):
    """Layer 3c (docs/specs/layers/3c-effective-settings.md): the settings declaration is read through the one module.
    Only settings.py (its DEFAULTS' cap) and effective_settings.py import its generated copy, and the service and the
    app read web/shared/settings-schema.json only through service/effective.ts and web/shared/settings-schema.ts."""

    def test_the_declaration_has_one_reader_per_side(self):
        py = os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task")
        readers = {n for n in os.listdir(py) if n.endswith(".py") and n != "settings_schema_gen.py"
                   and "settings_schema_gen" in open(os.path.join(py, n), encoding="utf-8").read()}
        self.assertEqual(readers, {"settings.py", "effective_settings.py"})
        ts = set()
        for folder in ("service", "web/src", "web/shared", "web/plugins", "core"):
            for dirpath, _, files in os.walk(os.path.join(ROOT, folder)):
                for n in files:
                    if n.endswith((".ts", ".tsx", ".js")) and ".test." not in n:
                        if "settings-schema.json" in open(os.path.join(dirpath, n), encoding="utf-8").read():
                            ts.add(os.path.relpath(os.path.join(dirpath, n), ROOT))
        self.assertLessEqual(ts, {"service/effective.ts", "web/shared/settings-schema.ts"})


class MergeAuthors(unittest.TestCase):
    """dmalis/shepherdr#889: what main gains after AUTHORS_CUTOFF (2026-12-05T16:45:10Z) is authored by a GitHub no-reply
    address; its own cases run on a throwaway repo."""

    PERSON, NO_REPLY = "someone@example.com", "1+dev@users.noreply.github.com"
    BEFORE, AT, AFTER = "2026-12-05T16:45:09+00:00", "2026-12-05T16:45:10+00:00", "2026-12-05T16:45:11+00:00"

    def setUp(self):
        self.repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo, True)
        self.git("init", "-q", "-b", "main")
        self.commit(self.PERSON, self.BEFORE)

    def git(self, *args, author=NO_REPLY, at=AFTER):
        env = {**os.environ, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": author, "GIT_AUTHOR_DATE": at,
               "GIT_COMMITTER_NAME": "c", "GIT_COMMITTER_EMAIL": self.NO_REPLY, "GIT_COMMITTER_DATE": at}
        return subprocess.run(["git", "-C", self.repo, "-c", "commit.gpgsign=false", *args], env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, author, at=AFTER):
        self.git("commit", "-q", "--allow-empty", "-m", "x", author=author, at=at)
        return self.git("rev-parse", "HEAD")

    def exposed(self):
        return authors_exposed(self.repo, "main")

    def test_the_cutoff_is_one_second_after_the_last_hand_merge(self):
        self.assertEqual(AUTHORS_CUTOFF, "2026-12-05T16:45:10+00:00")

    def test_personal_authors_pass_up_to_the_cutoff(self):
        self.commit(self.PERSON, self.BEFORE)
        self.commit(self.PERSON, self.AT)
        self.assertEqual(self.exposed(), [])

    def test_after_it_a_personal_author_is_named_by_its_commit_alone_with_no_no_reply_one_ever(self):
        first = self.commit(self.PERSON)
        second = self.commit("x@users.noreply.github.com.example.com")
        self.assertEqual(self.exposed(), [second, first])
        self.commit(self.NO_REPLY)
        self.assertEqual(self.exposed(), [second, first])

    def test_only_main_s_own_commits_are_read_not_a_merged_branch_s(self):
        self.git("checkout", "-q", "-b", "side")
        self.commit(self.PERSON)
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "m", "side")
        self.assertEqual(self.exposed(), [])

    def test_a_checkout_without_main_cannot_say(self):
        self.assertIsNone(authors_exposed(self.repo, "origin/main"))

    def test_main_s_merge_authors(self):
        bad = authors_exposed(ROOT)
        if bad is None:
            self.skipTest("no origin/main here")
        self.assertEqual(bad, [], f"these commits on main, after the cutoff {AUTHORS_CUTOFF}, name an author that isn't "
                                  "a GitHub no-reply address (not printed: this log is public). docs/develop.md, "
                                  "\"A squash merge or merge commit\", says what to do")

    def test_ci_reads_main_with_its_history(self):
        with open(J(".github", "workflows", "check.yml"), encoding="utf-8") as fh:
            job = fh.read().split("part: [shepherdr-task, repo rules and the rest]", 1)[1]
        checkout = job.split("actions/setup-python", 1)[0]
        self.assertIn("fetch-depth: ${{ matrix.part == 'repo rules and the rest' && '0' || '1' }}", checkout,
                      "a shallow checkout would skip test_main_s_merge_authors without a word")
