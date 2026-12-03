"""dmalis/shepherdr#730: what a base commit's push ran on GitHub, read from the repo's own workflows at that commit.

- skips(): the workflows whose push trigger's `paths-ignore` covers every file the commit changes (a docs-only merge
  to main leaves it with no Check: check.yml's `push: paths-ignore: ['**/*.md', 'docs/**']`). main_breaks.judge lets
  the commit before decide only for the checks those workflows run; every other check the commit before has (another
  workflow, an outside CI) must be reported on the skipped commit too, else it holds.
- push_ci(): whether any workflow at a commit runs on pushes to the branch: a base with no check on any of its last
  commits counts as one without CI only when none does (an empty history alone is no proof).
Files changed come from local git against the first parent, never guessed; an empty change never counts. What it
can't read for sure (a commit not here even after one fetch, a `paths:` filter, a glob it doesn't know, a negation, a
shape it doesn't read) is never a skip, and always CI: the safe side. Patterns are GitHub's filter globs
(tools/sync/gate.py reads check.yml the same way for the install's verdict).
"""

import os
import re

from .base import git

WORKFLOWS = ".github/workflows"


def skips(folder, base, oid, fetched=None):
    """The workflow files (".github/workflows/x.yml") a push of commit oid to branch base ran nothing for, by their
    paths-ignore: an empty set when none or unsure. fetched: a one-item list shared within one read, so a missing
    commit costs at most one fetch."""
    try:
        return _skips(folder, base, oid, fetched)
    except Exception:  # noqa: BLE001: what can't be read never passes a commit over
        return set()


def skipped(folder, base, oid, fetched=None):
    """Whether some workflow ran nothing for this push by its paths-ignore."""
    return bool(skips(folder, base, oid, fetched))


def push_ci(folder, base, oid, fetched=None, only=None):
    """False only when sure no workflow at commit oid runs on pushes to branch base; True when one does; None when it
    can't tell (read as CI). only: the workflow files that count (those active on GitHub); None: every one."""
    try:
        if not _ready(folder, base, oid, fetched):
            return None
        ok, out, _ = git(folder, "ls-tree", "--name-only", f"{oid}:{WORKFLOWS}")
        if not ok:
            ok, _, _ = git(folder, "cat-file", "-e", f"{oid}:{WORKFLOWS}")
            return False if not ok else None   # no workflows folder at all: no Actions on any push
        unsure = False
        for path, text in _workflows(folder, oid, out):
            if only is not None and path not in only:
                continue
            runs = push_runs(text, base)
            if runs:
                return True
            unsure = unsure or runs is None
        return None if unsure else False
    except Exception:  # noqa: BLE001: unsure is CI
        return None


def _ready(folder, base, oid, fetched):
    if not folder or not oid or not os.path.isdir(folder):
        return False
    if _here(folder, oid):
        return True
    if fetched is None or fetched:
        return False
    fetched.append(True)
    git(folder, "fetch", "-q", "--no-tags", "origin", f"refs/heads/{base}")
    return _here(folder, oid)


def _workflows(folder, oid, listing):
    for name in listing.splitlines():
        if name.endswith((".yml", ".yaml")):
            ok, text, _ = git(folder, "show", f"{oid}:{WORKFLOWS}/{name}")
            yield f"{WORKFLOWS}/{name}", (text if ok else None)


def _skips(folder, base, oid, fetched):
    if not _ready(folder, base, oid, fetched):
        return set()
    ok, out, _ = git(folder, "diff", "--name-only", "--no-renames", f"{oid}^1", oid)
    files = [f for f in out.splitlines() if f] if ok else []
    if not files:
        return set()
    ok, out, _ = git(folder, "ls-tree", "--name-only", f"{oid}:{WORKFLOWS}")
    if not ok:
        return set()
    got = set()
    for path, text in _workflows(folder, oid, out):
        pats = push_paths_ignore(text, base)
        if pats and all(ignored(f, pats) is True for f in files):
            got.add(path)
    return got


def _here(folder, oid):
    return git(folder, "cat-file", "-e", f"{oid}^{{commit}}")[0]


def push_filters(text):
    """A workflow's `on: push` trigger: {filter key: [values]} ({} for a bare push), False when it has no push
    trigger, None when it can't be read for sure."""
    if text is None:
        return None
    lines = [ln.rstrip() for ln in text.splitlines()]
    on = next((i for i, ln in enumerate(lines) if re.match(r"^(?:on|\"on\"|'on'|true):(?:\s|$)", ln)), None)
    if on is None:
        return None
    inline = re.sub(r"\s+#.*$", "", lines[on].split(":", 1)[1]).strip()
    if inline:
        if inline.startswith("["):
            if not inline.endswith("]"):
                return None
            return {} if "push" in [unquote(x) for x in inline[1:-1].split(",")] else False
        if inline.startswith("{"):
            return None
        return {} if unquote(inline) == "push" else False
    # the triggers, each at the block's own indent: a map (`push:`, `"push":`) or a list (`- push`); a line of any
    # other shape there, or a mix of the two, is unsure (never "no push")
    push, child, items, keys = None, None, [], 0
    for i in range(on + 1, len(lines)):
        ln = lines[i]
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        ind = len(ln) - len(ln.lstrip())
        if ind == 0:
            break
        child = ind if child is None else child
        if ind > child:
            continue   # a trigger's own settings
        if ind < child:
            return None
        body = re.sub(r"\s+#.*$", "", ln.strip())
        m = re.match(r"^-\s+(.+)$", body)
        if m and re.match(r"""^["']?[\w-]+["']?$""", m.group(1)):
            items.append(unquote(m.group(1)))
            continue
        m = re.match(r"""^(["']?)([\w-]+)\1\s*:(?:\s+(.*))?$""", body)
        if not m:
            return None
        keys += 1
        if m.group(2) == "push" and push is None:
            push = (i, ind, (m.group(3) or "").strip())
    if child is None or (items and keys):
        return None
    if items:
        return {} if "push" in items else False
    if push is None:
        return False
    i, indent, rest = push
    if rest:
        return {} if rest in ("null", "~", "{}") else None
    got, key = {}, None
    for ln in lines[i + 1:]:
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        if len(ln) - len(ln.lstrip()) <= indent:
            break
        m = re.match(r"^\s+([\w-]+):\s*(.*?)\s*(?:#.*)?$", ln)
        if m and not ln.lstrip().startswith("-"):
            key, val = m.group(1), m.group(2)
            got[key] = []
            if val:
                if not (val.startswith("[") and val.endswith("]")):
                    return None
                got[key] += [unquote(x) for x in val[1:-1].split(",") if x.strip()]
            continue
        m = re.match(r"^\s+-\s*(.+?)\s*(?:#.*)?$", ln)
        if m and key is not None:
            got[key].append(unquote(m.group(1)))
        else:
            return None
    return got


def _branch_in(branch, globs):
    """Whether branch matches one of the globs; None when one can't be read."""
    rxs = [glob_rx(b) for b in globs]
    if any(r is None for r in rxs):
        return None
    return any(r.match(branch) for r in rxs)


def push_runs(text, branch):
    """Whether a workflow runs on pushes to branch (whatever its paths filters say: it is CI there); None if unsure."""
    f = push_filters(text)
    if not isinstance(f, dict):
        return f
    if "branches" in f:
        return _branch_in(branch, f["branches"])
    if "branches-ignore" in f:
        hit = _branch_in(branch, f["branches-ignore"])
        return None if hit is None else not hit
    if "tags" in f or "tags-ignore" in f:
        return False   # a push trigger for tags only
    return True


def push_paths_ignore(text, branch):
    """The `paths-ignore` patterns of a workflow's `on: push:` trigger when it runs for pushes to branch; None when
    there are none or they can't be read for sure (no push trigger, a `paths:`, `branches-ignore` or tags filter,
    branches that don't name this one, a shape this doesn't read)."""
    f = push_filters(text)
    if not isinstance(f, dict) or set(f) - {"paths-ignore", "branches"}:
        return None
    if "branches" in f and _branch_in(branch, f["branches"]) is not True:
        return None
    return f.get("paths-ignore") or None


def unquote(s):
    s = s.strip()
    return s[1:-1] if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"" else s


def glob_rx(pat):
    """GitHub's filter glob as a regex: `**` crosses folders, `*` doesn't. None for what isn't read here (a `!`
    negation, a character class, braces, and `?` or `+`: GitHub's make the character before them optional or
    repeated, unlike a shell's)."""
    if pat.startswith("!") or any(ch in pat for ch in "[{?+"):
        return None
    out, i = "", 0
    while i < len(pat):
        if pat.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pat.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pat[i] == "*":
            out, i = out + "[^/]*", i + 1
        else:
            out, i = out + re.escape(pat[i]), i + 1
    return re.compile("^" + out + "$")


def ignored(path, patterns):
    """Whether a changed path matches the paths-ignore patterns; None when a pattern can't be read."""
    rxs = [glob_rx(p) for p in patterns]
    if any(r is None for r in rxs):
        return None
    return any(r.match(path) for r in rxs)
